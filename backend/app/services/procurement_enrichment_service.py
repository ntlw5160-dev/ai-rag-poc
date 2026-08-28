from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path
import threading
import time
from typing import Any, Callable

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.config import settings
from app.database import engine
from app.services.procurement_api_client import ProcurementApiClient, ProcurementPage
from app.services.procurement_normalization import (
    decimal_value,
    extract_response_items,
    first_text,
    int_value,
    parse_api_datetime,
    normalized_name,
    supplier_identity,
)


PROJECT_ROOT = Path(__file__).resolve().parents[3]
MIGRATION_PATH = PROJECT_ROOT / "database" / "migrations" / "006_procurement_enrichment.sql"
OPENING_OPERATION = "getOpengResultListInfoOpengCompt"
SUPPLIER_OPERATIONS = (
    "getPrcrmntCorpBasicInfo02",
    "getPrcrmntCorpIndstrytyInfo02",
    "getPrcrmntCorpSplyPrdctInfo02",
)
ProgressCallback = Callable[[str], None]


@dataclass
class EnrichmentSummary:
    participant_targets: int = 0
    profile_targets: int = 0
    agency_targets: int = 0
    completed_targets: int = 0
    skipped_targets: int = 0
    failed_targets: int = 0
    collected_items: int = 0


@dataclass(frozen=True)
class TargetResult:
    status: str
    item_count: int


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _yes(value: Any) -> bool:
    return str(value or "").strip().upper() == "Y"


class ProcurementEnrichmentService:
    def __init__(
        self,
        *,
        api_client: ProcurementApiClient,
        workers: int | None = None,
        progress: ProgressCallback | None = None,
    ) -> None:
        self.api_client = api_client
        self.workers = max(1, workers or settings.procurement_enrichment_workers)
        self.progress = progress or (lambda _message: None)
        self._progress_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._last_request_at = 0.0
        self._processed_targets = 0

    @staticmethod
    def ensure_storage() -> None:
        migration = MIGRATION_PATH.read_text(encoding="utf-8")
        statements = [statement.strip() for statement in migration.split(";") if statement.strip()]
        with engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))

    def run(
        self,
        *,
        include_participants: bool = True,
        include_profiles: bool = True,
        force: bool = False,
        limit: int | None = None,
        all_supplier_profiles: bool = False,
        it_only: bool = False,
        agency_codes: list[str] | None = None,
        missing_participants_only: bool = False,
    ) -> EnrichmentSummary:
        self.ensure_storage()
        summary = EnrichmentSummary()
        if include_participants:
            bid_targets = self._bid_targets(
                limit,
                it_only=it_only,
                agency_codes=agency_codes,
                missing_participants_only=missing_participants_only,
            )
            summary.participant_targets = len(bid_targets)
            self.progress(f"전체 투찰업체 수집 대상: {len(bid_targets)}개 공고")
            self._run_targets(
                bid_targets,
                worker=lambda target: self._collect_participants(
                    target,
                    force or missing_participants_only,
                ),
                summary=summary,
                label="투찰업체",
            )

        if include_profiles:
            supplier_targets = self._supplier_targets(
                limit,
                include_all=all_supplier_profiles,
            )
            summary.profile_targets = len(supplier_targets)
            self.progress(f"업체정보 보강 대상: {len(supplier_targets)}개 업체")
            self._run_targets(
                supplier_targets,
                worker=lambda target: self._collect_supplier_profile(target, force),
                summary=summary,
                label="업체정보",
            )
            agency_targets = self._agency_targets(limit)
            summary.agency_targets = len(agency_targets)
            self.progress(f"기관정보 보강 대상: {len(agency_targets)}개 기관")
            self._run_targets(
                agency_targets,
                worker=lambda target: self._collect_agency_profile(target, force),
                summary=summary,
                label="기관정보",
            )
        return summary

    def _run_targets(
        self,
        targets: list[dict[str, Any]],
        *,
        worker: Callable[[dict[str, Any]], TargetResult],
        summary: EnrichmentSummary,
        label: str,
    ) -> None:
        total = len(targets)
        self._processed_targets = 0
        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            futures = {executor.submit(worker, target): target for target in targets}
            for future in as_completed(futures):
                try:
                    result = future.result()
                except Exception as exc:
                    result = TargetResult("failed", 0)
                    self.progress(f"[{label} 실패] {type(exc).__name__}: {exc}")
                if result.status == "completed":
                    summary.completed_targets += 1
                    summary.collected_items += result.item_count
                elif result.status == "skipped":
                    summary.skipped_targets += 1
                else:
                    summary.failed_targets += 1
                with self._progress_lock:
                    self._processed_targets += 1
                    processed = self._processed_targets
                if processed % 25 == 0 or processed == total:
                    self.progress(f"{label}: {processed}/{total}개 처리")

    @staticmethod
    def _bid_targets(
        limit: int | None,
        *,
        it_only: bool = False,
        agency_codes: list[str] | None = None,
        missing_participants_only: bool = False,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT bid_key, bid_notice_no, bid_notice_ord
            FROM procurement_graph.bid_notices
            WHERE bid_notice_no <> ''
        """
        params: dict[str, Any] = {}
        if it_only:
            sql += " AND COALESCE(is_it, FALSE)=TRUE"
        normalized_codes = sorted(
            {
                str(code).strip()
                for code in (agency_codes or [])
                if str(code).strip()
            }
        )
        if normalized_codes:
            sql += " AND (notice_agency_key = ANY(:agency_codes) OR demand_agency_key = ANY(:agency_codes))"
            params["agency_codes"] = normalized_codes
        if missing_participants_only:
            sql += """
                AND NOT EXISTS (
                    SELECT 1
                    FROM procurement_graph.bid_participations participation
                    WHERE participation.bid_key = procurement_graph.bid_notices.bid_key
                )
            """
        sql += " ORDER BY bid_key"
        if limit:
            sql += " LIMIT :limit"
            params["limit"] = max(1, limit)
        with engine.connect() as connection:
            return [dict(row) for row in connection.execute(text(sql), params).mappings().all()]

    @staticmethod
    def _supplier_targets(
        limit: int | None,
        *,
        include_all: bool,
    ) -> list[dict[str, Any]]:
        sql = """
            SELECT s.supplier_key, s.business_no, s.normalized_name,
                   EXISTS(
                       SELECT 1
                       FROM procurement_graph.contract_suppliers cs
                       WHERE cs.supplier_key=s.supplier_key
                   ) AS is_awarded_supplier
            FROM procurement_graph.suppliers s
            WHERE s.business_no IS NOT NULL AND s.business_no <> ''
            ORDER BY s.supplier_key
        """
        with engine.connect() as connection:
            rows = [dict(row) for row in connection.execute(text(sql)).mappings().all()]

        if not include_all:
            tracked_names = {
                normalized_name(name)
                for name in settings.procurement_tracked_supplier_names.split(",")
                if name.strip()
            }
            our_company_bizno = "".join(
                character
                for character in settings.procurement_our_company_bizno
                if character.isdigit()
            )
            rows = [
                row
                for row in rows
                if row["is_awarded_supplier"]
                or row["business_no"] == our_company_bizno
                or row["normalized_name"] in tracked_names
            ]
        if limit:
            rows = rows[: max(1, limit)]
        return rows

    @staticmethod
    def _agency_targets(limit: int | None) -> list[dict[str, Any]]:
        sql = """
            SELECT agency_key, agency_code, name
            FROM procurement_graph.agencies
            WHERE agency_code IS NOT NULL AND agency_code <> ''
            ORDER BY agency_key
        """
        params: dict[str, Any] = {}
        if limit:
            sql += " LIMIT :limit"
            params["limit"] = max(1, limit)
        with engine.connect() as connection:
            return [dict(row) for row in connection.execute(text(sql), params).mappings().all()]

    def _collect_participants(self, target: dict[str, Any], force: bool) -> TargetResult:
        params = {
            "bidNtceNo": target["bid_notice_no"],
            "bidNtceOrd": target.get("bid_notice_ord") or "000",
        }
        endpoint = f"{settings.nara_result_api_base_url.rstrip('/')}/{OPENING_OPERATION}"
        return self._collect_paged_target(
            target_type="bid_notice",
            target_key=target["bid_key"],
            operation_name=OPENING_OPERATION,
            endpoint_url=endpoint,
            params=params,
            force=force,
            normalizer=lambda connection, items: self._normalize_participants(
                connection, target["bid_key"], items
            ),
        )

    def _collect_supplier_profile(self, target: dict[str, Any], force: bool) -> TargetResult:
        statuses: list[str] = []
        total_items = 0
        for operation_name in SUPPLIER_OPERATIONS:
            endpoint = (
                f"{settings.procurement_user_info_base_url.rstrip('/')}/{operation_name}"
            )
            params: dict[str, Any] = {"bizno": target["business_no"]}
            if operation_name == "getPrcrmntCorpBasicInfo02":
                params["inqryDiv"] = "3"
            else:
                params["inqryDiv"] = "1"
            params["ServiceKey"] = self.api_client.service_key
            result = self._collect_paged_target(
                target_type="supplier",
                target_key=target["supplier_key"],
                operation_name=operation_name,
                endpoint_url=endpoint,
                params=params,
                force=force,
                normalizer=lambda connection, items, op=operation_name: self._normalize_supplier_items(
                    connection, target["supplier_key"], op, items
                ),
            )
            statuses.append(result.status)
            total_items += result.item_count
        if "failed" in statuses:
            return TargetResult("failed", total_items)
        if statuses and all(status == "skipped" for status in statuses):
            return TargetResult("skipped", 0)
        return TargetResult("completed", total_items)

    def _collect_agency_profile(self, target: dict[str, Any], force: bool) -> TargetResult:
        operation_name = "getDminsttInfo02"
        endpoint = f"{settings.procurement_user_info_base_url.rstrip('/')}/{operation_name}"
        return self._collect_paged_target(
            target_type="agency",
            target_key=target["agency_key"],
            operation_name=operation_name,
            endpoint_url=endpoint,
            params={
                "ServiceKey": self.api_client.service_key,
                "inqryDiv": "1",
                "inqryBgnDt": "200001010000",
                "inqryEndDt": datetime.now().strftime("%Y%m%d%H%M"),
                "dminsttCd": target["agency_code"],
            },
            force=force,
            normalizer=lambda connection, items: self._normalize_agency_items(
                connection, target["agency_key"], items
            ),
        )

    def _collect_paged_target(
        self,
        *,
        target_type: str,
        target_key: str,
        operation_name: str,
        endpoint_url: str,
        params: dict[str, Any],
        force: bool,
        normalizer: Callable[[Connection, list[dict[str, Any]]], None],
    ) -> TargetResult:
        first = self._collect_page(
            target_type=target_type,
            target_key=target_key,
            operation_name=operation_name,
            endpoint_url=endpoint_url,
            params=params,
            page_no=1,
            force=force,
            normalizer=normalizer,
        )
        if first.status == "failed":
            return first
        total_items = first.item_count
        page_size = self.api_client.page_size
        total_pages = max(1, (first.total_count + page_size - 1) // page_size)
        statuses = [first.status]
        for page_no in range(2, total_pages + 1):
            result = self._collect_page(
                target_type=target_type,
                target_key=target_key,
                operation_name=operation_name,
                endpoint_url=endpoint_url,
                params=params,
                page_no=page_no,
                force=force,
                normalizer=normalizer,
            )
            statuses.append(result.status)
            total_items += result.item_count
            if result.status == "failed":
                return TargetResult("failed", total_items)
        if all(status == "skipped" for status in statuses):
            return TargetResult("skipped", 0)
        return TargetResult("completed", total_items)

    def _collect_page(
        self,
        *,
        target_type: str,
        target_key: str,
        operation_name: str,
        endpoint_url: str,
        params: dict[str, Any],
        page_no: int,
        force: bool,
        normalizer: Callable[[Connection, list[dict[str, Any]]], None],
    ) -> _PageResult:
        job_id, status, total_count = self._claim_job(
            target_type, target_key, operation_name, page_no, force
        )
        if status == "completed" and not force:
            return _PageResult("skipped", int(total_count or 0), 0)
        try:
            self._wait_for_request_slot()
            page = self.api_client.fetch_endpoint_page(
                endpoint_url=endpoint_url,
                api_name="procurement_enrichment",
                operation_name=operation_name,
                params={**params, "pageNo": page_no},
            )
            self._save_and_normalize(job_id, page, normalizer)
            return _PageResult("completed", page.total_count, page.item_count)
        except Exception as exc:
            self._mark_failed(job_id, f"{type(exc).__name__}: {exc}")
            return _PageResult("failed", 0, 0)

    def _wait_for_request_slot(self) -> None:
        interval = max(0.0, settings.procurement_enrichment_request_interval_seconds)
        if interval <= 0:
            return
        with self._request_lock:
            elapsed = time.monotonic() - self._last_request_at
            if elapsed < interval:
                time.sleep(interval - elapsed)
            self._last_request_at = time.monotonic()

    @staticmethod
    def _claim_job(
        target_type: str,
        target_key: str,
        operation_name: str,
        page_no: int,
        force: bool,
    ) -> tuple[int, str, int | None]:
        with engine.begin() as connection:
            row = connection.execute(
                text(
                    """
                    INSERT INTO procurement_graph.enrichment_jobs(
                        target_type, target_key, operation_name, page_no, status
                    ) VALUES (:target_type, :target_key, :operation_name, :page_no, 'pending')
                    ON CONFLICT(target_type, target_key, operation_name, page_no)
                    DO UPDATE SET updated_at=NOW()
                    RETURNING id, status, total_count
                    """
                ),
                {
                    "target_type": target_type,
                    "target_key": target_key,
                    "operation_name": operation_name,
                    "page_no": page_no,
                },
            ).mappings().one()
            if row["status"] == "completed" and not force:
                return int(row["id"]), "completed", row["total_count"]
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.enrichment_jobs
                    SET status='running', attempt_count=attempt_count+1,
                        last_error=NULL, started_at=NOW(), completed_at=NULL, updated_at=NOW()
                    WHERE id=:job_id
                    """
                ),
                {"job_id": row["id"]},
            )
            return int(row["id"]), "running", row["total_count"]

    @staticmethod
    def _save_and_normalize(
        job_id: int,
        page: ProcurementPage,
        normalizer: Callable[[Connection, list[dict[str, Any]]], None],
    ) -> None:
        response_json = _json(page.payload)
        request_json = _json(page.request_params)
        response_hash = hashlib.sha256(response_json.encode("utf-8")).hexdigest()
        items = extract_response_items(page.payload)
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO procurement_graph.enrichment_raw_pages(
                        enrichment_job_id, request_params, response_body,
                        response_hash, item_count, fetched_at
                    ) VALUES (
                        :job_id, CAST(:request_params AS JSONB), CAST(:response_body AS JSONB),
                        :response_hash, :item_count, NOW()
                    )
                    ON CONFLICT(enrichment_job_id) DO UPDATE SET
                        request_params=EXCLUDED.request_params,
                        response_body=EXCLUDED.response_body,
                        response_hash=EXCLUDED.response_hash,
                        item_count=EXCLUDED.item_count,
                        fetched_at=NOW()
                    """
                ),
                {
                    "job_id": job_id,
                    "request_params": request_json,
                    "response_body": response_json,
                    "response_hash": response_hash,
                    "item_count": page.item_count,
                },
            )
            normalizer(connection, items)
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.enrichment_jobs
                    SET status='completed', total_count=:total_count,
                        collected_count=:item_count, last_error=NULL,
                        completed_at=NOW(), updated_at=NOW()
                    WHERE id=:job_id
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
                    UPDATE procurement_graph.enrichment_jobs
                    SET status='failed', last_error=:last_error,
                        completed_at=NOW(), updated_at=NOW()
                    WHERE id=:job_id
                    """
                ),
                {"job_id": job_id, "last_error": error_message[:4000]},
            )

    @staticmethod
    def _upsert_supplier(connection: Connection, item: dict[str, Any]) -> str | None:
        supplier = supplier_identity(
            first_text(item, "prcbdrBizno", "bizno"),
            first_text(item, "prcbdrNm", "corpNm"),
            first_text(item, "prcbdrCeoNm", "ceoNm"),
        )
        if not supplier:
            return None
        connection.execute(
            text(
                """
                INSERT INTO procurement_graph.suppliers(
                    supplier_key, business_no, name, normalized_name, ceo_name
                ) VALUES (
                    :supplier_key, NULLIF(:business_no,''), :name,
                    :normalized_name, NULLIF(:ceo_name,'')
                )
                ON CONFLICT(supplier_key) DO UPDATE SET
                    business_no=COALESCE(NULLIF(EXCLUDED.business_no,''), suppliers.business_no),
                    name=COALESCE(NULLIF(EXCLUDED.name,''), suppliers.name),
                    normalized_name=COALESCE(NULLIF(EXCLUDED.normalized_name,''), suppliers.normalized_name),
                    ceo_name=COALESCE(NULLIF(EXCLUDED.ceo_name,''), suppliers.ceo_name),
                    updated_at=NOW()
                """
            ),
            supplier,
        )
        return supplier["supplier_key"]

    @classmethod
    def _normalize_participants(
        cls,
        connection: Connection,
        bid_key: str,
        items: list[dict[str, Any]],
    ) -> None:
        for item in items:
            supplier_key = cls._upsert_supplier(connection, item)
            if not supplier_key:
                continue
            rank = int_value(item.get("opengRank"))
            result_status = first_text(item, "rmrk", "opengRsltDivNm")
            source_kind = "opening_detail:{0}:{1}".format(
                first_text(item, "bidClsfcNo") or "0",
                first_text(item, "rbidNo") or "000",
            )
            connection.execute(
                text(
                    """
                    INSERT INTO procurement_graph.bid_participations(
                        bid_key, supplier_key, source_kind, participation_role,
                        bid_amount, bid_rate, result_status, bid_rank, bid_datetime,
                        price_score, technology_score, technology_raw_score,
                        total_score, is_winner, raw_item
                    ) VALUES (
                        :bid_key, :supplier_key, :source_kind, 'participant',
                        :bid_amount, :bid_rate, NULLIF(:result_status,''), :bid_rank,
                        :bid_datetime, :price_score, :technology_score,
                        :technology_raw_score, :total_score, :is_winner,
                        CAST(:raw_item AS JSONB)
                    )
                    ON CONFLICT(bid_key, supplier_key, source_kind, participation_role)
                    DO UPDATE SET
                        bid_amount=COALESCE(EXCLUDED.bid_amount, bid_participations.bid_amount),
                        bid_rate=COALESCE(EXCLUDED.bid_rate, bid_participations.bid_rate),
                        result_status=COALESCE(NULLIF(EXCLUDED.result_status,''), bid_participations.result_status),
                        bid_rank=COALESCE(EXCLUDED.bid_rank, bid_participations.bid_rank),
                        bid_datetime=COALESCE(EXCLUDED.bid_datetime, bid_participations.bid_datetime),
                        price_score=COALESCE(EXCLUDED.price_score, bid_participations.price_score),
                        technology_score=COALESCE(EXCLUDED.technology_score, bid_participations.technology_score),
                        technology_raw_score=COALESCE(EXCLUDED.technology_raw_score, bid_participations.technology_raw_score),
                        total_score=COALESCE(EXCLUDED.total_score, bid_participations.total_score),
                        is_winner=EXCLUDED.is_winner,
                        raw_item=EXCLUDED.raw_item,
                        updated_at=NOW()
                    """
                ),
                {
                    "bid_key": bid_key,
                    "supplier_key": supplier_key,
                    "source_kind": source_kind,
                    "bid_amount": decimal_value(item.get("bidprcAmt")),
                    "bid_rate": decimal_value(item.get("bidprcrt")),
                    "result_status": result_status,
                    "bid_rank": rank,
                    "bid_datetime": parse_api_datetime(item.get("bidprcDt")),
                    "price_score": decimal_value(item.get("bidPrceEvlVal")),
                    "technology_score": decimal_value(item.get("techEvlVal")),
                    "technology_raw_score": decimal_value(item.get("techEvlNaturVal")),
                    "total_score": decimal_value(item.get("totalEvlAmtVal")),
                    # 개찰 상세 비고에는 '낙찰하한선 미달'처럼 낙찰자가 아닌
                    # 항목에도 '낙찰'이라는 단어가 포함된다. 실제 낙찰 여부는
                    # successful_bid 원천의 participation_role='winner'로만 판정한다.
                    "is_winner": False,
                    "raw_item": _json(item),
                },
            )

    @classmethod
    def _normalize_supplier_items(
        cls,
        connection: Connection,
        supplier_key: str,
        operation_name: str,
        items: list[dict[str, Any]],
    ) -> None:
        if operation_name == "getPrcrmntCorpBasicInfo02":
            for item in items:
                returned_key = cls._upsert_supplier(connection, item) or supplier_key
                connection.execute(
                    text(
                        """
                        INSERT INTO procurement_graph.supplier_profiles(
                            supplier_key, english_name, opening_date, region_code,
                            region_name, postal_code, address, detail_address,
                            phone, fax, country_name, homepage,
                            manufacturer_division_code, manufacturer_division_name,
                            employee_count, business_division_codes,
                            business_division_names, head_office_division_name,
                            registered_at, changed_at, raw_item
                        ) VALUES (
                            :supplier_key, NULLIF(:english_name,''), :opening_date,
                            NULLIF(:region_code,''), NULLIF(:region_name,''),
                            NULLIF(:postal_code,''), NULLIF(:address,''),
                            NULLIF(:detail_address,''), NULLIF(:phone,''),
                            NULLIF(:fax,''), NULLIF(:country_name,''),
                            NULLIF(:homepage,''), NULLIF(:manufacturer_division_code,''),
                            NULLIF(:manufacturer_division_name,''), :employee_count,
                            NULLIF(:business_division_codes,''),
                            NULLIF(:business_division_names,''),
                            NULLIF(:head_office_division_name,''),
                            :registered_at, :changed_at, CAST(:raw_item AS JSONB)
                        )
                        ON CONFLICT(supplier_key) DO UPDATE SET
                            english_name=EXCLUDED.english_name,
                            opening_date=EXCLUDED.opening_date,
                            region_code=EXCLUDED.region_code,
                            region_name=EXCLUDED.region_name,
                            postal_code=EXCLUDED.postal_code,
                            address=EXCLUDED.address,
                            detail_address=EXCLUDED.detail_address,
                            phone=EXCLUDED.phone,
                            fax=EXCLUDED.fax,
                            country_name=EXCLUDED.country_name,
                            homepage=EXCLUDED.homepage,
                            manufacturer_division_code=EXCLUDED.manufacturer_division_code,
                            manufacturer_division_name=EXCLUDED.manufacturer_division_name,
                            employee_count=EXCLUDED.employee_count,
                            business_division_codes=EXCLUDED.business_division_codes,
                            business_division_names=EXCLUDED.business_division_names,
                            head_office_division_name=EXCLUDED.head_office_division_name,
                            registered_at=EXCLUDED.registered_at,
                            changed_at=EXCLUDED.changed_at,
                            raw_item=EXCLUDED.raw_item,
                            updated_at=NOW()
                        """
                    ),
                    {
                        "supplier_key": returned_key,
                        "english_name": first_text(item, "engCorpNm"),
                        "opening_date": parse_api_datetime(item.get("opbizDt")),
                        "region_code": first_text(item, "rgnCd"),
                        "region_name": first_text(item, "rgnNm"),
                        "postal_code": first_text(item, "zip"),
                        "address": first_text(item, "adrs"),
                        "detail_address": first_text(item, "dtlAdrs"),
                        "phone": first_text(item, "telNo"),
                        "fax": first_text(item, "faxNo"),
                        "country_name": first_text(item, "cntryNm"),
                        "homepage": first_text(item, "hmpgAdrs"),
                        "manufacturer_division_code": first_text(item, "mnfctDivCd"),
                        "manufacturer_division_name": first_text(item, "mnfctDivNm"),
                        "employee_count": int_value(item.get("emplyeNum")),
                        "business_division_codes": first_text(item, "corpBsnsDivCd"),
                        "business_division_names": first_text(item, "corpBsnsDivNm"),
                        "head_office_division_name": first_text(item, "hdoffceDivNm"),
                        "registered_at": parse_api_datetime(item.get("rgstDt")),
                        "changed_at": parse_api_datetime(item.get("chgDt")),
                        "raw_item": _json(item),
                    },
                )

        elif operation_name == "getPrcrmntCorpIndstrytyInfo02":
            for item in items:
                code = first_text(item, "indstrytyCd")
                if not code:
                    continue
                connection.execute(
                    text(
                        """
                        INSERT INTO procurement_graph.supplier_industries(
                            supplier_key, industry_code, industry_name,
                            registered_at, valid_until, status_name,
                            is_representative, raw_item
                        ) VALUES (
                            :supplier_key, :industry_code, NULLIF(:industry_name,''),
                            :registered_at, :valid_until, NULLIF(:status_name,''),
                            :is_representative, CAST(:raw_item AS JSONB)
                        )
                        ON CONFLICT(supplier_key, industry_code) DO UPDATE SET
                            industry_name=EXCLUDED.industry_name,
                            registered_at=EXCLUDED.registered_at,
                            valid_until=EXCLUDED.valid_until,
                            status_name=EXCLUDED.status_name,
                            is_representative=EXCLUDED.is_representative,
                            raw_item=EXCLUDED.raw_item,
                            updated_at=NOW()
                        """
                    ),
                    {
                        "supplier_key": supplier_key,
                        "industry_code": code,
                        "industry_name": first_text(item, "indstrytyNm"),
                        "registered_at": parse_api_datetime(item.get("rgstDt")),
                        "valid_until": parse_api_datetime(item.get("vldPrdExprtDt")),
                        "status_name": first_text(item, "indstrytyStatsNm"),
                        "is_representative": _yes(item.get("rprsntIndstrytyYn")),
                        "raw_item": _json(item),
                    },
                )
        elif operation_name == "getPrcrmntCorpSplyPrdctInfo02":
            for item in items:
                code = first_text(item, "dtilPrdctClsfcNo")
                if not code:
                    continue
                connection.execute(
                    text(
                        """
                        INSERT INTO procurement_graph.supplier_products(
                            supplier_key, product_code, product_name,
                            registered_at, changed_at, is_representative,
                            is_manufacturer, raw_item
                        ) VALUES (
                            :supplier_key, :product_code, NULLIF(:product_name,''),
                            :registered_at, :changed_at, :is_representative,
                            :is_manufacturer, CAST(:raw_item AS JSONB)
                        )
                        ON CONFLICT(supplier_key, product_code) DO UPDATE SET
                            product_name=EXCLUDED.product_name,
                            registered_at=EXCLUDED.registered_at,
                            changed_at=EXCLUDED.changed_at,
                            is_representative=EXCLUDED.is_representative,
                            is_manufacturer=EXCLUDED.is_manufacturer,
                            raw_item=EXCLUDED.raw_item,
                            updated_at=NOW()
                        """
                    ),
                    {
                        "supplier_key": supplier_key,
                        "product_code": code,
                        "product_name": first_text(item, "dtilPrdctClsfcNoNm"),
                        "registered_at": parse_api_datetime(item.get("rgstDt")),
                        "changed_at": parse_api_datetime(item.get("chgDt")),
                        "is_representative": _yes(item.get("rprsntPrdctClsfcNoNmYn")),
                        "is_manufacturer": _yes(item.get("mnfctYn")),
                        "raw_item": _json(item),
                    },
                )

    @staticmethod
    def _normalize_agency_items(
        connection: Connection,
        agency_key: str,
        items: list[dict[str, Any]],
    ) -> None:
        columns = {
            "business_no": "bizno",
            "corporation_registration_no": "corprtRgstNo",
            "abbreviation_name": "dminsttAbrvtNm",
            "english_name": "dminsttEngNm",
            "jurisdiction_name": "jrsdctnDivNm",
            "institution_type_large": "insttTyCdLrgclsfcNm",
            "institution_type_middle": "insttTyCdMidclsfcNm",
            "institution_type_small": "insttTyCdSmlclsfcNm",
            "business_condition_name": "bizcndtnNm",
            "industry_name": "indstrytyNm",
            "region_code": "rgnCd",
            "region_name": "rgnNm",
            "postal_code": "zip",
            "address": "adrs",
            "detail_address": "dtlAdrs",
            "phone": "telNo",
            "fax": "faxNo",
            "homepage": "hmpgAdrs",
            "top_level_agency_code": "toplvlInsttCd",
            "top_level_agency_name": "toplvlInsttNm",
        }
        for item in items:
            values = {name: first_text(item, source) for name, source in columns.items()}
            values.update(
                {
                    "agency_key": agency_key,
                    "agency_code": first_text(item, "dminsttCd"),
                    "agency_name": first_text(item, "dminsttNm"),
                    "registered_at": parse_api_datetime(item.get("rgstDt")),
                    "changed_at": parse_api_datetime(item.get("chgDt")),
                    "raw_item": _json(item),
                }
            )
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.agencies
                    SET agency_code=COALESCE(NULLIF(:agency_code,''), agency_code),
                        name=COALESCE(NULLIF(:agency_name,''), name),
                        updated_at=NOW()
                    WHERE agency_key=:agency_key
                    """
                ),
                values,
            )
            connection.execute(
                text(
                    """
                    INSERT INTO procurement_graph.agency_profiles(
                        agency_key, business_no, corporation_registration_no,
                        abbreviation_name, english_name, jurisdiction_name,
                        institution_type_large, institution_type_middle,
                        institution_type_small, business_condition_name,
                        industry_name, region_code, region_name, postal_code,
                        address, detail_address, phone, fax, homepage,
                        top_level_agency_code, top_level_agency_name,
                        registered_at, changed_at, raw_item
                    ) VALUES (
                        :agency_key, NULLIF(:business_no,''),
                        NULLIF(:corporation_registration_no,''),
                        NULLIF(:abbreviation_name,''), NULLIF(:english_name,''),
                        NULLIF(:jurisdiction_name,''), NULLIF(:institution_type_large,''),
                        NULLIF(:institution_type_middle,''), NULLIF(:institution_type_small,''),
                        NULLIF(:business_condition_name,''), NULLIF(:industry_name,''),
                        NULLIF(:region_code,''), NULLIF(:region_name,''),
                        NULLIF(:postal_code,''), NULLIF(:address,''),
                        NULLIF(:detail_address,''), NULLIF(:phone,''), NULLIF(:fax,''),
                        NULLIF(:homepage,''), NULLIF(:top_level_agency_code,''),
                        NULLIF(:top_level_agency_name,''), :registered_at,
                        :changed_at, CAST(:raw_item AS JSONB)
                    )
                    ON CONFLICT(agency_key) DO UPDATE SET
                        business_no=EXCLUDED.business_no,
                        corporation_registration_no=EXCLUDED.corporation_registration_no,
                        abbreviation_name=EXCLUDED.abbreviation_name,
                        english_name=EXCLUDED.english_name,
                        jurisdiction_name=EXCLUDED.jurisdiction_name,
                        institution_type_large=EXCLUDED.institution_type_large,
                        institution_type_middle=EXCLUDED.institution_type_middle,
                        institution_type_small=EXCLUDED.institution_type_small,
                        business_condition_name=EXCLUDED.business_condition_name,
                        industry_name=EXCLUDED.industry_name,
                        region_code=EXCLUDED.region_code,
                        region_name=EXCLUDED.region_name,
                        postal_code=EXCLUDED.postal_code,
                        address=EXCLUDED.address,
                        detail_address=EXCLUDED.detail_address,
                        phone=EXCLUDED.phone,
                        fax=EXCLUDED.fax,
                        homepage=EXCLUDED.homepage,
                        top_level_agency_code=EXCLUDED.top_level_agency_code,
                        top_level_agency_name=EXCLUDED.top_level_agency_name,
                        registered_at=EXCLUDED.registered_at,
                        changed_at=EXCLUDED.changed_at,
                        raw_item=EXCLUDED.raw_item,
                        updated_at=NOW()
                    """
                ),
                values,
            )


@dataclass(frozen=True)
class _PageResult:
    status: str
    total_count: int
    item_count: int
