from __future__ import annotations

import importlib.util
from importlib.machinery import ModuleSpec
import sys
import types
import unittest

if importlib.util.find_spec("httpx") is None:
    sys.modules["httpx"] = types.ModuleType("httpx")
if importlib.util.find_spec("sqlalchemy") is None:
    sqlalchemy_stub = types.ModuleType("sqlalchemy")
    sqlalchemy_stub.text = lambda value: value
    sys.modules["sqlalchemy"] = sqlalchemy_stub
    sqlalchemy_engine_stub = types.ModuleType("sqlalchemy.engine")
    sqlalchemy_engine_stub.Connection = object
    sys.modules["sqlalchemy.engine"] = sqlalchemy_engine_stub
    database_stub = types.ModuleType("app.database")
    database_stub.engine = None
    sys.modules["app.database"] = database_stub
if importlib.util.find_spec("pydantic_settings") is None:
    from pydantic import BaseModel

    settings_stub = types.ModuleType("pydantic_settings")
    settings_stub.__spec__ = ModuleSpec("pydantic_settings", loader=None)
    settings_stub.BaseSettings = BaseModel
    settings_stub.SettingsConfigDict = dict
    sys.modules["pydantic_settings"] = settings_stub

from app.services.procurement_graph_sync_service import ProcurementGraphSyncService
from app.services import procurement_enrichment_service as enrichment_module
from app.services.procurement_enrichment_service import ProcurementEnrichmentService
from app.services.procurement_tracked_supplier_service import ProcurementTrackedSupplierService
from app.config import settings


class _Result:
    def __init__(self, records: list[dict] | None = None) -> None:
        self.records = records or []

    def __iter__(self):
        return iter(self.records)

    def single(self):
        return self.records[0] if self.records else None

    def consume(self):
        return None


class _Session:
    def __init__(
        self,
        delete_counts: list[int] | None = None,
        update_counts: list[int] | None = None,
    ) -> None:
        self.delete_counts = list(delete_counts or [])
        self.update_counts = list(update_counts or [])
        self.calls: list[tuple[str, dict]] = []

    def run(self, cypher: str, **parameters):
        self.calls.append((cypher, parameters))
        if "DELETE r" in cypher:
            deleted = self.delete_counts.pop(0)
            return _Result([{"deleted": deleted}])
        if "RETURN count(*) AS updated" in cypher:
            updated = self.update_counts.pop(0)
            return _Result([{"updated": updated}])
        return _Result()


class _CompetitionSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def run(self, cypher: str, **parameters):
        self.calls.append((cypher, parameters))
        if "RETURN supplier.supplier_key AS supplier_key" in cypher:
            return _Result(
                [
                    {
                        "supplier_key": "FALSE_POSITIVE",
                        "is_winner": False,
                        "notice_date": "2025-01-01",
                    },
                    {
                        "supplier_key": "PARTICIPANT",
                        "is_winner": False,
                        "notice_date": "2025-01-01",
                    },
                ]
            )
        if "RESULTED_IN" in cypher:
            return _Result([{"supplier_key": "ACTUAL_WINNER"}])
        return _Result()


class ProcurementGraphSyncTests(unittest.TestCase):
    def test_builds_six_tracked_targets_from_existing_environment_values(self) -> None:
        original_business_no = settings.procurement_our_company_bizno
        original_names = settings.procurement_tracked_supplier_names
        settings.procurement_our_company_bizno = "107-86-53160"
        settings.procurement_tracked_supplier_names = (
            "굿모닝아이텍(주),나무기술,타임게이트,오픈베이스,"
            "(주)글로벌텔레콤,씨엠티정보통신(주)"
        )
        try:
            targets = ProcurementTrackedSupplierService.configured_targets()
        finally:
            settings.procurement_our_company_bizno = original_business_no
            settings.procurement_tracked_supplier_names = original_names

        self.assertEqual(len(targets), 6)
        self.assertEqual(targets[0].business_no, "1078653160")
        self.assertTrue(targets[0].is_our_company)
        self.assertEqual(targets[0].search_name, "굿모닝아이텍")
        self.assertEqual(targets[4].search_name, "글로벌텔레콤")

    def test_participant_targets_are_it_only_and_scoped_to_four_agencies(self) -> None:
        class MappingResult:
            def mappings(self):
                return self

            def all(self):
                return []

        class Connection:
            def __init__(self) -> None:
                self.query = ""
                self.parameters: dict = {}

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, query, parameters):
                self.query = str(query)
                self.parameters = parameters
                return MappingResult()

        class Engine:
            def __init__(self) -> None:
                self.connection = Connection()

            def connect(self):
                return self.connection

        fake_engine = Engine()
        original_engine = enrichment_module.engine
        enrichment_module.engine = fake_engine
        try:
            ProcurementEnrichmentService._bid_targets(
                None,
                it_only=True,
                agency_codes=["B550928", "B553991", "B410004", "1741054"],
            )
            self.assertIn("COALESCE(is_it, FALSE)=TRUE", fake_engine.connection.query)
            self.assertIn("notice_agency_key = ANY(:agency_codes)", fake_engine.connection.query)
            self.assertIn("demand_agency_key = ANY(:agency_codes)", fake_engine.connection.query)
            self.assertEqual(
                fake_engine.connection.parameters["agency_codes"],
                ["1741054", "B410004", "B550928", "B553991"],
            )

            ProcurementEnrichmentService._bid_targets(
                None,
                it_only=True,
                agency_codes=["B550928"],
                missing_participants_only=True,
            )
            self.assertIn("NOT EXISTS", fake_engine.connection.query)
            self.assertIn("procurement_graph.bid_participations", fake_engine.connection.query)
        finally:
            enrichment_module.engine = original_engine

    def test_it_only_bid_sync_is_scoped_to_target_agencies(self) -> None:
        service = ProcurementGraphSyncService(batch_size=100)
        service._sync_agency_codes = ("B550928", "B553991")
        captured: list[str] = []
        service._fetch_rows = lambda query: captured.append(query) or []

        service._sync_bid_notices(_Session(), types.SimpleNamespace(nodes={}, relationships={}), it_only=True)

        self.assertIn("COALESCE(is_it, FALSE)=TRUE", captured[0])
        self.assertIn("notice_agency_key IN ('B550928', 'B553991')", captured[0])
        self.assertIn("demand_agency_key IN ('B550928', 'B553991')", captured[0])
        self.assertIn("procurement_graph.tracked_suppliers", captured[0])
        self.assertIn("tracked_participation.bid_key=b.bid_key", captured[0])

    def test_it_only_supplier_sync_force_includes_tracked_suppliers(self) -> None:
        service = ProcurementGraphSyncService(batch_size=100)
        service._sync_agency_codes = ("B550928",)
        captured: list[str] = []
        service._fetch_rows = lambda query: captured.append(query) or []

        service._sync_suppliers(
            _Session(),
            types.SimpleNamespace(nodes={}, relationships={}),
            it_only=True,
        )

        supplier_query = captured[0]
        self.assertIn("OR EXISTS (SELECT 1 FROM procurement_graph.tracked_suppliers", supplier_query)
        self.assertIn("AS is_tracked", supplier_query)
        self.assertIn("AS is_our_company", supplier_query)

    def test_it_only_contract_sync_includes_repeat_winners_external_contracts(self) -> None:
        service = ProcurementGraphSyncService(batch_size=100)
        service._sync_agency_codes = ("B550928", "B553991")
        captured: list[str] = []
        service._fetch_rows = lambda query: captured.append(query) or []

        service._sync_contracts(
            _Session(),
            types.SimpleNamespace(nodes={}, relationships={}),
            it_only=True,
        )

        contract_query = captured[0]
        self.assertIn("external_supplier.contract_key=c.contract_key", contract_query)
        self.assertIn("HAVING COUNT(DISTINCT target_contract.contract_key) > 1", contract_query)
        self.assertIn("target_contract.contract_agency_key IN ('B550928', 'B553991')", contract_query)

    def test_it_only_agency_sync_includes_repeat_winners_external_agencies(self) -> None:
        service = ProcurementGraphSyncService(batch_size=100)
        service._sync_agency_codes = ("B550928", "B553991")
        captured: list[str] = []
        service._fetch_rows = lambda query: captured.append(query) or []

        service._sync_agencies(
            _Session(),
            types.SimpleNamespace(nodes={}, relationships={}),
            it_only=True,
        )

        agency_query = captured[0]
        self.assertIn("a.agency_key IN ('B550928', 'B553991')", agency_query)
        self.assertIn("procurement_graph.contracts external_contract", agency_query)
        self.assertIn(
            "external_contract.contract_agency_key=a.agency_key",
            agency_query,
        )
        self.assertIn(
            "external_demand.agency_key=a.agency_key",
            agency_query,
        )
        self.assertIn(
            "external_supplier.contract_key=external_contract.contract_key",
            agency_query,
        )
        self.assertIn(
            "HAVING COUNT(DISTINCT target_contract.contract_key) > 1",
            agency_query,
        )

    def test_procurement_rebuild_deletes_in_small_batches(self) -> None:
        class DeleteSession:
            def __init__(self) -> None:
                self.relationship_counts = [100, 20, 0]
                self.node_counts = [100, 20, 0]
                self.limits: list[int] = []
                self.cyphers: list[str] = []

            def run(self, cypher: str, **parameters):
                self.limits.append(parameters["limit"])
                self.cyphers.append(cypher)
                counts = (
                    self.relationship_counts
                    if "DELETE r" in cypher
                    else self.node_counts
                )
                return _Result([{"deleted": counts.pop(0)}])

        messages: list[str] = []
        session = DeleteSession()
        service = ProcurementGraphSyncService(progress=messages.append, batch_size=500)

        service._delete_procurement_graph(session)

        self.assertEqual(session.limits, [1000, 1000, 1000, 100, 100, 100])
        self.assertIn("120개", messages[-1])
        self.assertTrue(all("n:Document" not in cypher for cypher in session.cyphers))
        self.assertTrue(all("n:Chunk" not in cypher for cypher in session.cyphers))
        self.assertTrue(all("n:Project" not in cypher for cypher in session.cyphers))

    def test_deletes_supplier_relationships_in_small_transactions(self) -> None:
        session = _Session(delete_counts=[100, 100, 25])
        messages: list[str] = []
        service = ProcurementGraphSyncService(progress=messages.append, batch_size=100)

        service._delete_supplier_relationships(session, "COMPETED_WITH")

        self.assertEqual(len(session.calls), 3)
        self.assertTrue(all(call[1]["limit"] == 100 for call in session.calls))
        self.assertIn("225개", messages[-1])

    def test_rejects_unknown_relationship_type(self) -> None:
        service = ProcurementGraphSyncService()

        with self.assertRaises(ValueError):
            service._delete_supplier_relationships(_Session(), "UNKNOWN")

    def test_normalizes_legacy_winner_flags_in_small_transactions(self) -> None:
        session = _Session(update_counts=[100, 12])
        messages: list[str] = []
        service = ProcurementGraphSyncService(progress=messages.append, batch_size=100)

        service._normalize_participation_winner_flags(session)

        self.assertEqual(len(session.calls), 2)
        self.assertTrue(all(call[1]["limit"] == 100 for call in session.calls))
        self.assertIn("112개", messages[-1])

    def test_runs_pair_expansion_one_source_at_a_time_by_default(self) -> None:
        session = _Session()
        messages: list[str] = []
        service = ProcurementGraphSyncService(progress=messages.append, batch_size=100)

        service._run_relationship_batches(
            session,
            "UNWIND $rows AS row RETURN row",
            ["B1", "B2", "B3"],
            label="경쟁관계",
        )

        self.assertEqual(len(session.calls), 3)
        self.assertEqual(
            [call[1]["rows"] for call in session.calls],
            [
                [{"entity_key": "B1"}],
                [{"entity_key": "B2"}],
                [{"entity_key": "B3"}],
            ],
        )
        self.assertEqual(messages[-1], "Neo4j 경쟁관계: 3/3개 기준 처리")

    def test_builds_only_winner_to_participant_competition_pairs(self) -> None:
        rows = list(
            ProcurementGraphSyncService._competition_pair_rows(
                {"W1", "W2"},
                {"P1", "P2"},
                "2025-01-01",
            )
        )

        self.assertEqual(len(rows), 4)
        self.assertEqual(
            {(row["left_key"], row["right_key"]) for row in rows},
            {("P1", "W1"), ("P2", "W1"), ("P1", "W2"), ("P2", "W2")},
        )

    def test_streams_competition_pairs_in_database_batches(self) -> None:
        session = _Session()
        service = ProcurementGraphSyncService(batch_size=2)

        processed = service._run_row_stream_batches(
            session,
            "UNWIND $rows AS row RETURN row",
            ({"value": value} for value in range(5)),
        )

        self.assertEqual(processed, 5)
        self.assertEqual([len(call[1]["rows"]) for call in session.calls], [2, 2, 1])

    def test_competition_ignores_legacy_is_winner_flag(self) -> None:
        session = _CompetitionSession()
        service = ProcurementGraphSyncService(batch_size=100)

        service._rebuild_competition_relationships(session, ["B1"])

        participant_query = next(
            cypher
            for cypher, _parameters in session.calls
            if "RETURN supplier.supplier_key AS supplier_key" in cypher
        )
        merge_rows = next(
            parameters["rows"]
            for cypher, parameters in session.calls
            if "MERGE (left)-[r:COMPETED_WITH]->(right)" in cypher
        )
        self.assertNotIn("participation.is_winner", participant_query)
        self.assertEqual(
            {(row["left_key"], row["right_key"]) for row in merge_rows},
            {
                ("ACTUAL_WINNER", "FALSE_POSITIVE"),
                ("ACTUAL_WINNER", "PARTICIPANT"),
            },
        )


if __name__ == "__main__":
    unittest.main()
