from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, timedelta
import hashlib
import json
import threading
from typing import Callable

from sqlalchemy import text

from app.database import engine
from app.services.procurement_api_client import (
    ProcurementApiClient,
    ProcurementOperation,
    ProcurementPage,
    build_procurement_operations,
)


ProgressCallback = Callable[[str], None]


@dataclass(frozen=True)
class MonthPeriod:
    start: date
    end: date

    @property
    def label(self) -> str:
        return self.start.strftime("%Y-%m")


@dataclass
class CollectionSummary:
    planned_month_operations: int = 0
    completed_pages: int = 0
    skipped_pages: int = 0
    failed_pages: int = 0
    collected_items: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def add_page(self, status: str, item_count: int = 0) -> None:
        with self._lock:
            if status == "completed":
                self.completed_pages += 1
                self.collected_items += item_count
            elif status == "skipped":
                self.skipped_pages += 1
            else:
                self.failed_pages += 1


@dataclass(frozen=True)
class PageCollectionResult:
    status: str
    total_count: int
    item_count: int


def parse_month(value: str) -> date:
    try:
        year_text, month_text = value.strip().split("-", 1)
        return date(int(year_text), int(month_text), 1)
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError(f"월 형식은 YYYY-MM이어야 합니다: {value}") from exc


def iter_month_periods(start_month: str, end_month: str) -> list[MonthPeriod]:
    start = parse_month(start_month)
    end = parse_month(end_month)
    if start > end:
        raise ValueError("시작 월은 종료 월보다 늦을 수 없습니다.")

    periods: list[MonthPeriod] = []
    cursor = start
    while cursor <= end:
        next_month = date(cursor.year + (cursor.month // 12), (cursor.month % 12) + 1, 1)
        periods.append(MonthPeriod(start=cursor, end=next_month - timedelta(days=1)))
        cursor = next_month
    return periods


class ProcurementCollectionService:
    def __init__(
        self,
        *,
        api_client: ProcurementApiClient,
        agency_code: str,
        agency_name: str,
        workers: int = 3,
        progress: ProgressCallback | None = None,
    ) -> None:
        self.api_client = api_client
        self.agency_code = agency_code.strip()
        self.agency_name = agency_name.strip()
        self.workers = max(1, workers)
        self.progress = progress or (lambda _message: None)
        if not self.agency_code or not self.agency_name:
            raise ValueError("대상 기관 코드와 기관명이 모두 필요합니다.")

    @staticmethod
    def ensure_storage(
        *,
        legacy_agency_code: str = "",
        legacy_agency_name: str = "",
    ) -> None:
        ddl_statements = (
            "CREATE SCHEMA IF NOT EXISTS procurement_graph",
            """
            CREATE TABLE IF NOT EXISTS procurement_graph.collection_jobs (
                id BIGSERIAL PRIMARY KEY,
                agency_code VARCHAR(50) NOT NULL,
                agency_name VARCHAR(300) NOT NULL,
                api_name VARCHAR(50) NOT NULL,
                operation_name VARCHAR(120) NOT NULL,
                business_type VARCHAR(20) NOT NULL,
                period_start DATE NOT NULL,
                period_end DATE NOT NULL,
                page_no INTEGER NOT NULL DEFAULT 1,
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                total_count INTEGER,
                collected_count INTEGER NOT NULL DEFAULT 0,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                started_at TIMESTAMPTZ,
                completed_at TIMESTAMPTZ,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE(agency_code, operation_name, business_type, period_start, period_end, page_no)
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS procurement_graph.api_raw_pages (
                id BIGSERIAL PRIMARY KEY,
                collection_job_id BIGINT NOT NULL
                    REFERENCES procurement_graph.collection_jobs(id),
                request_params JSONB NOT NULL,
                response_body JSONB NOT NULL,
                response_hash VARCHAR(64),
                item_count INTEGER NOT NULL DEFAULT 0,
                fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                UNIQUE(collection_job_id)
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_collection_jobs_status_period
            ON procurement_graph.collection_jobs(status, period_start, period_end)
            """,
            """
            CREATE INDEX IF NOT EXISTS ix_api_raw_pages_response_body
            ON procurement_graph.api_raw_pages USING GIN(response_body)
            """,
        )
        with engine.begin() as connection:
            for statement in ddl_statements:
                connection.execute(text(statement))
            connection.execute(
                text(
                    """
                    ALTER TABLE procurement_graph.collection_jobs
                    ADD COLUMN IF NOT EXISTS agency_code VARCHAR(50)
                    """
                )
            )
            connection.execute(
                text(
                    """
                    ALTER TABLE procurement_graph.collection_jobs
                    ADD COLUMN IF NOT EXISTS agency_name VARCHAR(300)
                    """
                )
            )
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.collection_jobs
                    SET agency_code = COALESCE(NULLIF(agency_code, ''), :agency_code),
                        agency_name = COALESCE(NULLIF(agency_name, ''), :agency_name)
                    WHERE agency_code IS NULL OR agency_code = ''
                       OR agency_name IS NULL OR agency_name = ''
                    """
                ),
                {
                    "agency_code": legacy_agency_code.strip(),
                    "agency_name": legacy_agency_name.strip(),
                },
            )
            missing_identity = connection.execute(
                text(
                    """
                    SELECT count(*)
                    FROM procurement_graph.collection_jobs
                    WHERE agency_code IS NULL OR agency_code = ''
                       OR agency_name IS NULL OR agency_name = ''
                    """
                )
            ).scalar_one()
            if missing_identity:
                raise ValueError(
                    "기존 수집 작업에 부여할 기관 코드와 기관명이 필요합니다."
                )

            old_constraints = connection.execute(
                text(
                    """
                    SELECT conname
                    FROM pg_constraint
                    WHERE conrelid = 'procurement_graph.collection_jobs'::regclass
                      AND contype = 'u'
                      AND pg_get_constraintdef(oid) NOT ILIKE '%agency_code%'
                      AND pg_get_constraintdef(oid) ILIKE '%operation_name%'
                      AND pg_get_constraintdef(oid) ILIKE '%period_start%'
                    """
                )
            ).scalars().all()
            for constraint_name in old_constraints:
                quoted_name = str(constraint_name).replace('"', '""')
                connection.execute(
                    text(
                        "ALTER TABLE procurement_graph.collection_jobs "
                        f'DROP CONSTRAINT "{quoted_name}"'
                    )
                )
            connection.execute(
                text(
                    """
                    ALTER TABLE procurement_graph.collection_jobs
                    ALTER COLUMN agency_code SET NOT NULL,
                    ALTER COLUMN agency_name SET NOT NULL
                    """
                )
            )
            connection.execute(
                text(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS ux_collection_jobs_agency_operation_period_page
                    ON procurement_graph.collection_jobs (
                        agency_code, operation_name, business_type,
                        period_start, period_end, page_no
                    )
                    """
                )
            )

    def collect(
        self,
        *,
        start_month: str,
        end_month: str,
        business_types: list[str],
        api_names: set[str] | None = None,
        force: bool = False,
        retry_empty: bool = False,
    ) -> CollectionSummary:
        periods = iter_month_periods(start_month, end_month)
        operations = build_procurement_operations(business_types)
        if api_names:
            supported = {operation.api_name for operation in operations}
            unknown = sorted(api_names - supported)
            if unknown:
                raise ValueError(f"지원하지 않는 API 구분입니다: {', '.join(unknown)}")
            operations = [operation for operation in operations if operation.api_name in api_names]

        tasks = [(operation, period) for period in periods for operation in operations]
        summary = CollectionSummary(planned_month_operations=len(tasks))
        self.progress(
            f"수집 시작: {len(periods)}개월, 월별 API 작업 {len(tasks)}건, "
            f"동시 작업 {self.workers}개"
        )

        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            futures = {
                executor.submit(
                    self._collect_month_operation,
                    operation,
                    period,
                    force,
                    retry_empty,
                    summary,
                ): (
                    operation,
                    period,
                )
                for operation, period in tasks
            }
            for future in as_completed(futures):
                operation, period = futures[future]
                try:
                    future.result()
                except Exception as exc:  # final guard: each page normally handles its own failure
                    summary.add_page("failed")
                    self.progress(
                        f"[실패] {period.label} {operation.api_name}/"
                        f"{operation.business_type}: {type(exc).__name__}"
                    )

        return summary

    def _collect_month_operation(
        self,
        operation: ProcurementOperation,
        period: MonthPeriod,
        force: bool,
        retry_empty: bool,
        summary: CollectionSummary,
    ) -> None:
        first_page = self._collect_page(operation, period, 1, force, retry_empty)
        summary.add_page(first_page.status, first_page.item_count)
        if first_page.status == "failed":
            return

        page_size = self.api_client.page_size
        total_pages = max(1, (first_page.total_count + page_size - 1) // page_size)
        for page_no in range(2, total_pages + 1):
            result = self._collect_page(operation, period, page_no, force, False)
            summary.add_page(result.status, result.item_count)

        self.progress(
            f"[{period.label}] {operation.api_name}/{operation.business_type}/"
            f"{operation.job_suffix or 'default'}: {first_page.total_count}건"
        )

    def _collect_page(
        self,
        operation: ProcurementOperation,
        period: MonthPeriod,
        page_no: int,
        force: bool,
        retry_empty: bool,
    ) -> PageCollectionResult:
        job_id, current_status, total_count = self._claim_job(
            operation,
            period,
            page_no,
            force,
            retry_empty,
        )
        if current_status == "completed" and not force:
            return PageCollectionResult(
                status="skipped",
                total_count=total_count or 0,
                item_count=0,
            )

        try:
            page = self.api_client.fetch_page(
                operation,
                period_start=period.start,
                period_end=period.end,
                page_no=page_no,
                agency_code=self.agency_code,
                agency_name=self.agency_name,
            )
            self._save_page(job_id, page)
            return PageCollectionResult(
                status="completed",
                total_count=page.total_count,
                item_count=page.item_count,
            )
        except Exception as exc:
            self._mark_failed(job_id, f"{type(exc).__name__}: {exc}")
            self.progress(
                f"[실패] {period.label} {operation.api_name}/{operation.business_type}/"
                f"{operation.job_suffix or 'default'} page={page_no}: {type(exc).__name__}"
            )
            return PageCollectionResult(status="failed", total_count=0, item_count=0)

    def _claim_job(
        self,
        operation: ProcurementOperation,
        period: MonthPeriod,
        page_no: int,
        force: bool,
        retry_empty: bool,
    ) -> tuple[int, str, int | None]:
        insert_sql = text(
            """
            INSERT INTO procurement_graph.collection_jobs (
                agency_code, agency_name,
                api_name, operation_name, business_type,
                period_start, period_end, page_no, status
            ) VALUES (
                :agency_code, :agency_name,
                :api_name, :operation_name, :business_type,
                :period_start, :period_end, :page_no, 'pending'
            )
            ON CONFLICT (
                agency_code, operation_name, business_type,
                period_start, period_end, page_no
            )
            DO UPDATE SET agency_name = EXCLUDED.agency_name, updated_at = NOW()
            RETURNING id, status, total_count
            """
        )
        params = {
            "agency_code": self.agency_code,
            "agency_name": self.agency_name,
            "api_name": operation.api_name,
            "operation_name": operation.job_operation_name,
            "business_type": operation.business_type,
            "period_start": period.start,
            "period_end": period.end,
            "page_no": page_no,
        }
        with engine.begin() as connection:
            row = connection.execute(insert_sql, params).mappings().one()
            should_retry_empty = (
                retry_empty
                and page_no == 1
                and int(row["total_count"] or 0) == 0
            )
            if row["status"] == "completed" and not force and not should_retry_empty:
                return int(row["id"]), str(row["status"]), row["total_count"]

            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.collection_jobs
                    SET status = 'running',
                        attempt_count = attempt_count + 1,
                        last_error = NULL,
                        started_at = NOW(),
                        completed_at = NULL,
                        updated_at = NOW()
                    WHERE id = :job_id
                    """
                ),
                {"job_id": row["id"]},
            )
            return int(row["id"]), "running", row["total_count"]

    @staticmethod
    def _save_page(job_id: int, page: ProcurementPage) -> None:
        response_json = json.dumps(
            page.payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        params_json = json.dumps(page.request_params, ensure_ascii=False, sort_keys=True)
        response_hash = hashlib.sha256(response_json.encode("utf-8")).hexdigest()
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO procurement_graph.api_raw_pages (
                        collection_job_id, request_params, response_body,
                        response_hash, item_count, fetched_at
                    ) VALUES (
                        :job_id, CAST(:request_params AS JSONB), CAST(:response_body AS JSONB),
                        :response_hash, :item_count, NOW()
                    )
                    ON CONFLICT (collection_job_id) DO UPDATE SET
                        request_params = EXCLUDED.request_params,
                        response_body = EXCLUDED.response_body,
                        response_hash = EXCLUDED.response_hash,
                        item_count = EXCLUDED.item_count,
                        fetched_at = NOW()
                    """
                ),
                {
                    "job_id": job_id,
                    "request_params": params_json,
                    "response_body": response_json,
                    "response_hash": response_hash,
                    "item_count": page.item_count,
                },
            )
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.collection_jobs
                    SET status = 'completed',
                        total_count = :total_count,
                        collected_count = :item_count,
                        last_error = NULL,
                        completed_at = NOW(),
                        updated_at = NOW()
                    WHERE id = :job_id
                    """
                ),
                {
                    "job_id": job_id,
                    "total_count": page.total_count,
                    "item_count": page.item_count,
                },
            )

    @staticmethod
    def _mark_failed(job_id: int, error_message: str) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.collection_jobs
                    SET status = 'failed',
                        last_error = :last_error,
                        completed_at = NOW(),
                        updated_at = NOW()
                    WHERE id = :job_id
                    """
                ),
                {"job_id": job_id, "last_error": error_message[:4000]},
            )
