from __future__ import annotations

import importlib.util
import sys
import types
import unittest

if importlib.util.find_spec("pydantic_settings") is None:
    from pydantic import BaseModel

    settings_stub = types.ModuleType("pydantic_settings")
    settings_stub.BaseSettings = BaseModel
    settings_stub.SettingsConfigDict = dict
    sys.modules["pydantic_settings"] = settings_stub

from app.procurement_analysis_schemas import (
    ProcurementAnalysisRequest,
    ProcurementQuestionType,
)
from app.services.procurement_hybrid_search_service import (
    build_fulltext_query,
    parse_reranker_scores,
    reciprocal_rank_fusion,
)
from app.services.procurement_question_analysis_service import (
    ProcurementQuestionAnalysisService,
    classify_question,
)


class ProcurementAnalysisTests(unittest.TestCase):
    def test_classifies_five_question_types(self) -> None:
        cases = {
            "이 기관은 어떤 사업을 주로 발주하고 반복 수주업체는 어디야?": ProcurementQuestionType.AGENCY_RELATIONSHIP,
            "A업체가 AI와 클라우드로 사업영역을 확장했어?": ProcurementQuestionType.SUPPLIER_EXPANSION,
            "이 사업의 유사사업과 경쟁구도를 보여줘": ProcurementQuestionType.COMPETITION_LANDSCAPE,
            "통합유지보수 사업자와 협력 가능성을 알려줘": ProcurementQuestionType.MAINTENANCE_RELATIONSHIP,
            "관련 기관과 업체의 전체 관계 생태계를 보여줘": ProcurementQuestionType.MARKET_ECOSYSTEM,
        }
        for question, expected in cases.items():
            with self.subTest(question=question):
                self.assertEqual(
                    classify_question(question, ProcurementQuestionType.AUTO),
                    expected,
                )

    def test_explicit_question_type_takes_precedence(self) -> None:
        self.assertEqual(
            classify_question(
                "유지보수 업체를 알려줘",
                ProcurementQuestionType.AGENCY_RELATIONSHIP,
            ),
            ProcurementQuestionType.AGENCY_RELATIONSHIP,
        )

    def test_builds_safe_korean_fulltext_query(self) -> None:
        query = build_fulltext_query("AI 기반 공공조달 관계분석 시스템 (클라우드)")
        self.assertIn('"AI"', query)
        self.assertIn('"공공조달"', query)
        self.assertIn('"클라우드"', query)
        self.assertNotIn("(", query)

    def test_fuses_vector_and_lexical_rankings(self) -> None:
        vector = [
            {"bid_key": "A", "title": "A", "score": 0.9},
            {"bid_key": "B", "title": "B", "score": 0.8},
        ]
        lexical = [
            {"bid_key": "B", "title": "B", "score": 4.0},
            {"bid_key": "C", "title": "C", "score": 3.0},
        ]
        result = reciprocal_rank_fusion(vector, lexical, limit=3)
        self.assertEqual(result[0]["bid_key"], "B")
        self.assertEqual(result[0]["fusion_score"], 1.0)
        self.assertGreater(result[0]["vector_score"], 0)
        self.assertGreater(result[0]["lexical_score"], 0)

    def test_parses_reranker_json_and_normalizes_score(self) -> None:
        raw = '```json\n{"scores":[{"id":"A","score":92},{"id":"B","score":0.7}]}\n```'
        scores = parse_reranker_scores(raw, {"A", "B"})
        self.assertEqual(scores, {"A": 0.92, "B": 0.7})

    def test_ignores_unknown_reranker_candidates(self) -> None:
        raw = '{"scores":[{"id":"UNKNOWN","score":99}]}'
        self.assertEqual(parse_reranker_scores(raw, {"A"}), {})

    def test_builds_grounded_agency_analysis_response(self) -> None:
        class FakeGraph:
            call_count = 0

            def run(self, query, parameters=None):
                self.call_count += 1
                if self.call_count == 1:
                    return [
                        {
                            "agency_key": "B550928",
                            "agency_name": "국민건강보험공단",
                            "bid_key": "20230001:000",
                            "bid_notice_no": "20230001",
                            "bid_title": "AI 기반 시스템 구축",
                            "business_type": "용역",
                            "notice_date": "2023-06-01T00:00:00Z",
                            "categories": ["정보화사업"],
                            "suppliers": [{"key": "1078653160", "name": "굿모닝아이텍(주)"}],
                        }
                    ]
                return []

        service = ProcurementQuestionAnalysisService(FakeGraph())
        service.search_service.search = lambda *args, **kwargs: ([], {"warnings": []})
        response = service.analyze(
            ProcurementAnalysisRequest(
                question="국민건강보험공단의 주요 발주와 반복 수주업체를 알려줘",
                question_type=ProcurementQuestionType.AGENCY_RELATIONSHIP,
                agency_name="국민건강보험공단",
                generate_summary=False,
                use_gds=False,
            )
        )
        self.assertEqual(response.metrics["bid_count"], 1)
        self.assertEqual(response.rankings[0].name, "굿모닝아이텍(주)")
        self.assertTrue(any(node.label == "Agency" for node in response.graph_nodes))
        self.assertEqual(response.evidence[0].source_id, "20230001:000")


if __name__ == "__main__":
    unittest.main()
