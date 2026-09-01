from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import json
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.database import engine
from app.services.procurement_normalization import (
    agency_identity,
    bid_identity,
    build_search_text,
    category_values,
    decimal_value,
    detect_technologies,
    extract_response_items,
    first_text,
    int_value,
    parse_api_date,
    parse_api_datetime,
    parse_bid_notice_numbers,
    parse_bracket_records,
    parse_opening_company,
    stable_key,
    supplier_identity,
    text_value,
)
from app.services.procurement_it_classification import classify_it_text


ProgressCallback = Callable[[str], None]
PROJECT_ROOT = Path(__file__).resolve().parents[3]
MIGRATION_PATHS = (
    PROJECT_ROOT / "database" / "migrations" / "005_procurement_graph_normalized.sql",
    PROJECT_ROOT / "database" / "migrations" / "006_procurement_it_classification.sql",
    PROJECT_ROOT / "database" / "migrations" / "008_procurement_tracked_suppliers.sql",
)


@dataclass
class NormalizationSummary:
    raw_pages: int = 0
    raw_items: int = 0
    api_items: dict[str, int] = field(default_factory=dict)

    def add(self, api_name: str, item_count: int) -> None:
        self.raw_pages += 1
        self.raw_items += item_count
        self.api_items[api_name] = self.api_items.get(api_name, 0) + item_count


@dataclass
class CollectionValidation:
    total_jobs: int = 0
    completed_jobs: int = 0
    incomplete_jobs: int = 0
    raw_pages: int = 0
    raw_items: int = 0
    month_count: int = 0


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


class ProcurementTransformService:
    def __init__(self, *, progress: ProgressCallback | None = None, batch_size: int = 100) -> None:
        self.progress = progress or (lambda _message: None)
        self.batch_size = max(1, batch_size)

    @staticmethod
    def ensure_storage() -> None:
        with engine.begin() as connection:
            for migration_path in MIGRATION_PATHS:
                migration = migration_path.read_text(encoding="utf-8")
                statements = [statement.strip() for statement in migration.split(";") if statement.strip()]
                for statement in statements:
                    connection.execute(text(statement))

    def normalize(
        self,
        *,
        start_month: date | None = None,
        end_month: date | None = None,
    ) -> NormalizationSummary:
        self.ensure_storage()
        run_id = self._start_run(start_month, end_month)
        summary = NormalizationSummary()
        last_id = 0
        try:
            while True:
                rows = self._read_raw_page_batch(last_id, start_month, end_month)
                if not rows:
                    break
                with engine.begin() as connection:
                    for row in rows:
                        payload = row["response_body"]
                        items = extract_response_items(payload)
                        for item in items:
                            self._normalize_item(
                                connection,
                                api_name=row["api_name"],
                                operation_name=row["operation_name"],
                                business_type=row["business_type"],
                                item=item,
                            )
                        summary.add(row["api_name"], len(items))
                        last_id = int(row["raw_page_id"])
                self.progress(
                    f"정규화 진행: 원본 {summary.raw_pages}페이지, "
                    f"항목 {summary.raw_items}건"
                )
            self._finish_run(run_id, summary)
            return summary
        except Exception as exc:
            self._fail_run(run_id, exc)
            raise

    @staticmethod
    def validate_collection(
        *,
        start_month: date | None = None,
        end_month: date | None = None,
    ) -> CollectionValidation:
        filters = ["1=1"]
        params: dict[str, Any] = {}
        if start_month:
            filters.append("j.period_start >= :start_month")
            params["start_month"] = start_month
        if end_month:
            filters.append("j.period_start <= :end_month")
            params["end_month"] = end_month
        query = text(
            f"""
            SELECT COUNT(*) AS total_jobs,
                   COUNT(*) FILTER (WHERE j.status = 'completed') AS completed_jobs,
                   COUNT(*) FILTER (WHERE j.status <> 'completed') AS incomplete_jobs,
                   COUNT(r.id) AS raw_pages,
                   COALESCE(SUM(r.item_count), 0) AS raw_items,
                   COUNT(DISTINCT j.period_start) AS month_count
            FROM procurement_graph.collection_jobs j
            LEFT JOIN procurement_graph.api_raw_pages r ON r.collection_job_id = j.id
            WHERE {' AND '.join(filters)}
            """
        )
        with engine.connect() as connection:
            row = connection.execute(query, params).mappings().one()
        return CollectionValidation(**{key: int(value or 0) for key, value in row.items()})

    @staticmethod
    def _start_run(start_month: date | None, end_month: date | None) -> int:
        with engine.begin() as connection:
            return int(
                connection.execute(
                    text(
                        """
                        INSERT INTO procurement_graph.normalization_runs(start_month, end_month)
                        VALUES (:start_month, :end_month)
                        RETURNING id
                        """
                    ),
                    {"start_month": start_month, "end_month": end_month},
                ).scalar_one()
            )

    @staticmethod
    def _finish_run(run_id: int, summary: NormalizationSummary) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.normalization_runs
                    SET status='completed', completed_at=NOW(),
                        raw_page_count=:raw_pages,
                        normalized_item_count=:raw_items
                    WHERE id=:run_id
                    """
                ),
                {"run_id": run_id, "raw_pages": summary.raw_pages, "raw_items": summary.raw_items},
            )

    @staticmethod
    def _fail_run(run_id: int, exc: Exception) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    """
                    UPDATE procurement_graph.normalization_runs
                    SET status='failed', completed_at=NOW(), last_error=:last_error
                    WHERE id=:run_id
                    """
                ),
                {"run_id": run_id, "last_error": f"{type(exc).__name__}: {exc}"[:4000]},
            )

    def _read_raw_page_batch(
        self,
        last_id: int,
        start_month: date | None,
        end_month: date | None,
    ) -> list[dict[str, Any]]:
        filters = ["r.id > :last_id", "j.status = 'completed'"]
        params: dict[str, Any] = {"last_id": last_id, "limit": self.batch_size}
        if start_month:
            filters.append("j.period_start >= :start_month")
            params["start_month"] = start_month
        if end_month:
            filters.append("j.period_start <= :end_month")
            params["end_month"] = end_month
        query = text(
            f"""
            SELECT r.id AS raw_page_id, j.api_name, j.operation_name,
                   j.business_type, r.response_body
            FROM procurement_graph.api_raw_pages r
            JOIN procurement_graph.collection_jobs j ON j.id = r.collection_job_id
            WHERE {' AND '.join(filters)}
            ORDER BY r.id
            LIMIT :limit
            """
        )
        with engine.connect() as connection:
            return [dict(row) for row in connection.execute(query, params).mappings().all()]

    def _normalize_item(
        self,
        connection: Connection,
        *,
        api_name: str,
        operation_name: str,
        business_type: str,
        item: dict[str, Any],
    ) -> None:
        if api_name == "bid_notice":
            self._normalize_bid_notice(connection, business_type, item)
        elif api_name == "contract":
            self._normalize_contract(connection, business_type, operation_name, item)
        elif api_name == "successful_bid":
            self._normalize_successful_bid(connection, business_type, item)
        elif api_name == "opening_result":
            self._normalize_opening_result(connection, business_type, item)
        elif api_name == "order_plan":
            self._normalize_order_plan(connection, business_type, item)
        elif api_name == "prespec":
            self._normalize_prespec(connection, business_type, operation_name, item)

    @staticmethod
    def _upsert_agency(connection: Connection, agency: dict[str, str] | None, role: str) -> str | None:
        if not agency:
            return None
        connection.execute(
            text(
                """
                INSERT INTO procurement_graph.agencies(
                    agency_key, agency_code, name, normalized_name, source_roles
                ) VALUES (
                    :agency_key, NULLIF(:agency_code,''), :name, :normalized_name,
                    CAST(:source_roles AS JSONB)
                )
                ON CONFLICT (agency_key) DO UPDATE SET
                    agency_code=COALESCE(NULLIF(EXCLUDED.agency_code,''), agencies.agency_code),
                    name=CASE WHEN EXCLUDED.name <> '' THEN EXCLUDED.name ELSE agencies.name END,
                    normalized_name=CASE WHEN EXCLUDED.normalized_name <> ''
                        THEN EXCLUDED.normalized_name ELSE agencies.normalized_name END,
                    source_roles=CASE
                        WHEN agencies.source_roles @> EXCLUDED.source_roles THEN agencies.source_roles
                        ELSE agencies.source_roles || EXCLUDED.source_roles
                    END,
                    updated_at=NOW()
                """
            ),
            {**agency, "source_roles": _json([role])},
        )
        return agency["agency_key"]

    @staticmethod
    def _upsert_supplier(connection: Connection, supplier: dict[str, str] | None) -> str | None:
        if not supplier:
            return None
        connection.execute(
            text(
                """
                INSERT INTO procurement_graph.suppliers(
                    supplier_key, business_no, name, normalized_name, ceo_name
                ) VALUES (
                    :supplier_key, NULLIF(:business_no,''), :name, :normalized_name,
                    NULLIF(:ceo_name,'')
                )
                ON CONFLICT (supplier_key) DO UPDATE SET
                    business_no=COALESCE(NULLIF(EXCLUDED.business_no,''), suppliers.business_no),
                    name=CASE WHEN EXCLUDED.name <> '' THEN EXCLUDED.name ELSE suppliers.name END,
                    normalized_name=CASE WHEN EXCLUDED.normalized_name <> ''
                        THEN EXCLUDED.normalized_name ELSE suppliers.normalized_name END,
                    ceo_name=COALESCE(NULLIF(EXCLUDED.ceo_name,''), suppliers.ceo_name),
                    updated_at=NOW()
                """
            ),
            supplier,
        )
        return supplier["supplier_key"]

    def _upsert_bid_notice(
        self,
        connection: Connection,
        business_type: str,
        item: dict[str, Any],
        *,
        prefer_raw: bool,
    ) -> dict[str, str]:
        identity = bid_identity(item, business_type)
        notice_agency = agency_identity(
            first_text(item, "ntceInsttCd", "orderInsttCd"),
            first_text(item, "ntceInsttNm", "orderInsttNm"),
        )
        demand_agency = agency_identity(
            first_text(item, "dminsttCd", "rlDminsttCd"),
            first_text(item, "dminsttNm", "rlDminsttNm"),
        )
        notice_agency_key = self._upsert_agency(connection, notice_agency, "notice")
        demand_agency_key = self._upsert_agency(connection, demand_agency, "demand")
        title = first_text(item, "bidNtceNm", "bidNm", "bizNm")
        category_code, category_name = category_values(item, business_type)
        technologies = detect_technologies(
            title,
            category_name,
            item.get("ntceSpecCn"),
            item.get("bidNtceDtlCn"),
            item.get("prdctClsfcNoNm"),
        )
        search_text = build_search_text(
            (
                title,
                business_type,
                notice_agency["name"] if notice_agency else "",
                demand_agency["name"] if demand_agency else "",
                category_name,
                item.get("ntceSpecCn"),
                item.get("bidNtceDtlCn"),
            )
        )
        it = classify_it_text(
            search_text, technologies, raw_item=item,
            product_codes=[category_code], product_names=[category_name],
        )
        params = {
            **identity,
            "business_type": business_type,
            "title": title,
            "notice_date": parse_api_datetime(
                first_text(item, "bidNtceDt", "ntceDt", *(('rgstDt',) if prefer_raw else ()))
            ),
            "close_date": parse_api_datetime(first_text(item, "bidClseDt", "opninRgstClseDt")),
            "notice_agency_key": notice_agency_key,
            "demand_agency_key": demand_agency_key,
            "category_code": category_code,
            "category_name": category_name,
            "budget_amount": decimal_value(first_text(item, "asignBdgtAmt", "bdgtAmt")),
            "estimated_price": decimal_value(first_text(item, "presmptPrce", "bssamt")),
            "search_text": search_text,
            "technologies": _json(technologies),
            "is_it": it.is_it,
            "it_category": it.it_category,
            "it_categories": _json(it.it_categories),
            "classification_basis": _json(it.classification_basis),
            "it_classification_version": it.version,
            "detail_url": first_text(item, "bidNtceDtlUrl", "bidNtceUrl"),
            "raw_item": _json(item),
            "prefer_raw": prefer_raw,
        }
        connection.execute(
            text(
                """
                INSERT INTO procurement_graph.bid_notices(
                    bid_key, bid_notice_no, bid_notice_ord, business_type, title,
                    notice_date, close_date, notice_agency_key, demand_agency_key,
                    category_code, category_name, budget_amount, estimated_price,
                    search_text, technologies, is_it, it_category, it_categories,
                    classification_basis, it_classification_version, detail_url, raw_item
                ) VALUES (
                    :bid_key, :bid_notice_no, :bid_notice_ord, :business_type, NULLIF(:title,''),
                    :notice_date, :close_date, :notice_agency_key, :demand_agency_key,
                    NULLIF(:category_code,''), NULLIF(:category_name,''), :budget_amount,
                    :estimated_price, :search_text, CAST(:technologies AS JSONB), :is_it,
                    NULLIF(:it_category,''), CAST(:it_categories AS JSONB),
                    CAST(:classification_basis AS JSONB), :it_classification_version,
                    NULLIF(:detail_url,''), CAST(:raw_item AS JSONB)
                )
                ON CONFLICT (bid_key) DO UPDATE SET
                    business_type=EXCLUDED.business_type,
                    title=COALESCE(NULLIF(EXCLUDED.title,''), bid_notices.title),
                    notice_date=COALESCE(EXCLUDED.notice_date, bid_notices.notice_date),
                    close_date=COALESCE(EXCLUDED.close_date, bid_notices.close_date),
                    notice_agency_key=COALESCE(EXCLUDED.notice_agency_key, bid_notices.notice_agency_key),
                    demand_agency_key=COALESCE(EXCLUDED.demand_agency_key, bid_notices.demand_agency_key),
                    category_code=COALESCE(NULLIF(EXCLUDED.category_code,''), bid_notices.category_code),
                    category_name=COALESCE(NULLIF(EXCLUDED.category_name,''), bid_notices.category_name),
                    budget_amount=COALESCE(EXCLUDED.budget_amount, bid_notices.budget_amount),
                    estimated_price=COALESCE(EXCLUDED.estimated_price, bid_notices.estimated_price),
                    search_text=CASE WHEN length(EXCLUDED.search_text) > length(bid_notices.search_text)
                        THEN EXCLUDED.search_text ELSE bid_notices.search_text END,
                    technologies=CASE WHEN jsonb_array_length(EXCLUDED.technologies) > 0
                        THEN EXCLUDED.technologies ELSE bid_notices.technologies END,
                    is_it=EXCLUDED.is_it,
                    it_category=EXCLUDED.it_category,
                    it_categories=EXCLUDED.it_categories,
                    classification_basis=EXCLUDED.classification_basis,
                    it_classification_version=EXCLUDED.it_classification_version,
                    detail_url=COALESCE(NULLIF(EXCLUDED.detail_url,''), bid_notices.detail_url),
                    raw_item=CASE WHEN :prefer_raw
                        THEN EXCLUDED.raw_item ELSE bid_notices.raw_item END,
                    updated_at=NOW()
                """
            ),
            params,
        )
        return identity

    def _normalize_bid_notice(self, connection: Connection, business_type: str, item: dict[str, Any]) -> None:
        self._upsert_bid_notice(connection, business_type, item, prefer_raw=True)

    def _normalize_contract(
        self,
        connection: Connection,
        business_type: str,
        operation_name: str,
        item: dict[str, Any],
    ) -> None:
        unified_no = first_text(item, "untyCntrctNo")
        decision_no = first_text(item, "dcsnCntrctNo", "cntrctRefNo")
        title = first_text(item, "cntrctNm", "cnstwkNm", "servcNm")
        contract_key = unified_no or decision_no or stable_key(
            "contract",
            business_type,
            title,
            first_text(item, "cntrctCnclsDate", "cntrctDate"),
            first_text(item, "cntrctInsttCd", "cntrctInsttNm"),
        )
        contract_agency = agency_identity(item.get("cntrctInsttCd"), item.get("cntrctInsttNm"))
        contract_agency_key = self._upsert_agency(connection, contract_agency, "contract")
        category_code, category_name = category_values(item, business_type)
        technologies = detect_technologies(title, category_name, item.get("pubPrcrmntLrgclsfcNm"))
        search_text = build_search_text(
            (
                title,
                business_type,
                contract_agency["name"] if contract_agency else "",
                category_name,
                item.get("baseDtls"),
            )
        )
        it = classify_it_text(
            search_text, technologies, raw_item=item,
            product_codes=[category_code], product_names=[category_name],
        )
        connection.execute(
            text(
                """
                INSERT INTO procurement_graph.contracts(
                    contract_key, unified_contract_no, decision_contract_no,
                    bid_notice_no, business_type, title, contract_date, amount,
                    total_amount, contract_agency_key, category_code, category_name,
                    contract_method, search_text, technologies, is_it, it_category,
                    it_categories, classification_basis, it_classification_version, detail_url,
                    source_operations, raw_item
                ) VALUES (
                    :contract_key, NULLIF(:unified_no,''), NULLIF(:decision_no,''),
                    NULLIF(:bid_notice_no,''), :business_type, NULLIF(:title,''),
                    :contract_date, :amount, :total_amount, :contract_agency_key,
                    NULLIF(:category_code,''), NULLIF(:category_name,''),
                    NULLIF(:contract_method,''), :search_text, CAST(:technologies AS JSONB),
                    :is_it, NULLIF(:it_category,''), CAST(:it_categories AS JSONB),
                    CAST(:classification_basis AS JSONB), :it_classification_version,
                    NULLIF(:detail_url,''), CAST(:source_operations AS JSONB),
                    CAST(:raw_item AS JSONB)
                )
                ON CONFLICT (contract_key) DO UPDATE SET
                    unified_contract_no=COALESCE(NULLIF(EXCLUDED.unified_contract_no,''), contracts.unified_contract_no),
                    decision_contract_no=COALESCE(NULLIF(EXCLUDED.decision_contract_no,''), contracts.decision_contract_no),
                    bid_notice_no=COALESCE(NULLIF(EXCLUDED.bid_notice_no,''), contracts.bid_notice_no),
                    title=COALESCE(NULLIF(EXCLUDED.title,''), contracts.title),
                    contract_date=COALESCE(EXCLUDED.contract_date, contracts.contract_date),
                    amount=COALESCE(EXCLUDED.amount, contracts.amount),
                    total_amount=COALESCE(EXCLUDED.total_amount, contracts.total_amount),
                    contract_agency_key=COALESCE(EXCLUDED.contract_agency_key, contracts.contract_agency_key),
                    category_code=COALESCE(NULLIF(EXCLUDED.category_code,''), contracts.category_code),
                    category_name=COALESCE(NULLIF(EXCLUDED.category_name,''), contracts.category_name),
                    contract_method=COALESCE(NULLIF(EXCLUDED.contract_method,''), contracts.contract_method),
                    search_text=CASE WHEN length(EXCLUDED.search_text) > length(contracts.search_text)
                        THEN EXCLUDED.search_text ELSE contracts.search_text END,
                    technologies=CASE WHEN jsonb_array_length(EXCLUDED.technologies) > 0
                        THEN EXCLUDED.technologies ELSE contracts.technologies END,
                    is_it=EXCLUDED.is_it,
                    it_category=EXCLUDED.it_category,
                    it_categories=EXCLUDED.it_categories,
                    classification_basis=EXCLUDED.classification_basis,
                    it_classification_version=EXCLUDED.it_classification_version,
                    detail_url=COALESCE(NULLIF(EXCLUDED.detail_url,''), contracts.detail_url),
                    source_operations=CASE
                        WHEN contracts.source_operations @> EXCLUDED.source_operations
                        THEN contracts.source_operations
                        ELSE contracts.source_operations || EXCLUDED.source_operations
                    END,
                    raw_item=EXCLUDED.raw_item,
                    updated_at=NOW()
                """
            ),
            {
                "contract_key": contract_key,
                "unified_no": unified_no,
                "decision_no": decision_no,
                "bid_notice_no": first_text(item, "ntceNo", "bidNtceNo"),
                "business_type": business_type,
                "title": title,
                "contract_date": parse_api_date(first_text(item, "cntrctCnclsDate", "cntrctDate")),
                "amount": decimal_value(first_text(item, "thtmCntrctAmt", "cntrctAmt")),
                "total_amount": decimal_value(item.get("totCntrctAmt")),
                "contract_agency_key": contract_agency_key,
                "category_code": category_code,
                "category_name": category_name,
                "contract_method": first_text(item, "cntrctCnclsMthdNm", "cntrctMthdNm"),
                "search_text": search_text,
                "technologies": _json(technologies),
                "is_it": it.is_it,
                "it_category": it.it_category,
                "it_categories": _json(it.it_categories),
                "classification_basis": _json(it.classification_basis),
                "it_classification_version": it.version,
                "detail_url": first_text(item, "cntrctDtlInfoUrl", "cntrctInfoUrl"),
                "source_operations": _json([operation_name]),
                "raw_item": _json(item),
            },
        )

        for demand in parse_bracket_records(item.get("dminsttList")):
            demand += [""] * (7 - len(demand))
            agency = agency_identity(demand[1], demand[2])
            agency_key = self._upsert_agency(connection, agency, "contract_demand")
            if agency_key:
                connection.execute(
                    text(
                        """
                        INSERT INTO procurement_graph.contract_demands(contract_key, agency_key)
                        VALUES (:contract_key, :agency_key)
                        ON CONFLICT (contract_key, agency_key) DO NOTHING
                        """
                    ),
                    {"contract_key": contract_key, "agency_key": agency_key},
                )

        for corporation in parse_bracket_records(item.get("corpList")):
            corporation += [""] * (10 - len(corporation))
            supplier = supplier_identity(corporation[9], corporation[3], corporation[4])
            supplier_key = self._upsert_supplier(connection, supplier)
            if not supplier_key:
                continue
            connection.execute(
                text(
                    """
                    INSERT INTO procurement_graph.contract_suppliers(
                        contract_key, supplier_key, supplier_role, joint_method,
                        share_rate, raw_item
                    ) VALUES (
                        :contract_key, :supplier_key, NULLIF(:supplier_role,''),
                        NULLIF(:joint_method,''), :share_rate, CAST(:raw_item AS JSONB)
                    )
                    ON CONFLICT (contract_key, supplier_key) DO UPDATE SET
                        supplier_role=COALESCE(NULLIF(EXCLUDED.supplier_role,''), contract_suppliers.supplier_role),
                        joint_method=COALESCE(NULLIF(EXCLUDED.joint_method,''), contract_suppliers.joint_method),
                        share_rate=COALESCE(EXCLUDED.share_rate, contract_suppliers.share_rate),
                        raw_item=EXCLUDED.raw_item
                    """
                ),
                {
                    "contract_key": contract_key,
                    "supplier_key": supplier_key,
                    "supplier_role": corporation[1],
                    "joint_method": corporation[2],
                    "share_rate": decimal_value(corporation[6]),
                    "raw_item": _json({"fields": corporation}),
                },
            )

    def _normalize_successful_bid(self, connection: Connection, business_type: str, item: dict[str, Any]) -> None:
        identity = self._upsert_bid_notice(connection, business_type, item, prefer_raw=False)
        supplier = supplier_identity(
            first_text(item, "bidwinnrBizno", "bizrno", "bsnmRegistNo", "entrpsBizrno"),
            first_text(item, "bidwinnrNm", "sucsfbidEntrpsNm", "fnlSucsfEntrpsNm"),
            first_text(item, "bidwinnrCeoNm", "rprsntvNm", "ceoNm"),
        )
        supplier_key = self._upsert_supplier(connection, supplier)
        if supplier_key:
            self._upsert_participation(
                connection,
                identity["bid_key"],
                supplier_key,
                source_kind="successful_bid",
                role="winner",
                bid_amount=decimal_value(first_text(item, "sucsfbidAmt", "fnlSucsfAmt")),
                bid_rate=decimal_value(first_text(item, "sucsfbidRate", "fnlSucsfRate")),
                result_status="낙찰",
                raw_item=item,
            )

    def _normalize_opening_result(self, connection: Connection, business_type: str, item: dict[str, Any]) -> None:
        identity = self._upsert_bid_notice(connection, business_type, item, prefer_raw=False)
        company = parse_opening_company(item.get("opengCorpInfo"))
        if not company:
            return
        supplier = supplier_identity(company["business_no"], company["name"], company["ceo_name"])
        supplier_key = self._upsert_supplier(connection, supplier)
        if supplier_key:
            self._upsert_participation(
                connection,
                identity["bid_key"],
                supplier_key,
                source_kind="opening_result",
                role="opening_summary",
                bid_amount=company["bid_amount"],
                bid_rate=company["bid_rate"],
                result_status=first_text(item, "progrsDivCdNm", "opengRsltNtcCntnts"),
                raw_item=item,
            )

    @staticmethod
    def _upsert_participation(
        connection: Connection,
        bid_key: str,
        supplier_key: str,
        *,
        source_kind: str,
        role: str,
        bid_amount: Any,
        bid_rate: Any,
        result_status: str,
        raw_item: dict[str, Any],
    ) -> None:
        connection.execute(
            text(
                """
                INSERT INTO procurement_graph.bid_participations(
                    bid_key, supplier_key, source_kind, participation_role,
                    bid_amount, bid_rate, result_status, raw_item
                ) VALUES (
                    :bid_key, :supplier_key, :source_kind, :role,
                    :bid_amount, :bid_rate, NULLIF(:result_status,''), CAST(:raw_item AS JSONB)
                )
                ON CONFLICT (bid_key, supplier_key, source_kind, participation_role) DO UPDATE SET
                    bid_amount=COALESCE(EXCLUDED.bid_amount, bid_participations.bid_amount),
                    bid_rate=COALESCE(EXCLUDED.bid_rate, bid_participations.bid_rate),
                    result_status=COALESCE(NULLIF(EXCLUDED.result_status,''), bid_participations.result_status),
                    raw_item=EXCLUDED.raw_item,
                    updated_at=NOW()
                """
            ),
            {
                "bid_key": bid_key,
                "supplier_key": supplier_key,
                "source_kind": source_kind,
                "role": role,
                "bid_amount": bid_amount,
                "bid_rate": bid_rate,
                "result_status": result_status,
                "raw_item": _json(raw_item),
            },
        )

    def _normalize_order_plan(self, connection: Connection, business_type: str, item: dict[str, Any]) -> None:
        agency = agency_identity(item.get("orderInsttCd"), item.get("orderInsttNm"))
        agency_key = self._upsert_agency(connection, agency, "order_plan")
        title = first_text(item, "bizNm")
        plan_no = first_text(item, "orderPlanUntyNo")
        plan_key = plan_no or stable_key(
            "order-plan", business_type, item.get("orderYear"), item.get("orderMnth"), agency_key, title
        )
        category_code, category_name = category_values(item, business_type)
        technologies = detect_technologies(
            title,
            category_name,
            item.get("specCntnts"),
            item.get("rmrkCntnts"),
            *[item.get(f"specItemNm{index}") for index in range(1, 6)],
        )
        search_text = build_search_text(
            (
                title,
                business_type,
                agency["name"] if agency else "",
                category_name,
                item.get("specCntnts"),
                item.get("rmrkCntnts"),
            )
        )
        it = classify_it_text(
            search_text, technologies, raw_item=item,
            product_codes=[category_code], product_names=[category_name],
        )
        connection.execute(
            text(
                """
                INSERT INTO procurement_graph.order_plans(
                    order_plan_key, business_type, agency_key, title, order_year,
                    order_month, planned_amount, category_code, category_name,
                    bid_notice_numbers, search_text, technologies, is_it, it_category,
                    it_categories, classification_basis, it_classification_version, raw_item
                ) VALUES (
                    :plan_key, :business_type, :agency_key, NULLIF(:title,''),
                    :order_year, :order_month, :planned_amount, NULLIF(:category_code,''),
                    NULLIF(:category_name,''), CAST(:bid_numbers AS JSONB), :search_text,
                    CAST(:technologies AS JSONB), :is_it, NULLIF(:it_category,''),
                    CAST(:it_categories AS JSONB), CAST(:classification_basis AS JSONB),
                    :it_classification_version, CAST(:raw_item AS JSONB)
                )
                ON CONFLICT (order_plan_key) DO UPDATE SET
                    agency_key=COALESCE(EXCLUDED.agency_key, order_plans.agency_key),
                    title=COALESCE(NULLIF(EXCLUDED.title,''), order_plans.title),
                    planned_amount=COALESCE(EXCLUDED.planned_amount, order_plans.planned_amount),
                    category_code=COALESCE(NULLIF(EXCLUDED.category_code,''), order_plans.category_code),
                    category_name=COALESCE(NULLIF(EXCLUDED.category_name,''), order_plans.category_name),
                    bid_notice_numbers=EXCLUDED.bid_notice_numbers,
                    search_text=EXCLUDED.search_text,
                    technologies=EXCLUDED.technologies,
                    is_it=EXCLUDED.is_it,
                    it_category=EXCLUDED.it_category,
                    it_categories=EXCLUDED.it_categories,
                    classification_basis=EXCLUDED.classification_basis,
                    it_classification_version=EXCLUDED.it_classification_version,
                    raw_item=EXCLUDED.raw_item,
                    updated_at=NOW()
                """
            ),
            {
                "plan_key": plan_key,
                "business_type": business_type,
                "agency_key": agency_key,
                "title": title,
                "order_year": int_value(item.get("orderYear")),
                "order_month": int_value(item.get("orderMnth")),
                "planned_amount": decimal_value(first_text(item, "sumOrderAmt", "orderContrctAmt")),
                "category_code": category_code,
                "category_name": category_name,
                "bid_numbers": _json(parse_bid_notice_numbers(item.get("bidNtceNoList"))),
                "search_text": search_text,
                "technologies": _json(technologies),
                "is_it": it.is_it,
                "it_category": it.it_category,
                "it_categories": _json(it.it_categories),
                "classification_basis": _json(it.classification_basis),
                "it_classification_version": it.version,
                "raw_item": _json(item),
            },
        )

    def _normalize_prespec(
        self,
        connection: Connection,
        business_type: str,
        operation_name: str,
        item: dict[str, Any],
    ) -> None:
        order_agency = agency_identity("", item.get("orderInsttNm"))
        demand_agency = agency_identity("", item.get("rlDminsttNm"))
        order_key = self._upsert_agency(connection, order_agency, "prespec_order")
        demand_key = self._upsert_agency(connection, demand_agency, "prespec_demand")
        title = first_text(item, "prdctClsfcNoNm", "bizNm", "refNo")
        prespec_no = first_text(item, "bfSpecRgstNo", "refNo")
        prespec_key = prespec_no or stable_key(
            "prespec", business_type, title, item.get("rcptDt"), order_key, demand_key
        )
        category_code, category_name = category_values(item, business_type)
        technologies = detect_technologies(title, category_name, item.get("prdctDtlList"))
        search_text = build_search_text(
            (
                title,
                business_type,
                order_agency["name"] if order_agency else "",
                demand_agency["name"] if demand_agency else "",
                category_name,
                item.get("prdctDtlList"),
            )
        )
        it = classify_it_text(
            search_text, technologies, raw_item=item,
            product_codes=[category_code], product_names=[category_name],
        )
        connection.execute(
            text(
                """
                INSERT INTO procurement_graph.prespecs(
                    prespec_key, business_type, order_agency_key, demand_agency_key,
                    title, receipt_date, budget_amount, category_code, category_name, bid_notice_numbers,
                    search_text, technologies, is_it, it_category, it_categories,
                    classification_basis, it_classification_version, source_operations, raw_item
                ) VALUES (
                    :prespec_key, :business_type, :order_key, :demand_key,
                    NULLIF(:title,''), :receipt_date, :budget_amount,
                    NULLIF(:category_code,''), NULLIF(:category_name,''),
                    CAST(:bid_numbers AS JSONB), :search_text,
                    CAST(:technologies AS JSONB), :is_it, NULLIF(:it_category,''),
                    CAST(:it_categories AS JSONB), CAST(:classification_basis AS JSONB),
                    :it_classification_version, CAST(:source_operations AS JSONB),
                    CAST(:raw_item AS JSONB)
                )
                ON CONFLICT (prespec_key) DO UPDATE SET
                    order_agency_key=COALESCE(EXCLUDED.order_agency_key, prespecs.order_agency_key),
                    demand_agency_key=COALESCE(EXCLUDED.demand_agency_key, prespecs.demand_agency_key),
                    title=COALESCE(NULLIF(EXCLUDED.title,''), prespecs.title),
                    receipt_date=COALESCE(EXCLUDED.receipt_date, prespecs.receipt_date),
                    budget_amount=COALESCE(EXCLUDED.budget_amount, prespecs.budget_amount),
                    category_code=COALESCE(NULLIF(EXCLUDED.category_code,''), prespecs.category_code),
                    category_name=COALESCE(NULLIF(EXCLUDED.category_name,''), prespecs.category_name),
                    bid_notice_numbers=EXCLUDED.bid_notice_numbers,
                    search_text=EXCLUDED.search_text,
                    technologies=EXCLUDED.technologies,
                    is_it=EXCLUDED.is_it,
                    it_category=EXCLUDED.it_category,
                    it_categories=EXCLUDED.it_categories,
                    classification_basis=EXCLUDED.classification_basis,
                    it_classification_version=EXCLUDED.it_classification_version,
                    source_operations=CASE
                        WHEN prespecs.source_operations @> EXCLUDED.source_operations
                        THEN prespecs.source_operations
                        ELSE prespecs.source_operations || EXCLUDED.source_operations
                    END,
                    raw_item=EXCLUDED.raw_item,
                    updated_at=NOW()
                """
            ),
            {
                "prespec_key": prespec_key,
                "business_type": business_type,
                "order_key": order_key,
                "demand_key": demand_key,
                "title": title,
                "receipt_date": parse_api_datetime(first_text(item, "rcptDt", "rgstDt")),
                "budget_amount": decimal_value(item.get("asignBdgtAmt")),
                "category_code": category_code,
                "category_name": category_name,
                "bid_numbers": _json(parse_bid_notice_numbers(item.get("bidNtceNoList"))),
                "search_text": search_text,
                "technologies": _json(technologies),
                "is_it": it.is_it,
                "it_category": it.it_category,
                "it_categories": _json(it.it_categories),
                "classification_basis": _json(it.classification_basis),
                "it_classification_version": it.version,
                "source_operations": _json([operation_name]),
                "raw_item": _json({**item, "source_operation": operation_name}),
            },
        )
