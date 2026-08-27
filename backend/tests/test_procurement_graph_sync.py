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
