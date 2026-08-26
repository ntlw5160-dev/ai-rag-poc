from __future__ import annotations

import uuid
from typing import Any

from app.services.procurement_graph_client import ProcurementGraphClient, ProcurementGraphError


class ProcurementGdsError(RuntimeError):
    pass


class ProcurementGdsService:
    def __init__(self, graph: ProcurementGraphClient):
        self.graph = graph

    def version(self) -> str | None:
        try:
            return self.graph.scalar("RETURN gds.version() AS version", key="version")
        except ProcurementGraphError:
            return None

    def supplier_centrality(
        self,
        *,
        relationship_type: str,
        limit: int,
        supplier_name: str | None = None,
    ) -> list[dict[str, Any]]:
        relationship_config = {
            "COMPETED_WITH": ("competition_count", "competition"),
            "COOPERATED_WITH": ("cooperation_count", "cooperation"),
        }
        if relationship_type not in relationship_config:
            raise ProcurementGdsError("지원하지 않는 GDS 관계 유형입니다.")
        weight_property, metric_prefix = relationship_config[relationship_type]
        graph_name = f"procurement_{metric_prefix}_{uuid.uuid4().hex[:10]}"
        projected = False
        try:
            projection = (
                "{COMPETED_WITH: {orientation: 'UNDIRECTED', properties: 'competition_count'}}"
                if relationship_type == "COMPETED_WITH"
                else "{COOPERATED_WITH: {orientation: 'UNDIRECTED', properties: 'cooperation_count'}}"
            )
            self.graph.run(
                f"""
                CALL gds.graph.project(
                    $graph_name,
                    'Supplier',
                    {projection}
                )
                YIELD graphName, nodeCount, relationshipCount
                RETURN graphName, nodeCount, relationshipCount
                """,
                {
                    "graph_name": graph_name,
                },
            )
            projected = True
            rows = self.graph.run(
                """
                CALL gds.pageRank.stream(
                    $graph_name,
                    {relationshipWeightProperty: $weight_property, maxIterations: 20, dampingFactor: 0.85}
                )
                YIELD nodeId, score
                WITH gds.util.asNode(nodeId) AS supplier, score
                WHERE supplier.name IS NOT NULL
                  AND ($supplier_name = '' OR toLower(supplier.name) CONTAINS toLower($supplier_name))
                OPTIONAL MATCH (supplier)-[r]-(other:Supplier)
                WHERE type(r) = $relationship_type
                RETURN supplier.supplier_key AS key,
                       supplier.name AS name,
                       score,
                       count(DISTINCT other) AS counterpart_count,
                       sum(coalesce(r[$weight_property], 1)) AS relationship_count
                ORDER BY score DESC
                LIMIT $limit
                """,
                {
                    "graph_name": graph_name,
                    "weight_property": weight_property,
                    "relationship_type": relationship_type,
                    "supplier_name": supplier_name or "",
                    "limit": max(1, limit),
                },
            )
            return [
                {
                    **row,
                    "score": round(float(row.get("score") or 0.0), 8),
                    "counterpart_count": int(row.get("counterpart_count") or 0),
                    "relationship_count": int(row.get("relationship_count") or 0),
                    "algorithm": "PageRank",
                    "relationship_type": relationship_type,
                }
                for row in rows
            ]
        except ProcurementGraphError as exc:
            raise ProcurementGdsError(str(exc)) from exc
        finally:
            if projected:
                try:
                    self.graph.run(
                        "CALL gds.graph.drop($graph_name) YIELD graphName RETURN graphName",
                        {"graph_name": graph_name},
                    )
                except ProcurementGraphError:
                    pass
