from __future__ import annotations

import argparse
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import settings  # noqa: E402
from app.services.procurement_api_client import ProcurementApiClient  # noqa: E402
from app.services.procurement_enrichment_service import ProcurementEnrichmentService  # noqa: E402
from app.services.procurement_graph_sync_service import ProcurementGraphSyncService  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="전체 투찰업체와 조달업체 상세정보를 수집하고 Neo4j를 갱신합니다.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--participants-only", action="store_true")
    mode.add_argument("--profiles-only", action="store_true")
    parser.add_argument(
        "--missing-participants-only",
        action="store_true",
        help="참여업체가 아직 한 건도 연결되지 않은 공고만 다시 조회합니다.",
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument(
        "--all-supplier-profiles",
        action="store_true",
        help="모든 참가업체의 사용자정보를 보강합니다. 기본값은 수주·추적 업체만 보강합니다.",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--workers",
        type=int,
        default=settings.procurement_enrichment_workers,
    )
    parser.add_argument("--skip-neo4j", action="store_true")
    parser.add_argument("--batch-size", type=int, default=500)
    parser.add_argument(
        "--it-only",
        action="store_true",
        help="IT로 분류된 공고만 투찰 참여업체 수집 대상으로 사용합니다.",
    )
    parser.add_argument(
        "--agency-code",
        action="append",
        default=[],
        help="발주 또는 수요기관 코드로 대상을 제한합니다. 여러 번 지정할 수 있습니다.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    include_participants = not args.profiles_only
    include_profiles = not args.participants_only
    if args.missing_participants_only:
        include_participants = True
        include_profiles = False
    try:
        with ProcurementApiClient(
            page_size=settings.procurement_enrichment_page_size,
        ) as client:
            service = ProcurementEnrichmentService(
                api_client=client,
                workers=args.workers,
                progress=print,
            )
            summary = service.run(
                include_participants=include_participants,
                include_profiles=include_profiles,
                force=args.force,
                limit=args.limit,
                all_supplier_profiles=args.all_supplier_profiles,
                it_only=args.it_only,
                agency_codes=args.agency_code,
                missing_participants_only=args.missing_participants_only,
            )
        print("조달 데이터 보강 완료")
        print(f"- 투찰업체 대상: {summary.participant_targets}개 공고")
        print(f"- 업체정보 대상: {summary.profile_targets}개 업체")
        print(f"- 기관정보 대상: {summary.agency_targets}개 기관")
        print(
            f"- 처리: 완료 {summary.completed_targets}, "
            f"건너뜀 {summary.skipped_targets}, 실패 {summary.failed_targets}"
        )
        print(f"- 수집 항목: {summary.collected_items}건")
        if summary.failed_targets:
            print("실패 건은 같은 명령을 다시 실행하면 자동으로 재시도됩니다.")
            return 1

        if not args.skip_neo4j:
            graph = ProcurementGraphSyncService(
                progress=print,
                batch_size=args.batch_size,
            )
            graph_summary = graph.sync(include_embeddings=False)
            print("Neo4j 보강 데이터 반영 완료")
            print(f"- 노드: {sum(graph_summary.nodes.values())}개")
            print(
                f"- 경쟁관계: {graph_summary.relationships.get('COMPETED_WITH', 0)}개"
            )
            print(
                f"- 협력관계: {graph_summary.relationships.get('COOPERATED_WITH', 0)}개"
            )
        return 0
    except KeyboardInterrupt:
        print("\n작업을 중단했습니다. 같은 명령을 다시 실행하면 이어서 처리됩니다.")
        return 130
    except Exception as exc:
        print(f"처리 실패: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
