from __future__ import annotations

from pathlib import Path
import sys

from sqlalchemy import text


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import settings  # noqa: E402
from app.database import engine  # noqa: E402


TARGET_AGENCIES = (
    ("B550928", "국민건강보험공단"),
    ("B553991", "국립공원공단"),
    ("B410004", "대한석탄공사"),
    ("1741054", "행정안전부 국립과학수사연구원"),
    ("B551182", "건강보험심사평가원"),
)


def _postgres_rows() -> list[dict[str, object]]:
    query = text(
        """
        WITH target_agencies(agency_code, agency_name) AS (
            VALUES
                ('B550928', '국민건강보험공단'),
                ('B553991', '국립공원공단'),
                ('B410004', '대한석탄공사'),
                ('1741054', '행정안전부 국립과학수사연구원'),
                ('B551182', '건강보험심사평가원')
        ),
        target_notices AS (
            SELECT DISTINCT target.agency_code, bid.bid_key
            FROM target_agencies target
            JOIN procurement_graph.agencies agency
              ON agency.agency_code = target.agency_code
            JOIN procurement_graph.bid_notices bid
              ON bid.notice_agency_key = agency.agency_key
              OR bid.demand_agency_key = agency.agency_key
            WHERE COALESCE(bid.is_it, FALSE) = TRUE
        ),
        participant_counts AS (
            SELECT notice.agency_code,
                   COUNT(DISTINCT notice.bid_key) AS notice_count,
                   COUNT(DISTINCT notice.bid_key) FILTER (
                       WHERE participation.bid_key IS NOT NULL
                   ) AS linked_notice_count,
                   COUNT(DISTINCT participation.supplier_key) AS participant_supplier_count
            FROM target_notices notice
            LEFT JOIN procurement_graph.bid_participations participation
              ON participation.bid_key = notice.bid_key
            GROUP BY notice.agency_code
        ),
        target_contracts AS (
            SELECT DISTINCT target.agency_code, contract.contract_key
            FROM target_agencies target
            JOIN procurement_graph.agencies agency
              ON agency.agency_code = target.agency_code
            JOIN procurement_graph.contracts contract
              ON contract.contract_agency_key = agency.agency_key
            WHERE COALESCE(contract.is_it, FALSE) = TRUE
            UNION
            SELECT DISTINCT target.agency_code, contract.contract_key
            FROM target_agencies target
            JOIN procurement_graph.agencies agency
              ON agency.agency_code = target.agency_code
            JOIN procurement_graph.contract_demands demand
              ON demand.agency_key = agency.agency_key
            JOIN procurement_graph.contracts contract
              ON contract.contract_key = demand.contract_key
            WHERE COALESCE(contract.is_it, FALSE) = TRUE
            UNION
            SELECT DISTINCT notice.agency_code, contract.contract_key
            FROM target_notices notice
            JOIN procurement_graph.bid_notices bid ON bid.bid_key = notice.bid_key
            JOIN procurement_graph.contracts contract
              ON contract.bid_notice_no = bid.bid_notice_no
            WHERE COALESCE(contract.is_it, FALSE) = TRUE
        ),
        contract_counts AS (
            SELECT contract.agency_code,
                   COUNT(DISTINCT contract.contract_key) AS contract_count,
                   COUNT(DISTINCT supplier.supplier_key) AS contract_supplier_count
            FROM target_contracts contract
            LEFT JOIN procurement_graph.contract_suppliers supplier
              ON supplier.contract_key = contract.contract_key
            GROUP BY contract.agency_code
        ),
        contract_jobs AS (
            SELECT job.agency_code,
                   COUNT(*) AS job_count,
                   COUNT(*) FILTER (WHERE job.status = 'completed') AS completed_jobs,
                   COUNT(*) FILTER (WHERE job.status = 'failed') AS failed_jobs,
                   COUNT(*) FILTER (
                       WHERE job.status = 'completed' AND COALESCE(job.total_count, 0) = 0
                   ) AS empty_completed_jobs,
                   COALESCE(SUM(job.collected_count), 0) AS collected_items
            FROM procurement_graph.collection_jobs job
            WHERE job.api_name = 'contract'
              AND job.agency_code IN (
                  'B550928', 'B553991', 'B410004', '1741054', 'B551182'
              )
            GROUP BY job.agency_code
        )
        SELECT target.agency_code,
               target.agency_name,
               COALESCE(participant.notice_count, 0) AS notice_count,
               COALESCE(participant.linked_notice_count, 0) AS linked_notice_count,
               COALESCE(participant.notice_count, 0)
                   - COALESCE(participant.linked_notice_count, 0) AS missing_notice_count,
               COALESCE(participant.participant_supplier_count, 0) AS participant_supplier_count,
               COALESCE(contract.contract_count, 0) AS contract_count,
               COALESCE(contract.contract_supplier_count, 0) AS contract_supplier_count,
               COALESCE(job.job_count, 0) AS contract_job_count,
               COALESCE(job.completed_jobs, 0) AS contract_completed_jobs,
               COALESCE(job.failed_jobs, 0) AS contract_failed_jobs,
               COALESCE(job.empty_completed_jobs, 0) AS contract_empty_completed_jobs,
               COALESCE(job.collected_items, 0) AS contract_collected_items
        FROM target_agencies target
        LEFT JOIN participant_counts participant USING (agency_code)
        LEFT JOIN contract_counts contract USING (agency_code)
        LEFT JOIN contract_jobs job USING (agency_code)
        ORDER BY target.agency_code
        """
    )
    with engine.connect() as connection:
        return [dict(row) for row in connection.execute(query).mappings().all()]


def _neo4j_counts() -> dict[str, dict[str, int]]:
    if not settings.neo4j_password:
        return {}
    from neo4j import GraphDatabase

    driver = GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_username, settings.neo4j_password),
    )
    counts: dict[str, dict[str, int]] = {}
    try:
        driver.verify_connectivity()
        with driver.session(database=settings.neo4j_database) as session:
            for agency_code, _agency_name in TARGET_AGENCIES:
                notice = session.run(
                    """
                    MATCH (agency:Agency {agency_code: $agency_code})
                    OPTIONAL MATCH (agency)-[:ISSUED|DEMANDED]->(bid:BidNotice)
                    OPTIONAL MATCH (supplier:Supplier)-[:PARTICIPATED_IN]->(bid)
                    RETURN count(DISTINCT bid) AS notices,
                           count(DISTINCT supplier) AS suppliers
                    """,
                    agency_code=agency_code,
                ).single()
                contract = session.run(
                    """
                    MATCH (agency:Agency {agency_code: $agency_code})
                    OPTIONAL MATCH (agency)-[:SIGNED|DEMANDED_CONTRACT]->(contract:Contract)
                    RETURN count(DISTINCT contract) AS contracts
                    """,
                    agency_code=agency_code,
                ).single()
                counts[agency_code] = {
                    "notices": int(notice["notices"] or 0),
                    "suppliers": int(notice["suppliers"] or 0),
                    "contracts": int(contract["contracts"] or 0),
                }
    finally:
        driver.close()
    return counts


def main() -> int:
    rows = _postgres_rows()
    try:
        graph_counts = _neo4j_counts()
    except Exception as exc:
        graph_counts = {}
        print(f"Neo4j 검증 생략: {type(exc).__name__}: {exc}")

    print("\n4개 기관 계약·참여업체 연결 검증")
    for row in rows:
        code = str(row["agency_code"])
        graph = graph_counts.get(code, {})
        print(f"\n[{row['agency_name']}] {code}")
        print(
            "- PostgreSQL IT 공고: "
            f"{row['notice_count']}건 / 참여업체 연결 {row['linked_notice_count']}건 / "
            f"미연결 {row['missing_notice_count']}건 / 참여업체 {row['participant_supplier_count']}개"
        )
        print(
            "- PostgreSQL IT 계약: "
            f"{row['contract_count']}건 / 계약업체 {row['contract_supplier_count']}개"
        )
        print(
            "- 계약 API 작업: "
            f"전체 {row['contract_job_count']} / 완료 {row['contract_completed_jobs']} / "
            f"실패 {row['contract_failed_jobs']} / 0건 완료 {row['contract_empty_completed_jobs']} / "
            f"원문 항목 {row['contract_collected_items']}"
        )
        if graph:
            print(
                "- Neo4j: "
                f"IT 공고 {graph['notices']} / IT 계약 {graph['contracts']} / "
                f"참여업체 {graph['suppliers']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
