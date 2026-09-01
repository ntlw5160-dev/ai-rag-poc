from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable, Iterable

import httpx
from sqlalchemy import text

from app.config import settings
from app.database import engine
from app.services.procurement_normalization import (
    normalized_name,
    split_contract_bid_notice_number,
    stable_key,
)


ProgressCallback = Callable[[str], None]


@dataclass
class GraphSyncSummary:
    nodes: dict[str, int] = field(default_factory=dict)
    relationships: dict[str, int] = field(default_factory=dict)
    embedded_bid_notices: int = 0


def _neo_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, list):
        return [_neo_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _neo_value(item) for key, item in value.items()}
    return value


def _chunks(rows: list[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    for start in range(0, len(rows), size):
        yield rows[start : start + size]


class ProcurementGraphSyncService:
    def __init__(
        self,
        *,
        progress: ProgressCallback | None = None,
        batch_size: int = 500,
        relationship_batch_size: int = 1,
    ) -> None:
        self.progress = progress or (lambda _message: None)
        self.batch_size = max(1, batch_size)
        # Supplier-pair expansion grows quadratically with the number of
        # participants in a notice. Keep these transactions deliberately small.
        self.relationship_batch_size = max(1, relationship_batch_size)
        self._sync_agency_codes: tuple[str, ...] = ()

    def sync(
        self,
        *,
        include_embeddings: bool = True,
        force_embeddings: bool = False,
        it_only: bool = False,
        rebuild_procurement: bool = False,
        agency_codes: list[str] | None = None,
    ) -> GraphSyncSummary:
        if not settings.neo4j_password:
            raise ValueError("NEO4J_PASSWORD가 backend/.env에 설정되지 않았습니다.")
        try:
            from neo4j import GraphDatabase
        except ImportError as exc:
            raise RuntimeError("neo4j Python 패키지가 설치되지 않았습니다.") from exc

        self._sync_agency_codes = tuple(
            sorted(
                {
                    str(code).strip()
                    for code in (agency_codes or [])
                    if str(code).strip()
                    and all(character.isalnum() or character in "-_" for character in str(code).strip())
                }
            )
        )
        driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_username, settings.neo4j_password),
        )
        summary = GraphSyncSummary()
        try:
            from app.services.procurement_enrichment_service import ProcurementEnrichmentService
            from app.services.procurement_tracked_supplier_service import (
                ProcurementTrackedSupplierService,
            )

            ProcurementEnrichmentService.ensure_storage()
            ProcurementTrackedSupplierService(progress=self.progress).seed_configured_targets()
            driver.verify_connectivity()
            with driver.session(database=settings.neo4j_database) as session:
                self._ensure_graph_schema(session)
                if rebuild_procurement:
                    self._delete_procurement_graph(session)
                self._sync_agencies(session, summary, it_only=it_only)
                self._sync_suppliers(session, summary, it_only=it_only)
                self._sync_bid_notices(session, summary, it_only=it_only)
                self._sync_contracts(session, summary, it_only=it_only)
                self._sync_participations(session, summary, it_only=it_only)
                self._rebuild_supplier_relationships(session, summary)
                self._sync_order_plans(session, summary, it_only=it_only)
                self._sync_prespecs(session, summary, it_only=it_only)
                if include_embeddings:
                    summary.embedded_bid_notices = self._sync_embeddings(
                        session,
                        force=force_embeddings,
                        it_only=it_only,
                    )
        finally:
            driver.close()
        return summary

    def _agency_sql_values(self) -> str:
        return ", ".join(f"'{code}'" for code in self._sync_agency_codes)

    def _agency_column_filter(self, *columns: str) -> str:
        if not self._sync_agency_codes:
            return ""
        values = self._agency_sql_values()
        return "(" + " OR ".join(f"{column} IN ({values})" for column in columns) + ")"

    @staticmethod
    def _tracked_supplier_scope(supplier_alias: str = "s") -> str:
        return (
            "EXISTS (SELECT 1 FROM procurement_graph.tracked_suppliers tracked "
            "WHERE tracked.enabled=TRUE AND ("
            f"tracked.supplier_key={supplier_alias}.supplier_key "
            f"OR (COALESCE(tracked.business_no,'')<>'' AND tracked.business_no={supplier_alias}.business_no) "
            f"OR tracked.normalized_name={supplier_alias}.normalized_name))"
        )

    def _tracked_bid_scope(self, bid_alias: str = "b") -> str:
        supplier_scope = self._tracked_supplier_scope("tracked_bid_supplier")
        return (
            "EXISTS (SELECT 1 FROM procurement_graph.bid_participations tracked_participation "
            "JOIN procurement_graph.suppliers tracked_bid_supplier "
            "ON tracked_bid_supplier.supplier_key=tracked_participation.supplier_key "
            f"WHERE tracked_participation.bid_key={bid_alias}.bid_key AND {supplier_scope})"
        )

    def _tracked_contract_scope(self, contract_alias: str = "c") -> str:
        supplier_scope = self._tracked_supplier_scope("tracked_contract_supplier")
        return (
            "EXISTS (SELECT 1 FROM procurement_graph.contract_suppliers tracked_contract_link "
            "JOIN procurement_graph.suppliers tracked_contract_supplier "
            "ON tracked_contract_supplier.supplier_key=tracked_contract_link.supplier_key "
            f"WHERE tracked_contract_link.contract_key={contract_alias}.contract_key "
            f"AND {supplier_scope})"
        )

    def _tracked_agency_scope(self, agency_alias: str = "a") -> str:
        tracked_bid = self._tracked_bid_scope("tracked_bid")
        tracked_contract = self._tracked_contract_scope("tracked_contract")
        return (
            "EXISTS (SELECT 1 FROM procurement_graph.bid_notices tracked_bid "
            "WHERE COALESCE(tracked_bid.is_it,FALSE)=TRUE "
            f"AND (tracked_bid.notice_agency_key={agency_alias}.agency_key "
            f"OR tracked_bid.demand_agency_key={agency_alias}.agency_key "
            f"OR tracked_bid.notice_agency_key={agency_alias}.agency_code "
            f"OR tracked_bid.demand_agency_key={agency_alias}.agency_code) "
            f"AND {tracked_bid}) OR "
            "EXISTS (SELECT 1 FROM procurement_graph.contracts tracked_contract "
            "WHERE COALESCE(tracked_contract.is_it,FALSE)=TRUE "
            f"AND (tracked_contract.contract_agency_key={agency_alias}.agency_key "
            f"OR tracked_contract.contract_agency_key={agency_alias}.agency_code "
            "OR EXISTS (SELECT 1 FROM procurement_graph.contract_demands tracked_demand "
            "WHERE tracked_demand.contract_key=tracked_contract.contract_key "
            f"AND (tracked_demand.agency_key={agency_alias}.agency_key "
            f"OR tracked_demand.agency_key={agency_alias}.agency_code))) "
            f"AND {tracked_contract})"
        )

    def _repeat_winner_external_contract_scope(self, contract_alias: str = "c") -> str:
        """Include IT contracts that target-agency repeat winners performed elsewhere.

        The target-agency rebuild is the primary analysis scope, but an agency-relationship
        question also needs the repeat winners' contracts with other public institutions.
        Keep only suppliers with at least two distinct target-scope IT contracts so this
        comparison scope does not expand to every one-time bidder or winner.
        """
        if not self._sync_agency_codes:
            return ""
        values = self._agency_sql_values()
        target_scope = (
            f"target_contract.contract_agency_key IN ({values}) "
            "OR EXISTS ("
            "SELECT 1 FROM procurement_graph.contract_demands target_demand "
            "WHERE target_demand.contract_key=target_contract.contract_key "
            f"AND target_demand.agency_key IN ({values})"
            ") OR EXISTS ("
            "SELECT 1 FROM procurement_graph.bid_notices target_bid "
            "WHERE (target_bid.bid_notice_no=target_contract.bid_notice_no "
            "OR target_bid.bid_notice_no || target_bid.bid_notice_ord=target_contract.bid_notice_no) "
            f"AND (target_bid.notice_agency_key IN ({values}) "
            f"OR target_bid.demand_agency_key IN ({values}))"
            ")"
        )
        return (
            " OR EXISTS ("
            "SELECT 1 FROM procurement_graph.contract_suppliers external_supplier "
            f"WHERE external_supplier.contract_key={contract_alias}.contract_key "
            "AND external_supplier.supplier_key IN ("
            "SELECT target_supplier.supplier_key "
            "FROM procurement_graph.contract_suppliers target_supplier "
            "JOIN procurement_graph.contracts target_contract "
            "ON target_contract.contract_key=target_supplier.contract_key "
            "WHERE COALESCE(target_contract.is_it, FALSE)=TRUE "
            f"AND ({target_scope}) "
            "GROUP BY target_supplier.supplier_key "
            "HAVING COUNT(DISTINCT target_contract.contract_key) > 1"
            ")"
            ")"
        )

    def _repeat_winner_external_agency_scope(self, agency_alias: str = "a") -> str:
        """Select institutions connected to repeat winners' external IT contracts.

        A scoped IT rebuild deletes every procurement Agency node first.  Loading the
        external contracts without their signing/demand institutions makes the
        SIGNED and DEMANDED_CONTRACT MERGEs silently skip those relationships, so the
        agency analysis cannot show a repeat winner's work for another institution.
        """
        if not self._sync_agency_codes:
            return ""
        repeat_contract_scope = self._repeat_winner_external_contract_scope(
            "external_contract"
        ).removeprefix(" OR ")
        return (
            "EXISTS ("
            "SELECT 1 FROM procurement_graph.contracts external_contract "
            "WHERE COALESCE(external_contract.is_it, FALSE)=TRUE "
            "AND (external_contract.contract_agency_key="
            f"{agency_alias}.agency_key "
            "OR external_contract.contract_agency_key="
            f"{agency_alias}.agency_code "
            "OR EXISTS ("
            "SELECT 1 FROM procurement_graph.contract_demands external_demand "
            "WHERE external_demand.contract_key=external_contract.contract_key "
            f"AND (external_demand.agency_key={agency_alias}.agency_key "
            f"OR external_demand.agency_key={agency_alias}.agency_code)"
            ")) "
            f"AND ({repeat_contract_scope})"
            ")"
        )

    def _delete_procurement_graph(self, session: Any) -> None:
        """Delete second-PoC procurement nodes while preserving RFP data."""
        label_predicate = " OR ".join(
            f"n:{label}"
            for label in (
                "Agency",
                "BidNotice",
                "BusinessType",
                "Category",
                "Contract",
                "ITDomain",
                "OrderPlan",
                "Prespec",
                "Region",
                "Supplier",
                "Technology",
            )
        )
        # DETACH DELETE on a densely connected supplier node can put millions
        # of relationships in one transaction and exhaust Neo4j's transaction
        # memory. Remove procurement relationships first in bounded batches,
        # then delete the now-lightweight nodes in bounded batches.
        relationship_delete_batch_size = min(max(self.batch_size, 1000), 5000)
        node_delete_batch_size = min(self.batch_size, 100)
        deleted_relationships = 0
        while True:
            record = session.run(
                f"""
                MATCH (left)-[r]-(right)
                WHERE ({label_predicate.replace('n:', 'left:')})
                   OR ({label_predicate.replace('n:', 'right:')})
                WITH DISTINCT r LIMIT $limit
                DELETE r
                RETURN count(*) AS deleted
                """,
                limit=relationship_delete_batch_size,
            ).single()
            deleted = int(record["deleted"] if record else 0)
            deleted_relationships += deleted
            if deleted == 0:
                break
            if deleted_relationships % 1000 == 0:
                self.progress(
                    f"Neo4j 기존 조달 관계 삭제: {deleted_relationships}개"
                )
        self.progress(
            f"Neo4j 기존 조달 관계 삭제 완료: {deleted_relationships}개"
        )

        deleted_total = 0
        while True:
            record = session.run(
                f"""
                MATCH (n)
                WHERE {label_predicate}
                WITH n LIMIT $limit
                DETACH DELETE n
                RETURN count(*) AS deleted
                """,
                limit=node_delete_batch_size,
            ).single()
            deleted = int(record["deleted"] if record else 0)
            deleted_total += deleted
            if deleted == 0:
                break
            if deleted_total % 1000 == 0:
                self.progress(f"Neo4j 기존 조달 노드 삭제: {deleted_total}개")
        self.progress(f"Neo4j 기존 조달 노드 삭제 완료: {deleted_total}개")

    def rebuild_supplier_relationships(self) -> GraphSyncSummary:
        if not settings.neo4j_password:
            raise ValueError("NEO4J_PASSWORD가 backend/.env에 설정되지 않았습니다.")
        try:
            from neo4j import GraphDatabase
        except ImportError as exc:
            raise RuntimeError("neo4j Python 패키지가 설치되지 않았습니다.") from exc

        driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_username, settings.neo4j_password),
        )
        summary = GraphSyncSummary()
        try:
            driver.verify_connectivity()
            with driver.session(database=settings.neo4j_database) as session:
                self._rebuild_supplier_relationships(session, summary)
        finally:
            driver.close()
        return summary

    def sync_it_classification(self) -> GraphSyncSummary:
        """PostgreSQL의 IT 판정 속성만 Neo4j 기존 노드에 갱신합니다."""
        if not settings.neo4j_password:
            raise ValueError("NEO4J_PASSWORD가 backend/.env에 설정되지 않았습니다.")
        try:
            from neo4j import GraphDatabase
        except ImportError as exc:
            raise RuntimeError("neo4j Python 패키지가 설치되지 않았습니다.") from exc

        driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_username, settings.neo4j_password),
        )
        summary = GraphSyncSummary()
        try:
            driver.verify_connectivity()
            with driver.session(database=settings.neo4j_database) as session:
                for table, label, key_column in (
                    ("bid_notices", "BidNotice", "bid_key"),
                    ("contracts", "Contract", "contract_key"),
                    ("order_plans", "OrderPlan", "order_plan_key"),
                    ("prespecs", "Prespec", "prespec_key"),
                ):
                    rows = self._fetch_rows(
                        f"""
                        SELECT {key_column} AS item_key, is_it, it_category,
                               it_categories, classification_basis,
                               it_classification_version
                        FROM procurement_graph.{table}
                        """
                    )
                    self._run_batches(
                        session,
                        f"""
                        UNWIND $rows AS row
                        MATCH (n:{label} {{{key_column}: row.item_key}})
                        SET n.is_it=row.is_it,
                            n.it_category=row.it_category,
                            n.it_categories=row.it_categories,
                            n.classification_basis=row.classification_basis,
                            n.it_classification_version=row.it_classification_version
                        WITH n, row
                        OPTIONAL MATCH (n)-[old:IN_IT_DOMAIN]->(:ITDomain)
                        DELETE old
                        """,
                        rows,
                    )
                    self._run_batches(
                        session,
                        f"""
                        UNWIND $rows AS row
                        MATCH (n:{label} {{{key_column}: row.item_key}})
                        UNWIND row.it_categories AS category
                        MERGE (domain:ITDomain {{name: category}})
                        MERGE (n)-[:IN_IT_DOMAIN]->(domain)
                        """,
                        rows,
                    )
                    summary.nodes[label] = len(rows)
                    self.progress(f"Neo4j {label} IT 분류: {len(rows)}개")
        finally:
            driver.close()
        return summary

    @staticmethod
    def _ensure_graph_schema(session: Any) -> None:
        statements = (
            "CREATE CONSTRAINT agency_code_unique IF NOT EXISTS FOR (n:Agency) REQUIRE n.agency_code IS UNIQUE",
            "CREATE CONSTRAINT bid_key_unique IF NOT EXISTS FOR (n:BidNotice) REQUIRE n.bid_key IS UNIQUE",
            "CREATE CONSTRAINT contract_key_unique IF NOT EXISTS FOR (n:Contract) REQUIRE n.contract_key IS UNIQUE",
            "CREATE CONSTRAINT supplier_key_unique IF NOT EXISTS FOR (n:Supplier) REQUIRE n.supplier_key IS UNIQUE",
            "CREATE CONSTRAINT category_code_unique IF NOT EXISTS FOR (n:Category) REQUIRE n.category_code IS UNIQUE",
            "CREATE CONSTRAINT technology_key_unique IF NOT EXISTS FOR (n:Technology) REQUIRE n.technology_key IS UNIQUE",
            "CREATE CONSTRAINT it_domain_name_unique IF NOT EXISTS FOR (n:ITDomain) REQUIRE n.name IS UNIQUE",
            "CREATE CONSTRAINT order_plan_key_unique IF NOT EXISTS FOR (n:OrderPlan) REQUIRE n.order_plan_key IS UNIQUE",
            "CREATE CONSTRAINT prespec_key_unique IF NOT EXISTS FOR (n:Prespec) REQUIRE n.prespec_key IS UNIQUE",
            "CREATE INDEX agency_name_idx IF NOT EXISTS FOR (n:Agency) ON (n.name)",
            "CREATE INDEX supplier_name_idx IF NOT EXISTS FOR (n:Supplier) ON (n.name)",
            "CREATE INDEX bid_notice_date_idx IF NOT EXISTS FOR (n:BidNotice) ON (n.notice_date)",
            "CREATE INDEX bid_notice_it_idx IF NOT EXISTS FOR (n:BidNotice) ON (n.is_it, n.it_category)",
            """
            CREATE FULLTEXT INDEX bid_notice_fulltext_v1 IF NOT EXISTS
            FOR (n:BidNotice) ON EACH [n.title, n.search_text]
            """,
            """
            CREATE VECTOR INDEX bid_notice_qwen3_embedding_v1 IF NOT EXISTS
            FOR (n:BidNotice) ON (n.search_embedding)
            OPTIONS {indexConfig: {
                `vector.dimensions`: 1024,
                `vector.similarity_function`: 'cosine'
            }}
            """,
        )
        for statement in statements:
            session.run(statement).consume()

    @staticmethod
    def _fetch_rows(query: str) -> list[dict[str, Any]]:
        with engine.connect() as connection:
            return [
                {key: _neo_value(value) for key, value in dict(row).items()}
                for row in connection.execute(text(query)).mappings().all()
            ]

    def _run_batches(self, session: Any, cypher: str, rows: list[dict[str, Any]]) -> None:
        for batch in _chunks(rows, self.batch_size):
            session.run(cypher, rows=batch).consume()

    def _sync_agencies(
        self,
        session: Any,
        summary: GraphSyncSummary,
        *,
        it_only: bool = False,
    ) -> None:
        agency_filter = self._agency_column_filter("a.agency_key", "a.agency_code")
        external_agency_scope = (
            self._repeat_winner_external_agency_scope("a") if it_only else ""
        )
        tracked_agency_scope = self._tracked_agency_scope("a") if it_only else ""
        agency_conditions = [
            value
            for value in (agency_filter, external_agency_scope, tracked_agency_scope)
            if value
        ]
        where_clause = (
            "WHERE (" + " OR ".join(agency_conditions) + ")"
            if agency_conditions
            else ""
        )
        rows = self._fetch_rows(
            f"""
            SELECT a.agency_key, a.agency_code, a.name, a.normalized_name, a.source_roles,
                   p.business_no, p.corporation_registration_no, p.abbreviation_name,
                   p.english_name, p.jurisdiction_name, p.institution_type_large,
                   p.institution_type_middle, p.institution_type_small,
                   p.business_condition_name, p.industry_name, p.region_code,
                   p.region_name, p.postal_code, p.address, p.detail_address,
                   p.phone, p.fax, p.homepage, p.top_level_agency_code,
                   p.top_level_agency_name
            FROM procurement_graph.agencies a
            LEFT JOIN procurement_graph.agency_profiles p ON p.agency_key=a.agency_key
            {where_clause}
            """
        )
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            MERGE (a:Agency {agency_code: row.agency_key})
            SET a.source_code=row.agency_code,
                a.name=row.name,
                a.normalized_name=row.normalized_name,
                a.source_roles=row.source_roles,
                a.business_no=row.business_no,
                a.corporation_registration_no=row.corporation_registration_no,
                a.abbreviation_name=row.abbreviation_name,
                a.english_name=row.english_name,
                a.jurisdiction_name=row.jurisdiction_name,
                a.institution_type_large=row.institution_type_large,
                a.institution_type_middle=row.institution_type_middle,
                a.institution_type_small=row.institution_type_small,
                a.business_condition_name=row.business_condition_name,
                a.industry_name=row.industry_name,
                a.region_code=row.region_code,
                a.region_name=row.region_name,
                a.postal_code=row.postal_code,
                a.address=row.address,
                a.detail_address=row.detail_address,
                a.phone=row.phone,
                a.fax=row.fax,
                a.homepage=row.homepage,
                a.top_level_agency_code=row.top_level_agency_code,
                a.top_level_agency_name=row.top_level_agency_name
            """,
            rows,
        )
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            WITH row
            WHERE row.top_level_agency_code IS NOT NULL
              AND row.top_level_agency_code <> ''
              AND row.top_level_agency_code <> row.agency_key
            MATCH (a:Agency {agency_code: row.agency_key})
            MERGE (parent:Agency {agency_code: row.top_level_agency_code})
            ON CREATE SET parent.name=row.top_level_agency_name,
                          parent.normalized_name=row.top_level_agency_name
            MERGE (a)-[:BELONGS_TO]->(parent)
            """,
            rows,
        )
        summary.nodes["Agency"] = len(rows)
        self.progress(f"Neo4j Agency: {len(rows)}개")

    def _sync_suppliers(
        self,
        session: Any,
        summary: GraphSyncSummary,
        *,
        it_only: bool = False,
    ) -> None:
        bid_scope = self._agency_column_filter("b.notice_agency_key", "b.demand_agency_key")
        contract_scope = self._agency_column_filter("c.contract_agency_key")
        demand_scope = (
            " OR EXISTS (SELECT 1 FROM procurement_graph.contract_demands cd "
            "WHERE cd.contract_key=c.contract_key "
            f"AND cd.agency_key IN ({self._agency_sql_values()}))"
            if self._sync_agency_codes
            else ""
        )
        linked_bid_scope = (
            " OR EXISTS (SELECT 1 FROM procurement_graph.bid_notices linked_bid "
            "WHERE (linked_bid.bid_notice_no=c.bid_notice_no "
            "OR linked_bid.bid_notice_no || linked_bid.bid_notice_ord=c.bid_notice_no) "
            f"AND (linked_bid.notice_agency_key IN ({self._agency_sql_values()}) "
            f"OR linked_bid.demand_agency_key IN ({self._agency_sql_values()})))"
            if self._sync_agency_codes
            else ""
        )
        tracked_contract_scope = self._tracked_contract_scope("c")
        tracked_bid_scope = self._tracked_bid_scope("b")
        tracked_supplier_scope = self._tracked_supplier_scope("s")
        contract_selection = " OR ".join(
            value
            for value in (
                contract_scope,
                demand_scope.removeprefix(" OR "),
                linked_bid_scope.removeprefix(" OR "),
                tracked_contract_scope,
            )
            if value
        )
        bid_selection = " OR ".join(
            value for value in (bid_scope, tracked_bid_scope) if value
        )
        supplier_filter = f"""
            WHERE EXISTS (
                SELECT 1
                FROM procurement_graph.contract_suppliers cs
                JOIN procurement_graph.contracts c ON c.contract_key=cs.contract_key
                WHERE cs.supplier_key=s.supplier_key
                  AND COALESCE(c.is_it, FALSE)=TRUE
                  {f'AND ({contract_selection})' if contract_selection else ''}
            )
            OR EXISTS (
                SELECT 1
                FROM procurement_graph.bid_participations bp
                JOIN procurement_graph.bid_notices b ON b.bid_key=bp.bid_key
                WHERE bp.supplier_key=s.supplier_key
                  AND COALESCE(b.is_it, FALSE)=TRUE
                  {f'AND ({bid_selection})' if bid_selection else ''}
            )
            OR {tracked_supplier_scope}
        """ if it_only else ""
        rows = self._fetch_rows(
            f"""
            SELECT s.supplier_key, s.business_no, s.name, s.normalized_name, s.ceo_name,
                   p.english_name, p.opening_date, p.region_code, p.region_name,
                   p.postal_code, p.address, p.detail_address, p.phone, p.fax,
                   p.country_name, p.homepage, p.manufacturer_division_name,
                   p.employee_count, p.business_division_names,
                   p.head_office_division_name, p.registered_at, p.changed_at,
                   ARRAY(
                       SELECT COALESCE(i.industry_name, i.industry_code)
                       FROM procurement_graph.supplier_industries i
                       WHERE i.supplier_key=s.supplier_key
                       ORDER BY i.is_representative DESC, i.industry_name
                   ) AS industries,
                   ARRAY(
                       SELECT COALESCE(pr.product_name, pr.product_code)
                       FROM procurement_graph.supplier_products pr
                       WHERE pr.supplier_key=s.supplier_key
                       ORDER BY pr.is_representative DESC, pr.product_name
                   ) AS supplied_products
                   , EXISTS (
                       SELECT 1 FROM procurement_graph.tracked_suppliers tracked
                       WHERE tracked.enabled=TRUE AND (
                           tracked.supplier_key=s.supplier_key
                           OR (COALESCE(tracked.business_no,'')<>'' AND tracked.business_no=s.business_no)
                           OR tracked.normalized_name=s.normalized_name
                       )
                   ) AS is_tracked
                   , EXISTS (
                       SELECT 1 FROM procurement_graph.tracked_suppliers tracked
                       WHERE tracked.enabled=TRUE AND tracked.is_our_company=TRUE AND (
                           tracked.supplier_key=s.supplier_key
                           OR (COALESCE(tracked.business_no,'')<>'' AND tracked.business_no=s.business_no)
                           OR tracked.normalized_name=s.normalized_name
                       )
                   ) AS is_our_company
            FROM procurement_graph.suppliers s
            LEFT JOIN procurement_graph.supplier_profiles p
              ON p.supplier_key=s.supplier_key
            {supplier_filter}
            """
        )
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            MERGE (s:Supplier {supplier_key: row.supplier_key})
            SET s.business_no=row.business_no,
                s.name=row.name,
                s.normalized_name=row.normalized_name,
                s.ceo_name=row.ceo_name,
                s.english_name=row.english_name,
                s.opening_date=row.opening_date,
                s.region_code=row.region_code,
                s.region_name=row.region_name,
                s.postal_code=row.postal_code,
                s.address=row.address,
                s.detail_address=row.detail_address,
                s.phone=row.phone,
                s.fax=row.fax,
                s.country_name=row.country_name,
                s.homepage=row.homepage,
                s.manufacturer_division_name=row.manufacturer_division_name,
                s.employee_count=row.employee_count,
                s.business_division_names=row.business_division_names,
                s.head_office_division_name=row.head_office_division_name,
                s.registered_at=row.registered_at,
                s.changed_at=row.changed_at,
                s.industries=row.industries,
                s.supplied_products=row.supplied_products
                , s.is_tracked=row.is_tracked
                , s.is_our_company=row.is_our_company
            """,
            rows,
        )
        summary.nodes["Supplier"] = len(rows)
        self.progress(f"Neo4j Supplier: {len(rows)}개")

    def _sync_bid_notices(
        self,
        session: Any,
        summary: GraphSyncSummary,
        *,
        it_only: bool = False,
    ) -> None:
        conditions = ["COALESCE(is_it, FALSE)=TRUE"] if it_only else []
        agency_scope = self._agency_column_filter("b.notice_agency_key", "b.demand_agency_key")
        if it_only:
            scope = " OR ".join(
                value for value in (agency_scope, self._tracked_bid_scope("b")) if value
            )
            if scope:
                conditions.append(f"({scope})")
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = self._fetch_rows(
            f"""
            SELECT bid_key, bid_notice_no, bid_notice_ord, business_type, title,
                   notice_date, close_date, notice_agency_key, demand_agency_key,
                   category_code, category_name, budget_amount, estimated_price,
                   search_text, technologies, is_it, it_category, it_categories,
                   classification_basis, it_classification_version, detail_url
            FROM procurement_graph.bid_notices b
            {where_clause}
            """
        )
        for row in rows:
            row["category_key"] = row.get("category_code") or stable_key(
                "category", normalized_name(row.get("category_name"))
            )
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            MERGE (b:BidNotice {bid_key: row.bid_key})
            SET b.bid_notice_no=row.bid_notice_no,
                b.bid_notice_ord=row.bid_notice_ord,
                b.business_type=row.business_type,
                b.title=row.title,
                b.notice_date=row.notice_date,
                b.close_date=row.close_date,
                b.budget_amount=row.budget_amount,
                b.estimated_price=row.estimated_price,
                b.search_text=row.search_text,
                b.is_it=row.is_it,
                b.it_category=row.it_category,
                b.it_categories=row.it_categories,
                b.classification_basis=row.classification_basis,
                b.it_classification_version=row.it_classification_version,
                b.detail_url=row.detail_url
            """,
            rows,
        )
        relationship_queries = (
            """
            UNWIND $rows AS row
            WITH row WHERE row.notice_agency_key IS NOT NULL
            MATCH (a:Agency {agency_code: row.notice_agency_key})
            MATCH (b:BidNotice {bid_key: row.bid_key})
            MERGE (a)-[:ISSUED]->(b)
            """,
            """
            UNWIND $rows AS row
            WITH row WHERE row.demand_agency_key IS NOT NULL
            MATCH (a:Agency {agency_code: row.demand_agency_key})
            MATCH (b:BidNotice {bid_key: row.bid_key})
            MERGE (a)-[:DEMANDED]->(b)
            """,
            """
            UNWIND $rows AS row
            WITH row WHERE row.category_name IS NOT NULL AND row.category_name <> ''
            MATCH (b:BidNotice {bid_key: row.bid_key})
            MERGE (c:Category {category_code: row.category_key})
            SET c.source_code=row.category_code, c.name=row.category_name
            MERGE (b)-[:IN_CATEGORY]->(c)
            """,
            """
            UNWIND $rows AS row
            MATCH (b:BidNotice {bid_key: row.bid_key})
            UNWIND row.technologies AS technology
            MERGE (t:Technology {technology_key: technology})
            SET t.name=technology
            MERGE (b)-[:REQUIRES_TECH]->(t)
            """,
            """
            UNWIND $rows AS row
            MATCH (b:BidNotice {bid_key: row.bid_key})
            OPTIONAL MATCH (b)-[old:IN_IT_DOMAIN]->(:ITDomain)
            DELETE old
            """,
            """
            UNWIND $rows AS row
            MATCH (b:BidNotice {bid_key: row.bid_key})
            UNWIND row.it_categories AS category
            MERGE (domain:ITDomain {name: category})
            MERGE (b)-[:IN_IT_DOMAIN]->(domain)
            """,
        )
        for query in relationship_queries:
            self._run_batches(session, query, rows)
        summary.nodes["BidNotice"] = len(rows)
        summary.relationships["ISSUED/DEMANDED/IN_CATEGORY/REQUIRES_TECH/IN_IT_DOMAIN"] = len(rows)
        self.progress(f"Neo4j BidNotice: {len(rows)}개")

    def _sync_contracts(
        self,
        session: Any,
        summary: GraphSyncSummary,
        *,
        it_only: bool = False,
    ) -> None:
        conditions = ["COALESCE(c.is_it, FALSE)=TRUE"] if it_only else []
        contract_scope = self._agency_column_filter("c.contract_agency_key")
        if contract_scope:
            values = self._agency_sql_values()
            external_repeat_scope = self._repeat_winner_external_contract_scope("c")
            conditions.append(
                "(" + contract_scope
                + " OR EXISTS (SELECT 1 FROM procurement_graph.contract_demands cd "
                + "WHERE cd.contract_key=c.contract_key "
                + f"AND cd.agency_key IN ({values}))"
                + " OR EXISTS (SELECT 1 FROM procurement_graph.bid_notices b "
                + "WHERE (b.bid_notice_no=c.bid_notice_no "
                + "OR b.bid_notice_no || b.bid_notice_ord=c.bid_notice_no) "
                + f"AND (b.notice_agency_key IN ({values}) OR b.demand_agency_key IN ({values})))"
                + external_repeat_scope
                + " OR " + self._tracked_contract_scope("c")
                + ")"
            )
        elif it_only:
            conditions.append(self._tracked_contract_scope("c"))
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = self._fetch_rows(
            f"""
            SELECT contract_key, unified_contract_no, decision_contract_no,
                   bid_notice_no, business_type, title, contract_date, amount,
                   total_amount, contract_agency_key, category_code, category_name,
                   contract_method, search_text, technologies, is_it, it_category,
                   it_categories, classification_basis, it_classification_version, detail_url,
                   source_operations
            FROM procurement_graph.contracts c
            {where_clause}
            """
        )
        for row in rows:
            row["category_key"] = row.get("category_code") or stable_key(
                "category", normalized_name(row.get("category_name"))
            )
            base_no, notice_ord = split_contract_bid_notice_number(row.get("bid_notice_no"))
            row["bid_notice_base_no"] = base_no
            row["bid_notice_ord_from_contract"] = notice_ord
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            MERGE (c:Contract {contract_key: row.contract_key})
            SET c.unified_contract_no=row.unified_contract_no,
                c.decision_contract_no=row.decision_contract_no,
                c.bid_notice_no=row.bid_notice_no,
                c.business_type=row.business_type,
                c.title=row.title,
                c.contract_date=row.contract_date,
                c.amount=row.amount,
                c.total_amount=row.total_amount,
                c.contract_method=row.contract_method,
                c.search_text=row.search_text,
                c.is_it=row.is_it,
                c.it_category=row.it_category,
                c.it_categories=row.it_categories,
                c.classification_basis=row.classification_basis,
                c.it_classification_version=row.it_classification_version,
                c.source_operations=row.source_operations,
                c.detail_url=row.detail_url
            """,
            rows,
        )
        queries = (
            """
            UNWIND $rows AS row
            WITH row WHERE row.contract_agency_key IS NOT NULL
            MATCH (a:Agency {agency_code: row.contract_agency_key})
            MATCH (c:Contract {contract_key: row.contract_key})
            MERGE (a)-[:SIGNED]->(c)
            """,
            """
            UNWIND $rows AS row
            WITH row WHERE row.bid_notice_no IS NOT NULL AND row.bid_notice_no <> ''
            MATCH (c:Contract {contract_key: row.contract_key})
            MATCH (b:BidNotice)
            WHERE b.bid_notice_no = row.bid_notice_no
               OR b.bid_notice_no + b.bid_notice_ord = row.bid_notice_no
               OR (
                   row.bid_notice_ord_from_contract <> ''
                   AND b.bid_notice_no = row.bid_notice_base_no
                   AND right('00' + coalesce(b.bid_notice_ord, ''), 2)
                       = row.bid_notice_ord_from_contract
               )
            MERGE (b)-[:RESULTED_IN]->(c)
            """,
            """
            UNWIND $rows AS row
            WITH row WHERE row.category_name IS NOT NULL AND row.category_name <> ''
            MATCH (c:Contract {contract_key: row.contract_key})
            MERGE (category:Category {category_code: row.category_key})
            SET category.source_code=row.category_code, category.name=row.category_name
            MERGE (c)-[:IN_CATEGORY]->(category)
            """,
            """
            UNWIND $rows AS row
            MATCH (c:Contract {contract_key: row.contract_key})
            UNWIND row.technologies AS technology
            MERGE (t:Technology {technology_key: technology})
            SET t.name=technology
            MERGE (c)-[:USES_TECH]->(t)
            """,
            """
            UNWIND $rows AS row
            MATCH (c:Contract {contract_key: row.contract_key})
            OPTIONAL MATCH (c)-[old:IN_IT_DOMAIN]->(:ITDomain)
            DELETE old
            """,
            """
            UNWIND $rows AS row
            MATCH (c:Contract {contract_key: row.contract_key})
            UNWIND row.it_categories AS category
            MERGE (domain:ITDomain {name: category})
            MERGE (c)-[:IN_IT_DOMAIN]->(domain)
            """,
        )
        for query in queries:
            self._run_batches(session, query, rows)

        demand_rows = self._fetch_rows(
            """
            SELECT d.contract_key, d.agency_key
            FROM procurement_graph.contract_demands d
            JOIN procurement_graph.contracts c ON c.contract_key=d.contract_key
            """
            + (" WHERE COALESCE(c.is_it, FALSE)=TRUE" if it_only else "")
        )
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            MATCH (a:Agency {agency_code: row.agency_key})
            MATCH (c:Contract {contract_key: row.contract_key})
            MERGE (a)-[:DEMANDED_CONTRACT]->(c)
            """,
            demand_rows,
        )
        supplier_rows = self._fetch_rows(
            """
            SELECT cs.contract_key, cs.supplier_key, cs.supplier_role,
                   cs.joint_method, cs.share_rate
            FROM procurement_graph.contract_suppliers cs
            JOIN procurement_graph.contracts c ON c.contract_key=cs.contract_key
            """
            + (" WHERE COALESCE(c.is_it, FALSE)=TRUE" if it_only else "")
        )
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            MATCH (c:Contract {contract_key: row.contract_key})
            MATCH (s:Supplier {supplier_key: row.supplier_key})
            MERGE (c)-[r:AWARDED_TO]->(s)
            SET r.supplier_role=row.supplier_role,
                r.joint_method=row.joint_method,
                r.share_rate=row.share_rate
            """,
            supplier_rows,
        )
        summary.nodes["Contract"] = len(rows)
        summary.relationships["AWARDED_TO"] = len(supplier_rows)
        summary.relationships["DEMANDED_CONTRACT"] = len(demand_rows)
        self.progress(f"Neo4j Contract: {len(rows)}개")

    def _sync_participations(
        self,
        session: Any,
        summary: GraphSyncSummary,
        *,
        it_only: bool = False,
    ) -> None:
        conditions = ["COALESCE(b.is_it, FALSE)=TRUE"] if it_only else []
        agency_scope = self._agency_column_filter("b.notice_agency_key", "b.demand_agency_key")
        if it_only:
            scope = " OR ".join(
                value for value in (agency_scope, self._tracked_bid_scope("b")) if value
            )
            if scope:
                conditions.append(f"({scope})")
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = self._fetch_rows(
            f"""
            SELECT p.bid_key, p.supplier_key, p.source_kind, p.participation_role,
                   p.bid_amount, p.bid_rate, p.result_status, p.bid_rank, p.bid_datetime,
                   p.price_score, p.technology_score, p.technology_raw_score,
                   p.total_score,
                   CASE WHEN p.participation_role='winner' THEN TRUE ELSE FALSE END AS is_winner
            FROM procurement_graph.bid_participations p
            JOIN procurement_graph.bid_notices b ON b.bid_key=p.bid_key
            {where_clause}
            """
        )
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            MATCH (b:BidNotice {bid_key: row.bid_key})
            MATCH (s:Supplier {supplier_key: row.supplier_key})
            MERGE (s)-[r:PARTICIPATED_IN {
                source_kind: row.source_kind,
                participation_role: row.participation_role
            }]->(b)
            SET r.bid_amount=row.bid_amount,
                r.bid_rate=row.bid_rate,
                r.result_status=row.result_status,
                r.bid_rank=row.bid_rank,
                r.bid_datetime=row.bid_datetime,
                r.price_score=row.price_score,
                r.technology_score=row.technology_score,
                r.technology_raw_score=row.technology_raw_score,
                r.total_score=row.total_score,
                r.is_winner=row.is_winner
            """,
            rows,
        )
        summary.relationships["PARTICIPATED_IN"] = len(rows)
        self.progress(f"Neo4j PARTICIPATED_IN: {len(rows)}개")

    def _rebuild_supplier_relationships(
        self,
        session: Any,
        summary: GraphSyncSummary,
    ) -> None:
        self._normalize_participation_winner_flags(session)
        self._delete_supplier_relationships(session, "COMPETED_WITH")
        bid_keys = self._relationship_source_keys(
            session,
            """
            MATCH (bid:BidNotice)<-[:PARTICIPATED_IN]-(:Supplier)
            RETURN DISTINCT bid.bid_key AS entity_key
            ORDER BY entity_key
            """,
        )
        self._rebuild_competition_relationships(session, bid_keys)
        competition_count = session.run(
            "MATCH ()-[r:COMPETED_WITH]->() RETURN count(r) AS count"
        ).single()["count"]

        self._delete_supplier_relationships(session, "COOPERATED_WITH")
        contract_keys = self._relationship_source_keys(
            session,
            """
            MATCH (contract:Contract)-[:AWARDED_TO]->(:Supplier)
            RETURN DISTINCT contract.contract_key AS entity_key
            ORDER BY entity_key
            """,
        )
        self._run_relationship_batches(
            session,
            """
            UNWIND $rows AS row
            MATCH (contract:Contract {contract_key: row.entity_key})
            MATCH (left:Supplier)<-[:AWARDED_TO]-(contract)
                  -[:AWARDED_TO]->(right:Supplier)
            WHERE left.supplier_key < right.supplier_key
            WITH DISTINCT left, right, contract
            MERGE (left)-[r:COOPERATED_WITH]->(right)
            ON CREATE SET
                r.cooperation_count=1,
                r.first_cooperated_at=contract.contract_date,
                r.last_cooperated_at=contract.contract_date
            ON MATCH SET
                r.cooperation_count=coalesce(r.cooperation_count, 0) + 1,
                r.first_cooperated_at=CASE
                    WHEN contract.contract_date IS NULL THEN r.first_cooperated_at
                    WHEN r.first_cooperated_at IS NULL
                         OR contract.contract_date < r.first_cooperated_at
                    THEN contract.contract_date
                    ELSE r.first_cooperated_at
                END,
                r.last_cooperated_at=CASE
                    WHEN contract.contract_date IS NULL THEN r.last_cooperated_at
                    WHEN r.last_cooperated_at IS NULL
                         OR contract.contract_date > r.last_cooperated_at
                    THEN contract.contract_date
                    ELSE r.last_cooperated_at
                END
            """,
            contract_keys,
            label="협력관계",
        )
        cooperation_count = session.run(
            "MATCH ()-[r:COOPERATED_WITH]->() RETURN count(r) AS count"
        ).single()["count"]
        summary.relationships["COMPETED_WITH"] = int(competition_count)
        summary.relationships["COOPERATED_WITH"] = int(cooperation_count)
        self.progress(
            f"Neo4j 업체관계: 경쟁 {competition_count}개, 협력 {cooperation_count}개"
        )

    def _rebuild_competition_relationships(
        self,
        session: Any,
        bid_keys: list[str],
    ) -> None:
        merge_cypher = """
            UNWIND $rows AS row
            MATCH (left:Supplier {supplier_key: row.left_key})
            MATCH (right:Supplier {supplier_key: row.right_key})
            MERGE (left)-[r:COMPETED_WITH]->(right)
            ON CREATE SET
                r.competition_count=1,
                r.first_competed_at=row.notice_date,
                r.last_competed_at=row.notice_date,
                r.competition_basis='winner_vs_participant'
            ON MATCH SET
                r.competition_count=coalesce(r.competition_count, 0) + 1,
                r.first_competed_at=CASE
                    WHEN row.notice_date IS NULL THEN r.first_competed_at
                    WHEN r.first_competed_at IS NULL
                         OR row.notice_date < r.first_competed_at
                    THEN row.notice_date
                    ELSE r.first_competed_at
                END,
                r.last_competed_at=CASE
                    WHEN row.notice_date IS NULL THEN r.last_competed_at
                    WHEN r.last_competed_at IS NULL
                         OR row.notice_date > r.last_competed_at
                    THEN row.notice_date
                    ELSE r.last_competed_at
                END,
                r.competition_basis='winner_vs_participant'
        """
        total = len(bid_keys)
        skipped_without_winner = 0
        created_pair_events = 0
        for processed, bid_key in enumerate(bid_keys, start=1):
            participant_records = list(
                session.run(
                    """
                    MATCH (bid:BidNotice {bid_key: $bid_key})
                    MATCH (supplier:Supplier)-[participation:PARTICIPATED_IN]->(bid)
                    WITH bid, supplier,
                         max(CASE
                             WHEN participation.participation_role='winner'
                             THEN 1 ELSE 0
                         END) AS won
                    RETURN supplier.supplier_key AS supplier_key,
                           (won=1) AS is_winner,
                           bid.notice_date AS notice_date
                    """,
                    bid_key=bid_key,
                )
            )
            participant_keys = {
                str(record["supplier_key"])
                for record in participant_records
                if record.get("supplier_key") is not None
            }
            winner_keys = {
                str(record["supplier_key"])
                for record in participant_records
                if record.get("supplier_key") is not None and record.get("is_winner")
            }
            if not winner_keys:
                winner_keys = {
                    str(record["supplier_key"])
                    for record in session.run(
                        """
                        MATCH (bid:BidNotice {bid_key: $bid_key})
                              -[:RESULTED_IN]->(:Contract)
                              -[:AWARDED_TO]->(supplier:Supplier)
                        RETURN DISTINCT supplier.supplier_key AS supplier_key
                        """,
                        bid_key=bid_key,
                    )
                    if record.get("supplier_key") is not None
                }
            competitor_keys = participant_keys - winner_keys
            if not winner_keys or not competitor_keys:
                if not winner_keys:
                    skipped_without_winner += 1
            else:
                notice_date = next(
                    (
                        record.get("notice_date")
                        for record in participant_records
                        if record.get("notice_date") is not None
                    ),
                    None,
                )
                created_pair_events += self._run_row_stream_batches(
                    session,
                    merge_cypher,
                    self._competition_pair_rows(
                        winner_keys,
                        competitor_keys,
                        notice_date,
                    ),
                )
            if processed == total or processed % 100 == 0:
                self.progress(
                    "Neo4j 경쟁관계: "
                    f"{processed}/{total}개 공고 처리, "
                    f"직접 경쟁 {created_pair_events}건, "
                    f"낙찰업체 미확인 {skipped_without_winner}건"
                )

    @staticmethod
    def _competition_pair_rows(
        winner_keys: set[str],
        competitor_keys: set[str],
        notice_date: Any,
    ) -> Iterable[dict[str, Any]]:
        for winner_key in sorted(winner_keys):
            for competitor_key in sorted(competitor_keys):
                if winner_key == competitor_key:
                    continue
                left_key, right_key = sorted((winner_key, competitor_key))
                yield {
                    "left_key": left_key,
                    "right_key": right_key,
                    "notice_date": notice_date,
                }

    def _run_row_stream_batches(
        self,
        session: Any,
        cypher: str,
        rows: Iterable[dict[str, Any]],
    ) -> int:
        batch: list[dict[str, Any]] = []
        processed = 0
        for row in rows:
            batch.append(row)
            if len(batch) >= self.batch_size:
                session.run(cypher, rows=batch).consume()
                processed += len(batch)
                batch = []
        if batch:
            session.run(cypher, rows=batch).consume()
            processed += len(batch)
        return processed

    def _delete_supplier_relationships(
        self,
        session: Any,
        relationship_type: str,
    ) -> None:
        if relationship_type not in {"COMPETED_WITH", "COOPERATED_WITH"}:
            raise ValueError(f"지원하지 않는 업체 관계입니다: {relationship_type}")
        deleted_total = 0
        while True:
            record = session.run(
                f"""
                MATCH ()-[r:{relationship_type}]->()
                WITH r LIMIT $limit
                DELETE r
                RETURN count(*) AS deleted
                """,
                limit=self.batch_size,
            ).single()
            deleted = int(record["deleted"] if record else 0)
            deleted_total += deleted
            if deleted < self.batch_size:
                break
        if deleted_total:
            self.progress(
                f"Neo4j {relationship_type} 기존 관계 삭제: {deleted_total}개"
            )

    def _normalize_participation_winner_flags(self, session: Any) -> None:
        updated_total = 0
        while True:
            record = session.run(
                """
                MATCH ()-[r:PARTICIPATED_IN]->()
                WHERE coalesce(r.is_winner, false)
                      <> CASE
                             WHEN r.participation_role='winner' THEN true
                             ELSE false
                         END
                WITH r LIMIT $limit
                SET r.is_winner = CASE
                    WHEN r.participation_role='winner' THEN true
                    ELSE false
                END
                RETURN count(*) AS updated
                """,
                limit=self.batch_size,
            ).single()
            updated = int(record["updated"] if record else 0)
            updated_total += updated
            if updated < self.batch_size:
                break
        if updated_total:
            self.progress(
                "Neo4j PARTICIPATED_IN 낙찰 표시 정리: "
                f"{updated_total}개"
            )

    @staticmethod
    def _relationship_source_keys(session: Any, cypher: str) -> list[str]:
        return [
            str(record["entity_key"])
            for record in session.run(cypher)
            if record.get("entity_key") is not None
        ]

    def _run_relationship_batches(
        self,
        session: Any,
        cypher: str,
        entity_keys: list[str],
        *,
        label: str,
    ) -> None:
        total = len(entity_keys)
        processed = 0
        for keys in _chunks(
            [{"entity_key": entity_key} for entity_key in entity_keys],
            self.relationship_batch_size,
        ):
            session.run(cypher, rows=keys).consume()
            processed += len(keys)
            if processed == total or processed % 100 == 0:
                self.progress(f"Neo4j {label}: {processed}/{total}개 기준 처리")

    def _sync_order_plans(
        self,
        session: Any,
        summary: GraphSyncSummary,
        *,
        it_only: bool = False,
    ) -> None:
        conditions = ["COALESCE(is_it, FALSE)=TRUE"] if it_only else []
        agency_scope = self._agency_column_filter("agency_key")
        if agency_scope:
            conditions.append(agency_scope)
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = self._fetch_rows(
            f"""
            SELECT order_plan_key, business_type, agency_key, title, order_year,
                   order_month, planned_amount, category_code, category_name,
                   bid_notice_numbers, search_text, technologies, is_it, it_category,
                   it_categories, classification_basis, it_classification_version
            FROM procurement_graph.order_plans
            {where_clause}
            """
        )
        for row in rows:
            row["category_key"] = row.get("category_code") or stable_key(
                "category", normalized_name(row.get("category_name"))
            )
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            MERGE (p:OrderPlan {order_plan_key: row.order_plan_key})
            SET p.business_type=row.business_type,
                p.title=row.title,
                p.order_year=row.order_year,
                p.order_month=row.order_month,
                p.planned_amount=row.planned_amount,
                p.search_text=row.search_text,
                p.is_it=row.is_it,
                p.it_category=row.it_category,
                p.it_categories=row.it_categories,
                p.classification_basis=row.classification_basis,
                p.it_classification_version=row.it_classification_version
            """,
            rows,
        )
        queries = (
            """
            UNWIND $rows AS row
            WITH row WHERE row.agency_key IS NOT NULL
            MATCH (a:Agency {agency_code: row.agency_key})
            MATCH (p:OrderPlan {order_plan_key: row.order_plan_key})
            MERGE (a)-[:PLANS]->(p)
            """,
            """
            UNWIND $rows AS row
            MATCH (p:OrderPlan {order_plan_key: row.order_plan_key})
            UNWIND row.bid_notice_numbers AS notice_number
            MATCH (b:BidNotice)
            WHERE b.bid_notice_no = notice_number
               OR b.bid_notice_no + b.bid_notice_ord = notice_number
            MERGE (p)-[:ANNOUNCED_AS]->(b)
            """,
            """
            UNWIND $rows AS row
            MATCH (p:OrderPlan {order_plan_key: row.order_plan_key})
            UNWIND row.technologies AS technology
            MERGE (t:Technology {technology_key: technology}) SET t.name=technology
            MERGE (p)-[:REQUIRES_TECH]->(t)
            """,
            """
            UNWIND $rows AS row
            MATCH (p:OrderPlan {order_plan_key: row.order_plan_key})
            OPTIONAL MATCH (p)-[old:IN_IT_DOMAIN]->(:ITDomain)
            DELETE old
            """,
            """
            UNWIND $rows AS row
            MATCH (p:OrderPlan {order_plan_key: row.order_plan_key})
            UNWIND row.it_categories AS category
            MERGE (domain:ITDomain {name: category})
            MERGE (p)-[:IN_IT_DOMAIN]->(domain)
            """,
        )
        for query in queries:
            self._run_batches(session, query, rows)
        summary.nodes["OrderPlan"] = len(rows)
        self.progress(f"Neo4j OrderPlan: {len(rows)}개")

    def _sync_prespecs(
        self,
        session: Any,
        summary: GraphSyncSummary,
        *,
        it_only: bool = False,
    ) -> None:
        conditions = ["COALESCE(is_it, FALSE)=TRUE"] if it_only else []
        agency_scope = self._agency_column_filter("order_agency_key", "demand_agency_key")
        if agency_scope:
            conditions.append(agency_scope)
        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        rows = self._fetch_rows(
            f"""
            SELECT prespec_key, business_type, order_agency_key, demand_agency_key,
                   title, receipt_date, budget_amount, category_code, category_name,
                   bid_notice_numbers, search_text, technologies, is_it, it_category,
                   it_categories, classification_basis, it_classification_version,
                   source_operations
            FROM procurement_graph.prespecs
            {where_clause}
            """
        )
        self._run_batches(
            session,
            """
            UNWIND $rows AS row
            MERGE (p:Prespec {prespec_key: row.prespec_key})
            SET p.business_type=row.business_type,
                p.title=row.title,
                p.receipt_date=row.receipt_date,
                p.budget_amount=row.budget_amount,
                p.source_operations=row.source_operations,
                p.search_text=row.search_text,
                p.is_it=row.is_it,
                p.it_category=row.it_category,
                p.it_categories=row.it_categories,
                p.classification_basis=row.classification_basis,
                p.it_classification_version=row.it_classification_version
            """,
            rows,
        )
        queries = (
            """
            UNWIND $rows AS row
            WITH row WHERE row.order_agency_key IS NOT NULL
            MATCH (a:Agency {agency_code: row.order_agency_key})
            MATCH (p:Prespec {prespec_key: row.prespec_key})
            MERGE (a)-[:PUBLISHED_PRESPEC]->(p)
            """,
            """
            UNWIND $rows AS row
            WITH row WHERE row.demand_agency_key IS NOT NULL
            MATCH (a:Agency {agency_code: row.demand_agency_key})
            MATCH (p:Prespec {prespec_key: row.prespec_key})
            MERGE (a)-[:DEMANDED_PRESPEC]->(p)
            """,
            """
            UNWIND $rows AS row
            MATCH (p:Prespec {prespec_key: row.prespec_key})
            UNWIND row.bid_notice_numbers AS notice_number
            MATCH (b:BidNotice)
            WHERE b.bid_notice_no = notice_number
               OR b.bid_notice_no + b.bid_notice_ord = notice_number
            MERGE (p)-[:ANNOUNCED_AS]->(b)
            """,
            """
            UNWIND $rows AS row
            MATCH (p:Prespec {prespec_key: row.prespec_key})
            UNWIND row.technologies AS technology
            MERGE (t:Technology {technology_key: technology}) SET t.name=technology
            MERGE (p)-[:REQUIRES_TECH]->(t)
            """,
            """
            UNWIND $rows AS row
            MATCH (p:Prespec {prespec_key: row.prespec_key})
            OPTIONAL MATCH (p)-[old:IN_IT_DOMAIN]->(:ITDomain)
            DELETE old
            """,
            """
            UNWIND $rows AS row
            MATCH (p:Prespec {prespec_key: row.prespec_key})
            UNWIND row.it_categories AS category
            MERGE (domain:ITDomain {name: category})
            MERGE (p)-[:IN_IT_DOMAIN]->(domain)
            """,
        )
        for query in queries:
            self._run_batches(session, query, rows)
        summary.nodes["Prespec"] = len(rows)
        self.progress(f"Neo4j Prespec: {len(rows)}개")

    def _sync_embeddings(
        self,
        session: Any,
        *,
        force: bool,
        it_only: bool = False,
    ) -> int:
        conditions = ["search_text <> ''"]
        if it_only:
            conditions.append("COALESCE(is_it, FALSE)=TRUE")
        agency_scope = self._agency_column_filter("notice_agency_key", "demand_agency_key")
        if agency_scope:
            conditions.append(agency_scope)
        bid_rows = self._fetch_rows(
            "SELECT bid_key, search_text FROM procurement_graph.bid_notices "
            f"WHERE {' AND '.join(conditions)}"
        )
        if not force:
            missing = {
                record["bid_key"]
                for record in session.run(
                    "MATCH (b:BidNotice) WHERE b.search_embedding IS NULL RETURN b.bid_key AS bid_key"
                ).data()
            }
            bid_rows = [row for row in bid_rows if row["bid_key"] in missing]
        if not bid_rows:
            self.progress("Neo4j 임베딩: 새로 생성할 공고가 없습니다.")
            return 0

        embedded = 0
        embed_batch_size = max(1, settings.procurement_embedding_batch_size)
        with httpx.Client(timeout=settings.ollama_embedding_timeout_seconds) as client:
            for batch in _chunks(bid_rows, embed_batch_size):
                response = client.post(
                    f"{settings.ollama_base_url.rstrip('/')}/api/embed",
                    json={
                        "model": settings.procurement_embedding_model,
                        "input": [row["search_text"] for row in batch],
                    },
                )
                response.raise_for_status()
                embeddings = response.json().get("embeddings") or []
                if len(embeddings) != len(batch):
                    raise RuntimeError("Ollama 임베딩 응답 개수가 요청 개수와 다릅니다.")
                vector_rows: list[dict[str, Any]] = []
                for row, embedding in zip(batch, embeddings):
                    if len(embedding) != 1024:
                        raise RuntimeError(
                            f"{settings.procurement_embedding_model} 임베딩 차원이 "
                            f"1024가 아닙니다: {len(embedding)}"
                        )
                    vector_rows.append({"bid_key": row["bid_key"], "embedding": embedding})
                session.run(
                    """
                    UNWIND $rows AS row
                    MATCH (b:BidNotice {bid_key: row.bid_key})
                    SET b.search_embedding=row.embedding,
                        b.embedding_model=$model
                    """,
                    rows=vector_rows,
                    model=settings.procurement_embedding_model,
                ).consume()
                embedded += len(vector_rows)
                self.progress(f"Neo4j 임베딩: {embedded}/{len(bid_rows)}개")
        return embedded
