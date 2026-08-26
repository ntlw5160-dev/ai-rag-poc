from __future__ import annotations

from pathlib import Path
import sys
import unittest


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
sys.path.insert(0, str(FRONTEND))

from procurement_ui import _visible_graph, relationship_graph_html  # noqa: E402


class ProcurementUiTests(unittest.TestCase):
    def test_graph_selects_connected_nodes_and_adds_interaction_controls(self) -> None:
        nodes = [
            {"id": "Agency:A", "label": "Agency", "name": "기관 A"},
            {"id": "BidNotice:B", "label": "BidNotice", "name": "AI 사업"},
            {"id": "Supplier:S", "label": "Supplier", "name": "업체 S"},
        ]
        edges = [
            {"source": "Agency:A", "target": "BidNotice:B", "relationship": "ISSUED"},
            {"source": "Supplier:S", "target": "BidNotice:B", "relationship": "PARTICIPATED_IN"},
        ]

        visible_nodes, visible_edges = _visible_graph(nodes, edges)
        rendered = relationship_graph_html(nodes, edges)

        self.assertEqual(len(visible_nodes), 3)
        self.assertEqual(len(visible_edges), 2)
        self.assertIn("zoomIn", rendered)
        self.assertIn("직접 연결 강조", rendered)
        self.assertIn("공고·사업", rendered)


if __name__ == "__main__":
    unittest.main()
