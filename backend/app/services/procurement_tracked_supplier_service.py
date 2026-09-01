from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import re
from typing import Any, Callable

from sqlalchemy import text

from app.config import settings
from app.database import engine
from app.services.nara_result_service import get_bid_opening_details, search_bid_results
from app.services.procurement_enrichment_service import ProcurementEnrichmentService
from app.services.procurement_it_classification import classify_it_text
from app.services.procurement_normalization import (
    bid_identity,
    build_search_text,
    detect_technologies,
    digits_only,
    normalized_name,
    stable_key,
    supplier_identity,
)
from app.services.procurement_api_client import CONTRACT_API_BASE_URL, ProcurementApiClient
from app.services.procurement_transform_service import ProcurementTransformService


ProgressCallback = Callable[[str], None]


@dataclass(frozen=True)
class TrackedSupplierTarget:
    tracked_key: str
    supplier_key: str
    business_no: str
    name: str
    normalized_name: str
    search_name: str
    is_our_company: bool


@dataclass
class TrackedSupplierCollectionSummary:
    targets: int = 0
    completed: int = 0
    skipped: int = 0
    failed: int = 0
    results: int = 0
    participants: int = 0
    contracts: int = 0


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _search_name(value: str) -> str:
    cleaned = re.sub(r"\(\s*주\s*\)|주식회사|㈜", "", value or "", flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip() or (value or "").strip()


def _company_match_name(value: str) -> str:
    compact = normalized_name(value)
    compact = compact.replace("주식회사", "")
    return compact.removeprefix("주").removesuffix("주")


class ProcurementTrackedSupplierService:
    """Collect configured suppliers' IT award and bid-participation histories."""

    def __init__(self, *, progress: ProgressCallback | None = None) -> None:
        self.progress = progress or (lambda _message: None)
        self.transform = ProcurementTransformService(progress=self.progress)

    @staticmethod
    def ensure_storage() -> None:
        ProcurementTransformService.ensure_storage()

    @staticmethod
    def configured_targets() -> list[TrackedSupplierTarget]:
        names = [
            value.strip()
            for value in settings.procurement_tracked_supplier_names.split(",")
            if value.strip()
        ]
        our_business_no = digits_only(settings.procurement_our_company_bizno)
        targets: list[TrackedSupplierTarget] = []
        seen: set[str] = set()
        for index, name in enumerate(names):
            business_no = our_business_no if index == 0 and our_business_no else ""
            identity = supplier_identity(business_no, name)
            if not identity or identity["supplier_key"] in seen:
                continue
            seen.add(identity["supplier_key"])
            targets.append(
                TrackedSupplierTarget(
                    tracked_key=stable_key("tracked-supplier", business_no or normalized_name(name)),
                    supplier_key=identity["supplier_key"],
                    business_no=business_no,
                    name=name,
                    normalized_name=identity["normalized_name"],
                    search_name=_search_name(name),
                    is_our_company=bool(business_no and business_no == our_business_no),
                )
            )
        return targets

    def seed_configured_targets(self) -> list[TrackedSupplierTarget]:
        self.ensure_storage()
        targets = self.configured_targets()
        if not targets:
            raise ValueError("PROCUREMENT_TRACKED_SUPPLIER_NAMES가 설정되지 않았습니다.")
        if not digits_only(settings.procurement_our_company_bizno):
            raise ValueError("PROCUREMENT_OUR_COMPANY_BIZNO가 설정되지 않았습니다.")
        with engine.begin() as connection:
            for target in targets:
                connection.execute(
                    text(
                        """
                        INSERT INTO procurement_graph.suppliers(
                            supplier_key, business_no, name, normalized_name
                        ) VALUES (
                            :supplier_key, NULLIF(:business_no,''), :name, :normalized_name
                        )
                        ON CONFLICT(supplier_key) DO UPDATE SET
                            business_no=COALESCE(NULLIF(EXCLUDED.business_no,''), suppliers.business_no),
                            name=COALESCE(NULLIF(EXCLUDED.name,''), suppliers.name),
                            normalized_name=COALESCE(NULLIF(EXCLUDED.normalized_name,''), suppliers.normalized_name),
                            updated_at=NOW()
                        """
                    ),
                    target.__dict__,
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO procurement_graph.tracked_suppliers(
                            tracked_key, supplier_key, business_no, name,
                            normalized_name, is_our_company, enabled
                        ) VALUES (
                            :tracked_key, :supplier_key, NULLIF(:business_no,''), :name,
                            :normalized_name, :is_our_company, TRUE
                        )
                        ON CONFLICT(tracked_key) DO UPDATE SET
                            supplier_key=EXCLUDED.supplier_key,
                            business_no=COALESCE(NULLIF(EXCLUDED.business_no,''), tracked_suppliers.business_no),
                            name=EXCLUDED.name,
                            normalized_name=EXCLUDED.normalized_name,
                            is_our_company=EXCLUDED.is_our_company,
                            enabled=TRUE,
                            updated_at=NOW()
                        """
                    ),
                    target.__dict__,
                )
        self.progress(f"추적 업체 설정 확인: {len(targets)}개")
        return targets

    def collect(
        self,
        *,
        start_date: date,
        end_date: date,
        business_types: list[str],
        force: bool = False,
    ) -> TrackedSupplierCollectionSummary:
        if start_date > end_date:
            raise ValueError("수집 시작일이 종료일보다 늦습니다.")
        targets = self.seed_configured_targets()
        summary = TrackedSupplierCollectionSummary(targets=len(targets))
        for target in targets:
            job_key = stable_key(
                "tracked-history",
                target.tracked_key,
                start_date.isoformat(),
                end_date.isoformat(),
                *sorted(business_types),
            )
            if not force and self._completed(job_key):
                summary.skipped += 1
                self.progress(f"건너뜀: {target.name} (이미 완료)")
                continue
            self._start_job(job_key, target, start_date, end_date, business_types)
            try:
                result_count, participant_count, contract_count = self._collect_target(
                    target,
                    start_date=start_date,
                    end_date=end_date,
                    business_types=business_types,
                )
                self._complete_job(
                    job_key,
                    target.tracked_key,
                    result_count,
                    participant_count,
                    contract_count,
                )
                summary.completed += 1
                summary.results += result_count
                summary.participants += participant_count
                summary.contracts += contract_count
                self.progress(
                    f"완료: {target.name} · IT 수주/투찰 {result_count}건 · "
                    f"계약 {contract_count}건 · 참여행 {participant_count}건"
                )
            except Exception as exc:
                self._fail_job(job_key, exc)
                summary.failed += 1
                self.progress(f"실패: {target.name} · {type(exc).__name__}: {exc}")
        return summary

    def _collect_target(
        self,
        target: TrackedSupplierTarget,
        *,
        start_date: date,
        end_date: date,
        business_types: list[str],
    ) -> tuple[int, int, int]:
        response = search_bid_results(
            # The dedicated company_name search is winner-only. The legacy
            # keyword path additionally checks opening-detail participants,
            # which is required to persist this supplier's unsuccessful bids.
            keyword=target.search_name,
            start_date=start_date,
            end_date=end_date,
            business_types=business_types,
            page_no=1,
            num_of_rows=10000,
        )
        errors = response.get("errors") or []
        if errors:
            raise RuntimeError("; ".join(str(value) for value in errors))
        stored_results = 0
        stored_participants = 0
        stored_contracts = 0
        seen_bids: set[str] = set()
        with ProcurementApiClient() as api_client:
            for result in response.get("items") or []:
                raw = dict(result.get("raw") or {})
                title = str(result.get("notice_name") or "").strip()
                raw.setdefault("bidNtceNm", title)
                raw.setdefault("bidNtceNo", result.get("bid_notice_no") or "")
                raw.setdefault("bidNtceOrd", result.get("bid_notice_ord") or "000")
                raw.setdefault("dminsttNm", result.get("demand_org_name") or "")
                raw.setdefault("ntceInsttNm", result.get("notice_org_name") or "")
                raw.setdefault("bidNtceDt", result.get("open_date") or result.get("award_date") or "")
                raw.setdefault("sucsfbidEntrpsNm", result.get("winner_name") or "")
                raw.setdefault("bizrno", result.get("winner_business_no") or "")
                raw.setdefault("sucsfbidAmt", result.get("award_amount") or "")
                raw.setdefault("sucsfbidRate", result.get("award_rate") or "")
                business_type = str(result.get("business_type") or "용역")
                search_text = build_search_text((title, business_type, raw))
                technologies = detect_technologies(title, search_text)
                classification = classify_it_text(search_text, technologies, raw_item=raw)
                if not classification.is_it:
                    continue
                identity = bid_identity(raw, business_type)
                if identity["bid_key"] in seen_bids:
                    continue
                seen_bids.add(identity["bid_key"])
                with engine.begin() as connection:
                    self.transform._normalize_successful_bid(connection, business_type, raw)
                stored_contracts += self._collect_contracts_for_bid(
                    api_client,
                    bid_notice_no=identity["bid_notice_no"],
                    bid_notice_ord=identity["bid_notice_ord"],
                    business_type=business_type,
                )
                details = get_bid_opening_details(
                    bid_notice_no=identity["bid_notice_no"],
                    bid_notice_ord=identity["bid_notice_ord"],
                    business_type=business_type,
                    winner_name=str(result.get("winner_name") or ""),
                )
                participant_items = [
                    self._participant_to_raw(item) for item in (details.get("participants") or [])
                ]
                if participant_items:
                    with engine.begin() as connection:
                        ProcurementEnrichmentService._normalize_participants(
                            connection, identity["bid_key"], participant_items
                        )
                    self._bind_target_supplier(target, participant_items)
                else:
                    self._bind_target_supplier(
                        target,
                        [
                            {
                                "prcbdrNm": result.get("winner_name") or "",
                                "prcbdrBizno": result.get("winner_business_no") or "",
                            }
                        ],
                    )
                stored_results += 1
                stored_participants += len(participant_items)
        return stored_results, stored_participants, stored_contracts

    def _collect_contracts_for_bid(
        self,
        api_client: ProcurementApiClient,
        *,
        bid_notice_no: str,
        bid_notice_ord: str,
        business_type: str,
    ) -> int:
        if not bid_notice_no:
            return 0
        operation_suffix = {
            "물품": "ThngPPSSrch",
            "공사": "CnstwkPPSSrch",
            "서비스": "ServcPPSSrch",
            "용역": "ServcPPSSrch",
            "일반용역": "ServcPPSSrch",
            "기술용역": "ServcPPSSrch",
        }.get(business_type)
        if not operation_suffix:
            return 0
        operation_name = f"getCntrctInfoList{operation_suffix}"
        endpoint = f"{CONTRACT_API_BASE_URL.rstrip('/')}/{operation_name}"
        params = {
            "inqryDiv": "3",
            "bidNtceNo": bid_notice_no,
            "bidNtceOrd": bid_notice_ord or "000",
        }
        page = api_client.fetch_endpoint_page(
            endpoint_url=endpoint,
            api_name="contract",
            operation_name=operation_name,
            params=params,
        )
        payloads = [page.payload]
        for page_no in range(2, page.total_pages + 1):
            payloads.append(
                api_client.fetch_endpoint_page(
                    endpoint_url=endpoint,
                    api_name="contract",
                    operation_name=operation_name,
                    params={**params, "pageNo": page_no},
                ).payload
            )
        contract_items: list[dict[str, Any]] = []
        for payload in payloads:
            items = ((payload.get("response") or {}).get("body") or {}).get("items") or []
            if isinstance(items, dict):
                items = items.get("item") or []
            if isinstance(items, dict):
                items = [items]
            contract_items.extend(item for item in items if isinstance(item, dict))
        if not contract_items:
            return 0
        normalized_type = "용역" if operation_suffix == "ServcPPSSrch" else business_type
        with engine.begin() as connection:
            for item in contract_items:
                self.transform._normalize_contract(
                    connection,
                    normalized_type,
                    operation_name,
                    item,
                )
        return len(contract_items)

    @staticmethod
    def _participant_to_raw(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "prcbdrNm": item.get("company_name") or "",
            "prcbdrBizno": item.get("business_no") or "",
            "prcbdrCeoNm": item.get("ceo_name") or "",
            "bidprcAmt": item.get("bid_amount") or "",
            "bidprcrt": item.get("bid_rate") or "",
            "opengRank": item.get("rank") or item.get("bid_rank") or "",
            "rmrk": item.get("result_status") or item.get("remark") or "",
            "bidprcDt": item.get("bid_datetime") or "",
            "bidClsfcNo": item.get("bid_clsfc_no") or "0",
            "rbidNo": item.get("rebid_no") or "000",
        }

    @staticmethod
    def _bind_target_supplier(
        target: TrackedSupplierTarget,
        participant_items: list[dict[str, Any]],
    ) -> None:
        target_business_no = digits_only(target.business_no)
        target_name = _company_match_name(target.name)
        for item in participant_items:
            business_no = digits_only(item.get("prcbdrBizno"))
            name = str(item.get("prcbdrNm") or "").strip()
            if not (
                target_business_no
                and business_no
                and target_business_no == business_no
            ) and _company_match_name(name) != target_name:
                continue
            identity = supplier_identity(business_no, name)
            if not identity:
                return
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE procurement_graph.tracked_suppliers
                        SET supplier_key=:supplier_key,
                            business_no=COALESCE(NULLIF(:business_no,''), business_no),
                            normalized_name=:normalized_name,
                            updated_at=NOW()
                        WHERE tracked_key=:tracked_key
                        """
                    ),
                    {"tracked_key": target.tracked_key, **identity},
                )
            return

    @staticmethod
    def _completed(job_key: str) -> bool:
        with engine.connect() as connection:
            return bool(
                connection.execute(
                    text(
                        "SELECT status='completed' FROM procurement_graph.tracked_supplier_collection_jobs WHERE job_key=:job_key"
                    ),
                    {"job_key": job_key},
                ).scalar()
            )

    @staticmethod
    def _start_job(
        job_key: str,
        target: TrackedSupplierTarget,
        start_date: date,
        end_date: date,
        business_types: list[str],
    ) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO procurement_graph.tracked_supplier_collection_jobs(
                        job_key, tracked_key, start_date, end_date, business_types,
                        status, attempt_count, started_at
                    ) VALUES (
                        :job_key, :tracked_key, :start_date, :end_date,
                        CAST(:business_types AS JSONB), 'running', 1, NOW()
                    )
                    ON CONFLICT(job_key) DO UPDATE SET
                        status='running', attempt_count=tracked_supplier_collection_jobs.attempt_count + 1,
                        last_error=NULL, started_at=NOW(), completed_at=NULL, updated_at=NOW()
                    """
                ),
                {
                    "job_key": job_key,
                    "tracked_key": target.tracked_key,
                    "start_date": start_date,
                    "end_date": end_date,
                    "business_types": _json(business_types),
                },
            )

    @staticmethod
    def _complete_job(
        job_key: str,
        tracked_key: str,
        results: int,
        participants: int,
        contracts: int,
    ) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.tracked_supplier_collection_jobs
                    SET status='completed', result_count=:results,
                        participant_count=:participants, contract_count=:contracts,
                        completed_at=NOW(), updated_at=NOW()
                    WHERE job_key=:job_key
                    """
                ),
                {
                    "job_key": job_key,
                    "results": results,
                    "participants": participants,
                    "contracts": contracts,
                },
            )
            connection.execute(
                text(
                    "UPDATE procurement_graph.tracked_suppliers SET last_collected_at=NOW(), updated_at=NOW() WHERE tracked_key=:tracked_key"
                ),
                {"tracked_key": tracked_key},
            )

    @staticmethod
    def _fail_job(job_key: str, exc: Exception) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.tracked_supplier_collection_jobs
                    SET status='failed', last_error=:last_error,
                        completed_at=NOW(), updated_at=NOW()
                    WHERE job_key=:job_key
                    """
                ),
                {"job_key": job_key, "last_error": f"{type(exc).__name__}: {exc}"[:4000]},
            )
