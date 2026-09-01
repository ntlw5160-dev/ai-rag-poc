from __future__ import annotations

import argparse
import calendar
from datetime import date
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import settings  # noqa: E402
from app.services.procurement_tracked_supplier_service import (  # noqa: E402
    ProcurementTrackedSupplierService,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="환경설정의 추적 업체별 IT 수주·투찰 이력을 수집합니다."
    )
    parser.add_argument("--start-date", default=settings.procurement_start_month)
    parser.add_argument("--end-date", default=settings.procurement_end_month)
    parser.add_argument("--business-type", action="append", default=[])
    parser.add_argument("--force", action="store_true")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        start_date = _parse_boundary(args.start_date, end=False)
        end_date = _parse_boundary(args.end_date, end=True)
        business_types = args.business_type or [
            value.strip()
            for value in settings.procurement_business_types.split(",")
            if value.strip()
        ]
        summary = ProcurementTrackedSupplierService(progress=print).collect(
            start_date=start_date,
            end_date=end_date,
            business_types=business_types,
            force=args.force,
        )
        print("추적 업체 IT 수주·투찰 이력 수집 완료")
        print(f"- 대상: {summary.targets}개")
        print(f"- 완료: {summary.completed}개 · 건너뜀: {summary.skipped}개 · 실패: {summary.failed}개")
        print(f"- IT 결과: {summary.results}건 · 투찰 참여행: {summary.participants}건")
        print(f"- 연결 계약: {summary.contracts}건")
        return 1 if summary.failed else 0
    except Exception as exc:
        print(f"처리 실패: {type(exc).__name__}: {exc}")
        return 1


def _parse_boundary(value: str, *, end: bool) -> date:
    text = value.strip()
    if len(text) == 7:
        year, month = (int(part) for part in text.split("-"))
        day = calendar.monthrange(year, month)[1] if end else 1
        return date(year, month, day)
    return date.fromisoformat(text)


if __name__ == "__main__":
    raise SystemExit(main())
