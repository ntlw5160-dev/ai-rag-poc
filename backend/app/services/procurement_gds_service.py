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
        business_types: list[str] | None = None,
        start_year: int | None = None,
        end_year: int | None = None,
        it_only: bool = False,
        it_categories: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        relationship_config = {
            "COMPETED_WITH": ("competition_count", "competition"),
            "COOPERATED_WITH": ("cooperation_count", "cooperation"),
        }
        if relationship_type not in relationship_config:
            raise ProcurementGdsError("지원하지 않는 GDS 관계 유형입니다.")
        weight_property, metric_prefix = relationship_config[relationship_type]
        graph_name = f"procurement_{metric_prefix}_{uuid.uuid4().hex[:10]}"
        filtered_scope = bool(
            business_types
            or start_year
            or end_year
            or it_only
            or it_categories
        )
        projected = False
        try:
            parameters = {
                "graph_name": graph_name,
                "business_types": business_types or [],
                "start_date": f"{start_year}-01-01" if start_year else "",
                "end_date": f"{end_year}-12-31" if end_year else "",
                "it_only": it_only,
                "it_categories": it_categories or [],
            }
            if filtered_scope:
                projection_rows = self.graph.run(
                    self._filtered_projection_query(relationship_type),
                    parameters,
                )
                projected = bool(projection_rows)
                weight_property = "weight"
                if not projected:
                    return []
            else:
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
                    {"graph_name": graph_name},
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

    @staticmethod
    def _filtered_projection_query(relationship_type: str) -> str:
        scope_filter = """
          AND (size($business_types) = 0 OR item.business_type IN $business_types)
          AND ($start_date = '' OR left(toString(item_date), 10) >= $start_date)
          AND ($end_date = '' OR left(toString(item_date), 10) <= $end_date)
          AND (NOT $it_only OR coalesce(item.is_it, false))
          AND (
              size($it_categories) = 0
              OR any(category IN coalesce(item.it_categories, []) WHERE category IN $it_categories)
          )
        """
        if relationship_type == "COMPETED_WITH":
            return f"""
                MATCH (source:Supplier)-[source_part:PARTICIPATED_IN]->(item:BidNotice)
                MATCH (target:Supplier)-[target_part:PARTICIPATED_IN]->(item)
                WITH source, target, source_part, target_part, item, item.notice_date AS item_date
                WHERE source.supplier_key < target.supplier_key
                {scope_filter}
                WITH source,
                     target,
                     item,
                     max(CASE
                         WHEN coalesce(source_part.is_winner, false)
                           OR source_part.participation_role = 'winner'
                         THEN 1 ELSE 0 END) AS source_won,
                     max(CASE
                         WHEN coalesce(target_part.is_winner, false)
                           OR target_part.participation_role = 'winner'
                         THEN 1 ELSE 0 END) AS target_won
                WHERE source_won <> target_won
                WITH source, target, count(DISTINCT item) AS relationship_weight
                WITH gds.graph.project(
                    $graph_name,
                    source,
                    target,
                    {{
                        relationshipType: 'COMPETED_WITH',
                        relationshipProperties: {{weight: toFloat(relationship_weight)}}
                    }},
                    {{undirectedRelationshipTypes: ['COMPETED_WITH']}}
                ) AS graph
                RETURN graph.graphName AS graphName,
                       graph.nodeCount AS nodeCount,
                       graph.relationshipCount AS relationshipCount
            """
        return f"""
            MATCH (item:Contract)-[:AWARDED_TO]->(source:Supplier)
            MATCH (item)-[:AWARDED_TO]->(target:Supplier)
            WITH source, target, item, item.contract_date AS item_date
            WHERE source.supplier_key < target.supplier_key
            {scope_filter}
            WITH source, target, count(DISTINCT item) AS relationship_weight
            WITH gds.graph.project(
                $graph_name,
                source,
                target,
                {{
                    relationshipType: 'COOPERATED_WITH',
                    relationshipProperties: {{weight: toFloat(relationship_weight)}}
                }},
                {{undirectedRelationshipTypes: ['COOPERATED_WITH']}}
            ) AS graph
            RETURN graph.graphName AS graphName,
                   graph.nodeCount AS nodeCount,
                   graph.relationshipCount AS relationshipCount
        """
