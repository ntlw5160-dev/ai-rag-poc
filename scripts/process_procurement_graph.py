from __future__ import annotations

import argparse
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import settings  # noqa: E402
from app.services.procurement_collection_service import parse_month  # noqa: E402
from app.services.procurement_graph_sync_service import ProcurementGraphSyncService  # noqa: E402
from app.services.procurement_transform_service import ProcurementTransformService  # noqa: E402


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="수집한 나라장터 원문을 정규화하고 Neo4j 그래프로 적재합니다.",
    )
    parser.add_argument("--start-month", default=settings.procurement_start_month)
    parser.add_argument("--end-month", default=settings.procurement_end_month)
    parser.add_argument("--normalize-only", action="store_true")
    parser.add_argument("--neo4j-only", action="store_true")
    parser.add_argument(
        "--relationships-only",
        action="store_true",
        help="이미 적재된 Neo4j 데이터에서 업체 경쟁·협력 관계만 다시 생성합니다.",
    )
    parser.add_argument(
        "--it-classification-only",
        action="store_true",
        help="PostgreSQL에서 재분류한 IT 속성과 ITDomain 관계만 Neo4j에 반영합니다.",
    )
    parser.add_argument(
        "--rebuild-it-only",
        action="store_true",
        help=(
            "RFP 데이터는 보존하고 기존 조달 그래프를 삭제한 뒤 "
            "PostgreSQL의 IT 공고·계약만 다시 적재합니다."
        ),
    )
    parser.add_argument("--skip-embeddings", action="store_true")
    parser.add_argument("--force-embeddings", action="store_true")
    parser.add_argument("--allow-incomplete", action="store_true")
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument(
        "--agency-code",
        action="append",
        default=[],
        help="IT 전용 재구성 대상 기관 코드입니다. 여러 번 지정할 수 있습니다.",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    selected_modes = sum(
        bool(value)
        for value in (
            args.normalize_only,
            args.neo4j_only,
            args.relationships_only,
            args.it_classification_only,
            args.rebuild_it_only,
        )
    )
    if selected_modes > 1:
        print(
            "--normalize-only, --neo4j-only, --relationships-only, "
            "--it-classification-only, --rebuild-it-only 중 "
            "하나만 지정할 수 있습니다."
        )
        return 2

    try:
        start_month = parse_month(args.start_month)
        end_month = parse_month(args.end_month)

        transform = ProcurementTransformService(progress=print, batch_size=args.batch_size)
        validation = transform.validate_collection(start_month=start_month, end_month=end_month)
        print("수집 결과 확인")
        print(f"- 기간: {args.start_month} ~ {args.end_month}")
        print(f"- 작업: 완료 {validation.completed_jobs} / 전체 {validation.total_jobs}")
        print(f"- 원본: {validation.raw_pages}페이지, {validation.raw_items}건")
        if validation.total_jobs == 0:
            raise RuntimeError("선택한 기간의 수집 작업이 없습니다.")
        if validation.incomplete_jobs and not args.allow_incomplete:
            raise RuntimeError(
                f"미완료 작업이 {validation.incomplete_jobs}개 있습니다. "
                "수집을 재실행하거나 --allow-incomplete를 지정하세요."
            )

        if (
            not args.neo4j_only
            and not args.relationships_only
            and not args.it_classification_only
            and not args.rebuild_it_only
        ):
            summary = transform.normalize(start_month=start_month, end_month=end_month)
            print("정규화 완료")
            print(f"- 원본: {summary.raw_pages}페이지, {summary.raw_items}건")

        if not args.normalize_only:
            graph = ProcurementGraphSyncService(progress=print, batch_size=args.batch_size)
            if args.it_classification_only:
                summary = graph.sync_it_classification()
            elif args.relationships_only:
                summary = graph.rebuild_supplier_relationships()
            elif args.rebuild_it_only:
                agency_codes = args.agency_code or [
                    "B550928",
                    "B553991",
                    "B410004",
                    "1741054",
                    "B551182",
                ]
                summary = graph.sync(
                    include_embeddings=not args.skip_embeddings,
                    force_embeddings=args.force_embeddings,
                    it_only=True,
                    rebuild_procurement=True,
                    agency_codes=agency_codes,
                )
            else:
                summary = graph.sync(
                    include_embeddings=not args.skip_embeddings,
                    force_embeddings=args.force_embeddings,
                )
            if args.it_classification_only:
                print("Neo4j IT 분류 속성 반영 완료")
                print(f"- 갱신 노드: {sum(summary.nodes.values())}개")
            elif args.relationships_only:
                print("Neo4j 업체 경쟁·협력 관계 재생성 완료")
                print(
                    "- 경쟁관계: "
                    f"{summary.relationships.get('COMPETED_WITH', 0)}개"
                )
                print(
                    "- 협력관계: "
                    f"{summary.relationships.get('COOPERATED_WITH', 0)}개"
                )
            else:
                print("Neo4j 적재 완료")
                print(f"- 노드: {sum(summary.nodes.values())}개")
                print(f"- 임베딩: {summary.embedded_bid_notices}개")
        return 0
    except KeyboardInterrupt:
        print("\n작업을 중단했습니다. 다시 실행하면 UPSERT 방식으로 이어서 처리됩니다.")
        return 130
    except Exception as exc:
        print(f"처리 실패: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
