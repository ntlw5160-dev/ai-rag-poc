from __future__ import annotations

import importlib.util
from importlib.machinery import ModuleSpec
import inspect
from pathlib import Path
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

from app.services.procurement_collection_service import (  # noqa: E402
    ProcurementCollectionService,
    iter_month_periods,
)


class ProcurementCollectionTests(unittest.TestCase):
    def test_four_year_period_has_48_months(self) -> None:
        periods = iter_month_periods("2022-01", "2025-12")

        self.assertEqual(len(periods), 48)
        self.assertEqual(periods[0].start.isoformat(), "2022-01-01")
        self.assertEqual(periods[-1].end.isoformat(), "2025-12-31")

    def test_collection_job_identity_contains_agency_code(self) -> None:
        storage_source = inspect.getsource(ProcurementCollectionService.ensure_storage)
        claim_source = inspect.getsource(ProcurementCollectionService._claim_job)

        self.assertIn("agency_code, operation_name, business_type", storage_source)
        self.assertIn("agency_code, operation_name, business_type", claim_source)
        self.assertIn('"agency_code": self.agency_code', claim_source)

    def test_multi_agency_argument_parser(self) -> None:
        script_path = Path(__file__).resolve().parents[2] / "scripts" / "collect_procurement_history.py"
        spec = importlib.util.spec_from_file_location("collect_procurement_history", script_path)
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        self.assertEqual(module.parse_agency("B553991=국립공원공단"), ("B553991", "국립공원공단"))
        with self.assertRaises(Exception):
            module.parse_agency("기관코드만")

    def test_retry_empty_rechecks_only_empty_first_pages(self) -> None:
        claim_source = inspect.getsource(ProcurementCollectionService._claim_job)

        self.assertIn("retry_empty", claim_source)
        self.assertIn("page_no == 1", claim_source)
        self.assertIn('int(row["total_count"] or 0) == 0', claim_source)


if __name__ == "__main__":
    unittest.main()
