from __future__ import annotations

import argparse
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import settings  # noqa: E402
from app.services.procurement_api_client import (  # noqa: E402
    ProcurementApiClient,
    build_procurement_operations,
)
from app.services.procurement_collection_service import (  # noqa: E402
    ProcurementCollectionService,
    iter_month_periods,
)


SUPPORTED_APIS = (
    "bid_notice",
    "opening_result",
    "successful_bid",
    "contract",
    "prespec",
    "order_plan",
)
SUPPORTED_BUSINESS_TYPES = ("물품", "공사", "용역")


def parse_agency(value: str) -> tuple[str, str]:
    try:
        code, name = (item.strip() for item in value.split("=", 1))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("기관은 기관코드=기관명 형식이어야 합니다.") from exc
    if not code or not name:
        raise argparse.ArgumentTypeError("기관 코드와 기관명을 모두 입력하세요.")
    return code, name


def _configured_business_types() -> list[str]:
    values = [value.strip() for value in settings.procurement_business_types.split(",")]
    return [value for value in values if value]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="나라장터 데이터를 기관별·월별로 수집해 PostgreSQL 원문 보관소에 저장합니다.",
    )
    parser.add_argument(
        "--agency",
        action="append",
        type=parse_agency,
        metavar="기관코드=기관명",
        help="수집 기관입니다. 여러 번 지정할 수 있으며 생략하면 .env의 기관을 사용합니다.",
    )
    parser.add_argument(
        "--start-month",
        default=settings.procurement_start_month,
        help="수집 시작 월(YYYY-MM). 기본값은 backend/.env 설정입니다.",
    )
    parser.add_argument(
        "--end-month",
        default=settings.procurement_end_month,
        help="수집 종료 월(YYYY-MM). 기본값은 backend/.env 설정입니다.",
    )
    parser.add_argument(
        "--api",
        action="append",
        choices=SUPPORTED_APIS,
        help="수집할 API 구분입니다. 여러 번 지정할 수 있으며 생략하면 모두 수집합니다.",
    )
    parser.add_argument(
        "--business-type",
        action="append",
        choices=SUPPORTED_BUSINESS_TYPES,
        help="물품/공사/용역 중 선택합니다. 여러 번 지정할 수 있습니다.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=settings.procurement_parallel_workers,
        help="동시에 실행할 월별 API 작업 수입니다.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="이미 완료된 페이지도 다시 요청해 덮어씁니다.",
    )
    parser.add_argument(
        "--retry-empty",
        action="store_true",
        help="완료 처리됐지만 결과가 0건인 월별 API의 첫 페이지만 다시 확인합니다.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="DB 저장과 API 호출 없이 작업 범위만 확인합니다.",
    )
    return parser


def _print_plan(
    *,
    start_month: str,
    end_month: str,
    business_types: list[str],
    api_names: set[str] | None,
    workers: int,
    agencies: list[tuple[str, str]],
) -> tuple[int, int]:
    periods = iter_month_periods(start_month, end_month)
    operations = build_procurement_operations(business_types)
    if api_names:
        operations = [operation for operation in operations if operation.api_name in api_names]

    print("나라장터 월별 수집 계획")
    print(f"- 기간: {periods[0].start.isoformat()} ~ {periods[-1].end.isoformat()} ({len(periods)}개월)")
    print(f"- 기관 수: {len(agencies)}개")
    for agency_code, agency_name in agencies:
        print(f"  · {agency_name} ({agency_code})")
    print(f"- 업무: {', '.join(business_types)}")
    print(f"- API: {', '.join(sorted(api_names or set(SUPPORTED_APIS)))}")
    print(f"- 월별 작업 유형: {len(operations)}개")
    print(f"- 최초 페이지 작업: {len(periods) * len(operations) * len(agencies)}개")
    print(f"- 동시 작업: {max(1, workers)}개")
    print("  실제 페이지 수는 각 API의 totalCount 확인 후 자동으로 늘어납니다.")
    return len(periods), len(operations)


def main() -> int:
    args = build_parser().parse_args()
    business_types = args.business_type or _configured_business_types()
    api_names = set(args.api) if args.api else None
    agencies = args.agency or [
        (
            settings.procurement_target_agency_code,
            settings.procurement_target_agency_name,
        )
    ]

    try:
        _print_plan(
            start_month=args.start_month,
            end_month=args.end_month,
            business_types=business_types,
            api_names=api_names,
            workers=args.workers,
            agencies=agencies,
        )
        if args.dry_run:
            print("드라이런 완료: API 호출과 DB 변경은 수행하지 않았습니다.")
            return 0

        ProcurementCollectionService.ensure_storage(
            legacy_agency_code=settings.procurement_target_agency_code,
            legacy_agency_name=settings.procurement_target_agency_name,
        )
        failed_pages = 0
        with ProcurementApiClient() as api_client:
            for agency_code, agency_name in agencies:
                print(f"\n[{agency_name}] 수집을 시작합니다.")
                service = ProcurementCollectionService(
                    api_client=api_client,
                    agency_code=agency_code,
                    agency_name=agency_name,
                    workers=args.workers,
                    progress=print,
                )
                summary = service.collect(
                    start_month=args.start_month,
                    end_month=args.end_month,
                    business_types=business_types,
                    api_names=api_names,
                    force=args.force,
                    retry_empty=args.retry_empty,
                )
                failed_pages += summary.failed_pages
                print(f"[{agency_name}] 수집 종료")
                print(f"- 월별 API 작업: {summary.planned_month_operations}개")
                print(f"- 완료 페이지: {summary.completed_pages}개")
                print(f"- 건너뛴 페이지: {summary.skipped_pages}개")
                print(f"- 실패 페이지: {summary.failed_pages}개")
                print(f"- 이번 실행 저장 항목: {summary.collected_items}건")
        return 1 if failed_pages else 0
    except KeyboardInterrupt:
        print("\n사용자가 수집을 중단했습니다. 다음 실행에서 완료 페이지는 자동으로 건너뜁니다.")
        return 130
    except Exception as exc:
        print(f"수집을 시작하지 못했습니다: {type(exc).__name__}: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
