from __future__ import annotations

from contextlib import AbstractContextManager
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from app.config import settings


class ProcurementGraphError(RuntimeError):
    pass


def json_value(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [json_value(item) for item in value]
    isoformat = getattr(value, "iso_format", None)
    if callable(isoformat):
        return isoformat()
    isoformat = getattr(value, "isoformat", None)
    if callable(isoformat):
        return isoformat()
    return str(value)


class ProcurementGraphClient(AbstractContextManager):
    def __init__(self):
        if not settings.neo4j_password:
            raise ProcurementGraphError("NEO4J_PASSWORD가 설정되지 않았습니다.")
        try:
            from neo4j import GraphDatabase
        except ImportError as exc:
            raise ProcurementGraphError("neo4j Python 패키지가 설치되지 않았습니다.") from exc
        self._driver = GraphDatabase.driver(
            settings.neo4j_uri,
            auth=(settings.neo4j_username, settings.neo4j_password),
        )

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
        return False

    def close(self) -> None:
        self._driver.close()

    def verify_connectivity(self) -> None:
        try:
            self._driver.verify_connectivity()
        except Exception as exc:
            raise ProcurementGraphError(f"Neo4j 연결 실패: {exc}") from exc

    def run(
        self,
        query: str,
        parameters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        try:
            with self._driver.session(database=settings.neo4j_database) as session:
                result = session.run(query, parameters or {})
                return [json_value(record.data()) for record in result]
        except Exception as exc:
            raise ProcurementGraphError(str(exc)) from exc

    def scalar(
        self,
        query: str,
        parameters: dict[str, Any] | None = None,
        key: str | None = None,
    ) -> Any:
        rows = self.run(query, parameters)
        if not rows:
            return None
        if key:
            return rows[0].get(key)
        return next(iter(rows[0].values()), None)
