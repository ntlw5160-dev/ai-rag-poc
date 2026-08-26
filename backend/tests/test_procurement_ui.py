from __future__ import annotations

from pathlib import Path
import sys
import unittest


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
sys.path.insert(0, str(FRONTEND))

from procurement_ui import _visible_graph, filter_relationship_graph, relationship_graph_html  # noqa: E402


class ProcurementUiTests(unittest.TestCase):
    def test_graph_selects_connected_nodes_and_adds_interaction_controls(self) -> None:
        nodes = [
            {"id": "Agency:A", "label": "Agency", "name": "기관 A"},
            {"id": "BidNotice:B", "label": "BidNotice", "name": "AI 사업"},
            {"id": "Supplier:S", "label": "Supplier", "name": "업체 S"},
            {"id": "BusinessType:T", "label": "BusinessType", "name": "용역"},
            {"id": "Category:C", "label": "Category", "name": "운영위탁서비스"},
        ]
        edges = [
            {"source": "Agency:A", "target": "BidNotice:B", "relationship": "ISSUED"},
            {"source": "Supplier:S", "target": "BidNotice:B", "relationship": "PARTICIPATED_IN"},
            {"source": "BidNotice:B", "target": "BusinessType:T", "relationship": "IN_BUSINESS_TYPE"},
            {"source": "BidNotice:B", "target": "Category:C", "relationship": "IN_CATEGORY"},
        ]

        visible_nodes, visible_edges = _visible_graph(nodes, edges)
        rendered = relationship_graph_html(nodes, edges)

        self.assertEqual(len(visible_nodes), 4)
        self.assertEqual(len(visible_edges), 3)
        self.assertFalse(any(node["label"] == "Category" for node in visible_nodes))
        self.assertIn("zoomIn", rendered)
        self.assertIn("직접 연결 강조", rendered)
        self.assertIn("공고·사업", rendered)
        self.assertIn("업무구분", rendered)
        self.assertNotIn("운영위탁서비스", rendered)

    def test_supplier_filter_keeps_every_related_project(self) -> None:
        nodes = [
            {"id": "Agency:A", "label": "Agency", "name": "기관 A"},
            {"id": "Supplier:S", "label": "Supplier", "name": "인지테크"},
            {"id": "BusinessType:물품", "label": "BusinessType", "name": "물품"},
        ]
        edges = []
        for index in range(9):
            bid_id = f"BidNotice:{index}"
            nodes.append(
                {
                    "id": bid_id,
                    "label": "BidNotice",
                    "name": f"물품 사업 {index}",
                    "properties": {"business_type": "물품"},
                }
            )
            edges.extend(
                [
                    {"source": "Agency:A", "target": bid_id, "relationship": "ISSUED"},
                    {"source": bid_id, "target": "Supplier:S", "relationship": "AWARDED_TO"},
                    {"source": bid_id, "target": "BusinessType:물품", "relationship": "IN_BUSINESS_TYPE"},
                ]
            )

        filtered_nodes, filtered_edges = filter_relationship_graph(
            nodes,
            edges,
            business_type="물품",
            supplier_id="Supplier:S",
        )

        self.assertEqual(sum(node["label"] == "BidNotice" for node in filtered_nodes), 9)
        self.assertEqual(sum(edge["relationship"] == "AWARDED_TO" for edge in filtered_edges), 9)


if __name__ == "__main__":
    unittest.main()
