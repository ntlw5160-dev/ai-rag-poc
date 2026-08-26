from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.services.procurement_gds_service import ProcurementGdsService
from app.services.procurement_graph_client import ProcurementGraphClient


def _job_status(db: Session, table_name: str) -> dict[str, Any]:
    exists = db.scalar(text("SELECT to_regclass(:name)"), {"name": table_name})
    if exists is None:
        return {"available": False, "total": 0, "statuses": {}}
    rows = db.execute(
        text(f"SELECT status, COUNT(*) AS count, COALESCE(SUM(collected_count), 0) AS items FROM {table_name} GROUP BY status ORDER BY status")
    ).mappings()
    statuses = {
        str(row["status"]): {"jobs": int(row["count"]), "items": int(row["items"])}
        for row in rows
    }
    return {
        "available": True,
        "total": sum(item["jobs"] for item in statuses.values()),
        "statuses": statuses,
    }


def build_admin_status(db: Session) -> dict[str, Any]:
    status: dict[str, Any] = {
        "postgresql": {"status": "ok"},
        "collection": _job_status(db, "procurement_graph.collection_jobs"),
        "enrichment": _job_status(db, "procurement_graph.enrichment_jobs"),
        "neo4j": {"status": "unavailable", "counts": {}, "indexes": []},
        "chroma": {"status": "disabled" if not settings.chroma_enabled else "unavailable"},
        "models": {
            "analysis": settings.ollama_model,
            "embedding": settings.procurement_embedding_model,
            "reranker": settings.procurement_reranker_model,
            "reranker_enabled": settings.procurement_reranker_enabled,
            "reranker_base_url": settings.procurement_reranker_base_url,
        },
    }
    try:
        with ProcurementGraphClient() as graph:
            graph.verify_connectivity()
            counts = graph.run(
                """
                CALL () { MATCH (n) RETURN count(n) AS nodes }
                CALL () { MATCH ()-[r]->() RETURN count(r) AS relationships }
                CALL () { MATCH (b:BidNotice) RETURN count(b) AS bid_notices,
                           count(CASE WHEN b.search_embedding IS NOT NULL THEN 1 END) AS embedded,
                           count(CASE WHEN coalesce(b.is_it, false) THEN 1 END) AS it_bid_notices }
                CALL () { MATCH (d:ITDomain) RETURN count(d) AS it_domains }
                RETURN nodes, relationships, bid_notices, embedded, it_bid_notices, it_domains
                """
            )
            indexes = graph.run(
                """
                SHOW INDEXES YIELD name, type, state, populationPercent, labelsOrTypes, properties
                WHERE type IN ['VECTOR', 'FULLTEXT']
                RETURN name, type, state, populationPercent, labelsOrTypes, properties
                ORDER BY type, name
                """
            )
            gds_version = ProcurementGdsService(graph).version()
            status["neo4j"] = {
                "status": "ok",
                "counts": counts[0] if counts else {},
                "indexes": indexes,
                "gds_version": gds_version,
                "gds_status": "ok" if gds_version else "unavailable",
            }
    except Exception as exc:
        status["neo4j"]["error"] = str(exc)

    if settings.chroma_enabled and settings.chroma_mode.lower() != "local":
        url = f"http://{settings.chroma_host}:{settings.chroma_port}/api/v2/heartbeat"
        try:
            response = httpx.get(url, timeout=settings.chroma_http_timeout_seconds)
            response.raise_for_status()
            status["chroma"] = {"status": "ok", "host": settings.chroma_host, "port": settings.chroma_port}
        except Exception as exc:
            status["chroma"] = {"status": "unavailable", "error": str(exc)}
    elif settings.chroma_enabled:
        status["chroma"] = {"status": "local", "path": settings.chroma_persist_dir}
    if settings.procurement_reranker_enabled:
        try:
            response = httpx.get(
                f"{settings.procurement_reranker_base_url.rstrip('/')}/health",
                timeout=5,
            )
            response.raise_for_status()
            status["reranker"] = response.json()
        except Exception as exc:
            status["reranker"] = {"status": "unavailable", "error": str(exc)}
    else:
        status["reranker"] = {"status": "disabled"}
    return status
