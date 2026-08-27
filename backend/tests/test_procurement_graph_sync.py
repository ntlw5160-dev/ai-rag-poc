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
    def __init__(self, delete_counts: list[int] | None = None) -> None:
        self.delete_counts = list(delete_counts or [])
        self.calls: list[tuple[str, dict]] = []

    def run(self, cypher: str, **parameters):
        self.calls.append((cypher, parameters))
        if "DELETE r" in cypher:
            deleted = self.delete_counts.pop(0)
            return _Result([{"deleted": deleted}])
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


if __name__ == "__main__":
    unittest.main()
