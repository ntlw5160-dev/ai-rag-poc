from __future__ import annotations

import importlib.util
import inspect
import sys
import types
import unittest
from unittest.mock import patch

if importlib.util.find_spec("pydantic_settings") is None:
    from pydantic import BaseModel

    settings_stub = types.ModuleType("pydantic_settings")
    settings_stub.BaseSettings = BaseModel
    settings_stub.SettingsConfigDict = dict
    sys.modules["pydantic_settings"] = settings_stub

from app.procurement_analysis_schemas import (
    ProcurementAnalysisBulkDeleteRequest,
    ProcurementAnalysisRequest,
    ProcurementQuestionType,
)
from app.services.procurement_hybrid_search_service import (
    ProcurementHybridSearchService,
    build_fulltext_query,
    parse_reranker_scores,
    reciprocal_rank_fusion,
)
from app.services.procurement_gds_service import ProcurementGdsService
from app.services.procurement_question_analysis_service import (
    ProcurementAnalysisError,
    ProcurementQuestionAnalysisService,
    ResultBuilder,
    _augment_graph_view,
    classify_question,
    explicit_top_k,
    graph_view_mode,
    requested_bid_notice_no,
    requested_subject_name,
    requested_top_k,
    requested_year_range,
    requests_other_agency_scope,
)


class ProcurementAnalysisTests(unittest.TestCase):
    def test_graph_view_mode_distinguishes_common_timeline_and_domain_questions(self) -> None:
        self.assertEqual(
            graph_view_mode(
                "국민건강보험공단과 건강보험심사평가원의 공통 업체를 찾아줘",
                ProcurementQuestionType.AGENCY_RELATIONSHIP,
                ["국민건강보험공단", "건강보험심사평가원"],
            ),
            "common_supplier",
        )
        self.assertEqual(
            graph_view_mode(
                "인지테크의 연도별 사업영역 확장을 보여줘",
                ProcurementQuestionType.SUPPLIER_EXPANSION,
                [],
            ),
            "supplier_timeline",
        )
        self.assertEqual(
            graph_view_mode(
                "IT 분야별 반복 수주 관계와 여러 분야 업체를 보여줘",
                ProcurementQuestionType.AGENCY_RELATIONSHIP,
                ["기관 A", "기관 B"],
            ),
            "business_domain_pattern",
        )
        self.assertEqual(
            graph_view_mode(
                "건강보험심사평가원의 IT 사업을 기관별로 분석해줘",
                ProcurementQuestionType.AGENCY_RELATIONSHIP,
                ["건강보험심사평가원"],
            ),
            "procurement_path",
        )

    def test_graph_view_augmentation_adds_summary_and_year_relationships(self) -> None:
        builder = ResultBuilder()
        agency = builder.node("Agency", "A", "기관 A")
        contract = builder.node(
            "Contract",
            "C",
            "데이터 사업",
            contract_date="2025-05-01",
        )
        supplier = builder.node("Supplier", "S", "업체 S")
        domain = builder.node("ITDomain", "데이터", "데이터")
        builder.edge(agency, contract, "SIGNED_OR_DEMANDED")
        builder.edge(contract, supplier, "AWARDED_TO")
        builder.edge(contract, domain, "IN_IT_DOMAIN")

        _augment_graph_view(builder, "supplier_timeline")

        relationships = {edge["relationship"] for edge in builder.edges.values()}
        self.assertIn("SUPPLIED_AGENCY", relationships)
        self.assertIn("OPERATES_IN_DOMAIN", relationships)
        self.assertIn("ACTIVE_IN_YEAR", relationships)
        self.assertIn("IN_YEAR", relationships)
        self.assertIn("Year:2025", builder.nodes)

    def test_bulk_delete_request_deduplicates_ids(self) -> None:
        payload = ProcurementAnalysisBulkDeleteRequest(
            analysis_run_ids=[7, 7, 8, 9, 8]
        )
        self.assertEqual(payload.analysis_run_ids, [7, 8, 9])

    def test_extracts_explicit_bid_notice_number(self) -> None:
        self.assertEqual(
            requested_bid_notice_no("공고번호 20221000594 사업의 낙찰업체는?"),
            "20221000594",
        )
        self.assertEqual(
            requested_bid_notice_no("입찰 공고 번호: R25BK00123456-000"),
            "R25BK00123456-000",
        )
        self.assertIsNone(requested_bid_notice_no("2022년 공고의 낙찰업체는?"))

    def test_exact_bid_lookup_only_adds_actual_contract_winner(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                self.assert_parameters = parameters
                return [
                    {
                        "bid_key": "B-1",
                        "bid_notice_no": "20221000594",
                        "bid_notice_ord": "00",
                        "bid_title": "2022년 정보시스템 통합유지관리",
                        "business_type": "용역",
                        "is_it": True,
                        "it_categories": ["유지보수"],
                        "notice_date": "2022-10-01",
                        "agencies": [{"key": "A-1", "name": "대한석탄공사"}],
                        "contract_key": "C-1",
                        "contract_title": "정보시스템 통합유지관리 계약",
                        "contract_date": "2022-12-01",
                        "contract_amount": 100,
                        "contract_winners": [
                            {"key": "W-1", "name": "(주)한국정보기술단"},
                            {"key": "P-1", "name": "계약 연결 오염업체"},
                        ],
                        "direct_winners": [{"key": "W-1", "name": "(주)한국정보기술단"}],
                    }
                ]

        graph = FakeGraph()
        service = ProcurementQuestionAnalysisService(graph)
        service.search_service.search = lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("공고번호 직접 조회에서 유사검색을 호출하면 안 됩니다.")
        )
        service.gds_service.supplier_centrality = lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("공고번호 직접 조회에서 GDS를 호출하면 안 됩니다.")
        )
        response = service.analyze(
            ProcurementAnalysisRequest(
                question="공고번호 20221000594 사업의 낙찰업체는?",
                it_only=True,
                generate_summary=False,
                use_gds=True,
            )
        )

        supplier_names = {
            node.name for node in response.graph_nodes if node.label == "Supplier"
        }
        self.assertEqual(supplier_names, {"(주)한국정보기술단"})
        self.assertEqual([item.name for item in response.rankings], ["(주)한국정보기술단"])
        self.assertEqual(response.metrics["bid_notice_no"], "20221000594")
        self.assertTrue(response.metrics["exact_bid_lookup"])
        self.assertEqual(response.similar_bids, [])
        self.assertEqual(response.business_type_results, {})
        self.assertEqual(response.search_metadata["search_mode"], "exact_bid_notice")

    def test_honors_top_n_written_in_question(self) -> None:
        self.assertEqual(requested_top_k("업체는 Top5까지만 보여줘", 10), 5)
        self.assertEqual(requested_top_k("상위 7개 업체", 10), 7)
        self.assertEqual(requested_top_k("주요 업체를 보여줘", 10), 10)
        self.assertEqual(explicit_top_k("수주업체 Top3만 보여줘"), 3)
        self.assertIsNone(explicit_top_k("실제 수주업체를 보여줘"))
        self.assertFalse(requests_other_agency_scope("수주 건수 상위 5개 업체를 선정해줘"))
        self.assertTrue(requests_other_agency_scope("각 업체가 새롭게 거래한 기관도 보여줘"))

    def test_similar_business_graph_excludes_bid_only_participants(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                return [
                    {
                        "bid_key": "B1",
                        "bid_title": "AI 구축",
                        "business_type": "용역",
                        "is_it": True,
                        "it_categories": ["AI"],
                        "agencies": [],
                        "suppliers": [
                            {"key": "P1", "name": "투찰전용업체", "winner": False},
                            {"key": "W1", "name": "수주업체1", "winner": False},
                        ],
                        "winners": [{"key": "W1", "name": "수주업체1"}],
                        "categories": [],
                        "technologies": [],
                    },
                    {
                        "bid_key": "B2",
                        "bid_title": "클라우드 구축",
                        "business_type": "용역",
                        "is_it": True,
                        "it_categories": ["클라우드"],
                        "agencies": [],
                        "suppliers": [
                            {"key": "P2", "name": "다른투찰업체", "winner": False},
                        ],
                        "winners": [{"key": "W2", "name": "수주업체2"}],
                        "categories": [],
                        "technologies": [],
                    },
                ]

        builder = ResultBuilder()
        service = ProcurementQuestionAnalysisService(FakeGraph())
        service._similar_business_network(
            builder,
            ProcurementAnalysisRequest(question="유사사업 수주업체를 모두 보여줘"),
            [
                {"bid_key": "B1", "business_type": "용역"},
                {"bid_key": "B2", "business_type": "용역"},
            ],
        )

        supplier_ids = {
            node_id
            for node_id, node in builder.nodes.items()
            if node["label"] == "Supplier"
        }
        self.assertEqual(supplier_ids, {"Supplier:W1", "Supplier:W2"})
        self.assertNotIn("Supplier:P1", builder.nodes)
        self.assertNotIn("Supplier:P2", builder.nodes)
        self.assertEqual(
            {item["name"] for item in builder.rankings},
            {"수주업체1", "수주업체2"},
        )
        self.assertTrue(
            all(item["metrics"]["win_count"] > 0 for item in builder.rankings)
        )
        self.assertEqual(
            {
                item["name"]
                for item in builder.metrics["bidder_only_rankings"]
            },
            {"투찰전용업체", "다른투찰업체"},
        )
        self.assertTrue(
            all(
                item["metrics"]["win_count"] == 0
                for item in builder.metrics["bidder_only_rankings"]
            )
        )
        self.assertTrue(
            all(
                edge["relationship"] != "PARTICIPATED_IN"
                for edge in builder.edges.values()
            )
        )

    def test_similar_business_graph_honors_explicit_top_three_winners(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                return [
                    {
                        "bid_key": f"B{index}",
                        "bid_title": f"사업 {index}",
                        "business_type": "용역",
                        "is_it": True,
                        "it_categories": ["AI"],
                        "agencies": [],
                        "suppliers": [],
                        "winners": winners,
                        "categories": [],
                        "technologies": [],
                    }
                    for index, winners in enumerate(
                        (
                            [{"key": "W1", "name": "수주업체1"}],
                            [
                                {"key": "W1", "name": "수주업체1"},
                                {"key": "W2", "name": "수주업체2"},
                            ],
                            [{"key": "W3", "name": "수주업체3"}],
                            [{"key": "W4", "name": "수주업체4"}],
                        ),
                        start=1,
                    )
                ]

        builder = ResultBuilder()
        service = ProcurementQuestionAnalysisService(FakeGraph())
        service._similar_business_network(
            builder,
            ProcurementAnalysisRequest(question="수주업체 Top3만 보여줘"),
            [
                {"bid_key": f"B{index}", "business_type": "용역"}
                for index in range(1, 5)
            ],
        )

        supplier_ids = {
            node_id
            for node_id, node in builder.nodes.items()
            if node["label"] == "Supplier"
        }
        self.assertEqual(
            supplier_ids,
            {"Supplier:W1", "Supplier:W2", "Supplier:W3"},
        )

    def test_agency_graph_honors_explicit_top_three_awardees(self) -> None:
        class FakeGraph:
            call_count = 0

            def run(self, query, parameters=None):
                self.call_count += 1
                if self.call_count > 1:
                    return []
                winners = ("W1", "W1", "W2", "W3", "W4")
                return [
                    {
                        "agency_key": "A1",
                        "agency_name": "분석기관",
                        "bid_key": f"B{index}",
                        "bid_title": f"사업 {index}",
                        "business_type": "용역",
                        "is_it": True,
                        "it_categories": ["AI"],
                        "notice_date": f"2025-01-{index:02d}",
                        "categories": [],
                        "suppliers": [{"key": key, "name": f"수주업체{key[1:]}"}],
                    }
                    for index, key in enumerate(winners, start=1)
                ]

        builder = ResultBuilder()
        service = ProcurementQuestionAnalysisService(FakeGraph())
        service._agency_relationship(
            builder,
            ProcurementAnalysisRequest(question="반복 수주업체 Top3만 보여줘"),
            "분석기관",
        )

        supplier_ids = {
            node_id
            for node_id, node in builder.nodes.items()
            if node["label"] == "Supplier"
        }
        self.assertEqual(
            supplier_ids,
            {"Supplier:W1", "Supplier:W2", "Supplier:W3"},
        )

    def test_agency_graph_prefers_direct_bid_winner_over_contract_links(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                return [
                    {
                        "agency_key": "A1",
                        "agency_name": "건강보험심사평가원",
                        "bid_key": "20230334713:000",
                        "bid_title": "2023-2025년 정보통신시스템 유지관리 용역",
                        "business_type": "용역",
                        "is_it": True,
                        "it_categories": ["유지보수"],
                        "notice_date": "2023-03-22",
                        "categories": [],
                        "awards": [
                            {"key": "NDS", "name": "(주)엔디에스", "contract_key": "C1"},
                            {"key": "M1", "name": "주식회사 엠티데이타", "contract_key": "C1"},
                            {"key": "M2", "name": "(주)지에프티", "contract_key": "C1"},
                            {"key": "M3", "name": "주식회사 태진티엔에스", "contract_key": "C1"},
                        ],
                        "direct_awards": [
                            {"key": "NDS", "name": "(주)엔디에스", "contract_key": "C1"}
                        ],
                    }
                ]

        builder = ResultBuilder()
        ProcurementQuestionAnalysisService(FakeGraph())._agency_relationship(
            builder,
            ProcurementAnalysisRequest(question="기관 수주업체를 보여줘"),
            "건강보험심사평가원",
        )

        supplier_names = {
            node["name"]
            for node in builder.nodes.values()
            if node.get("label") == "Supplier"
        }
        self.assertEqual(supplier_names, {"(주)엔디에스"})

    def test_extracts_explicit_subject_and_period_from_question(self) -> None:
        question = (
            "국립과학수사연구원은 2023년부터 2025년까지 어떤 분야의 사업을 "
            "주로 발주했고, 어떤 업체들이 반복해서 수주했어?"
        )
        self.assertEqual(requested_subject_name(question), "국립과학수사연구원")
        self.assertEqual(requested_year_range(question), (2023, 2025))
        self.assertEqual(requested_year_range("2023~2025년 사업"), (2023, 2025))
        self.assertEqual(
            requested_year_range("국민건강보험공단의 2025년 반복 수주업체를 보여줘"),
            (2025, 2025),
        )
        self.assertEqual(requested_year_range("2025년도 IT 사업"), (2025, 2025))

    def test_does_not_infer_subject_without_explicit_time_scope(self) -> None:
        self.assertIsNone(requested_subject_name("해당 업체들이 다른 기관에서 수행한 사업도 보여줘"))
        self.assertIsNone(requested_year_range("최근 몇 년간 수행한 사업을 보여줘"))

    def test_question_scope_overrides_default_agency_and_period(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                if "RETURN entity.name AS matched_name" in query:
                    return [{"matched_name": "행정안전부 국립과학수사연구원"}]
                return []

        searched_periods: list[tuple[int, int]] = []
        service = ProcurementQuestionAnalysisService(FakeGraph())

        def fake_search(*args, **kwargs):
            searched_periods.append((kwargs["start_year"], kwargs["end_year"]))
            return [], {"warnings": []}

        service.search_service.search = fake_search
        response = service.analyze(
            ProcurementAnalysisRequest(
                question=(
                    "국립과학수사연구원은 2023년부터 2025년까지 어떤 분야의 사업을 "
                    "주로 발주했고, 어떤 업체들이 반복해서 수주했어?"
                ),
                agency_name="국민건강보험공단",
                start_year=2022,
                end_year=2025,
                generate_summary=False,
                use_gds=False,
            )
        )

        self.assertEqual(response.filters["agency_name"], "행정안전부 국립과학수사연구원")
        self.assertEqual(response.filters["start_year"], 2023)
        self.assertEqual(response.filters["end_year"], 2025)
        self.assertEqual(searched_periods, [(2023, 2025)] * 3)

    def test_single_year_question_overrides_default_period(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                if "RETURN entity.name AS matched_name" in query:
                    return [{"matched_name": "국민건강보험공단"}]
                return []

        searched_periods: list[tuple[int, int]] = []
        service = ProcurementQuestionAnalysisService(FakeGraph())

        def fake_search(*args, **kwargs):
            searched_periods.append((kwargs["start_year"], kwargs["end_year"]))
            return [], {"warnings": []}

        service.search_service.search = fake_search
        response = service.analyze(
            ProcurementAnalysisRequest(
                question=(
                    "국민건강보험공단의 2025년 반복 수주업체가 다른 공공기관에서 "
                    "수행한 IT 사업도 함께 보여줘"
                ),
                start_year=2022,
                end_year=2025,
                generate_summary=False,
                use_gds=False,
            )
        )

        self.assertEqual(response.filters["start_year"], 2025)
        self.assertEqual(response.filters["end_year"], 2025)
        self.assertEqual(searched_periods, [(2025, 2025)] * 3)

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

    def test_classifies_repeat_winners_other_agencies_as_agency_relationship(self) -> None:
        question = "국민건강보험공단의 반복 수주업체가 다른 공공기관에서 수행한 IT 사업도 함께 보여줘."

        self.assertEqual(
            classify_question(question, ProcurementQuestionType.AUTO),
            ProcurementQuestionType.AGENCY_RELATIONSHIP,
        )

    def test_classifies_multi_agency_top_suppliers_before_expansion_terms(self) -> None:
        question = (
            "국민건강보험공단, 건강보험심사평가원의 IT 사업에서 반복 수주한 업체 중 "
            "수주 건수 상위 5개 업체를 선정해줘. 각 업체가 새로운 분야로 확장했는지도 보여줘."
        )

        self.assertEqual(
            classify_question(question, ProcurementQuestionType.AUTO),
            ProcurementQuestionType.AGENCY_RELATIONSHIP,
        )
        self.assertEqual(explicit_top_k(question), 5)

    def test_resolves_only_strong_multi_agency_matches(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                return [
                    {"matched_name": "국민건강보험공단", "match_score": 3},
                    {"matched_name": "건강보험심사평가원", "match_score": 3},
                    {"matched_name": "조달청 강원지방조달청", "match_score": 1},
                ]

        names = ProcurementQuestionAnalysisService(FakeGraph())._resolve_entity_names(
            "Agency",
            "국민건강보험공단과 건강보험심사평가원을 분석해줘",
        )

        self.assertEqual(names, ["국민건강보험공단", "건강보험심사평가원"])

    def test_multi_agency_analysis_ranks_only_suppliers_common_to_all_agencies(self) -> None:
        class FakeGraph:
            agency_parameters: list[dict] = []

            def __init__(self, *, has_common_suppliers: bool = True):
                self.has_common_suppliers = has_common_suppliers

            def run(self, query, parameters=None):
                if "RETURN entity.name AS matched_name, match_score" in query:
                    return [
                        {"matched_name": "국민건강보험공단", "match_score": 3},
                        {"matched_name": "건강보험심사평가원", "match_score": 3},
                    ]
                if "UNWIND $supplier_keys AS supplier_key" in query:
                    return []
                if "$agency_names" not in query:
                    return []
                self.agency_parameters.append(parameters or {})
                rows = []
                for agency_index, agency_name in enumerate(
                    ["국민건강보험공단", "건강보험심사평가원"]
                ):
                    for supplier_index in range(1, 7):
                        for contract_index in range(1, 3):
                            supplier_key = (
                                f"S-COMMON-{supplier_index}"
                                if self.has_common_suppliers
                                else f"S-{agency_index}-{supplier_index}"
                            )
                            rows.append(
                                {
                                    "agency_key": ["B550928", "B551182"][agency_index],
                                    "agency_name": agency_name,
                                    "analyzed_bid_total": 12,
                                    "analyzed_contract_count": 12,
                                    "participant_supplier_count": 6,
                                    "bid_key": f"B-{agency_index}-{supplier_index}-{contract_index}",
                                    "bid_title": f"{agency_name} IT 사업 {supplier_index}-{contract_index}",
                                    "business_type": "용역",
                                    "is_it": True,
                                    "it_categories": ["SW개발"],
                                    "notice_date": "2025-01-01",
                                    "categories": [],
                                    "suppliers": [
                                        {"key": supplier_key, "name": f"공통 업체{supplier_index}"}
                                    ],
                                    "awards": [
                                        {
                                            "key": supplier_key,
                                            "name": f"공통 업체{supplier_index}",
                                            "contract_key": f"C-{agency_index}-{supplier_index}-{contract_index}",
                                        }
                                    ],
                                }
                            )
                return rows

        graph = FakeGraph()
        service = ProcurementQuestionAnalysisService(graph)
        service.search_service.search = lambda *args, **kwargs: ([], {"warnings": []})
        response = service.analyze(
            ProcurementAnalysisRequest(
                question=(
                    "국민건강보험공단 및 건강보험심사평가원 IT 사업 경쟁·협력 분석에서 "
                    "공통 수주업체 Top5를 보여줘."
                ),
                it_only=True,
                generate_summary=False,
                use_gds=False,
            )
        )

        self.assertEqual(response.question_type, ProcurementQuestionType.AGENCY_RELATIONSHIP)
        self.assertEqual(len(response.rankings), 5)
        self.assertTrue(all(item.metrics["award_count"] == 4 for item in response.rankings))
        self.assertTrue(all(len(item.metrics["agency_awards"]) == 2 for item in response.rankings))
        self.assertEqual(response.metrics["common_supplier_count"], 6)
        self.assertEqual(
            response.metrics["target_agency_ranking_mode"],
            "common_suppliers_across_all_agencies",
        )
        self.assertEqual(len(response.metrics["agency_results"]), 2)
        for agency_result in response.metrics["agency_results"]:
            self.assertEqual(agency_result["rankings"], [])
            self.assertEqual(agency_result["contract_count"], 12)
        self.assertNotIn("굿모닝아이텍(주)", [item.name for item in response.rankings])
        self.assertEqual(
            response.filters["agency_name"],
            "국민건강보험공단 · 건강보험심사평가원",
        )
        self.assertEqual(
            {node.name for node in response.graph_nodes if node.label == "Agency"},
            {"국민건강보험공단", "건강보험심사평가원"},
        )
        self.assertTrue(
            all(
                item["agency_names"] == ["국민건강보험공단", "건강보험심사평가원"]
                for item in graph.agency_parameters
            )
        )

        empty_graph = FakeGraph(has_common_suppliers=False)
        empty_service = ProcurementQuestionAnalysisService(empty_graph)
        empty_service.search_service.search = lambda *args, **kwargs: ([], {"warnings": []})
        empty_response = empty_service.analyze(
            ProcurementAnalysisRequest(
                question=(
                    "국민건강보험공단, 건강보험심사평가원 두 기관 모두에서 수주한 업체 중 "
                    "수주 건수 상위 5개 업체를 선정해줘."
                ),
                it_only=True,
                generate_summary=False,
                use_gds=False,
            )
        )
        self.assertEqual(empty_response.rankings, [])
        self.assertEqual(empty_response.metrics["common_supplier_count"], 0)
        self.assertIn("모두에서 수주한 업체가 없습니다", empty_response.answer)
        self.assertFalse(
            any(node.label == "Supplier" for node in empty_response.graph_nodes)
        )
        self.assertFalse(
            any(node.label == "BidNotice" for node in empty_response.graph_nodes)
        )

    def test_supplier_expansion_requires_an_explicit_supplier(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                return []

        service = ProcurementQuestionAnalysisService(FakeGraph())

        with self.assertRaisesRegex(ProcurementAnalysisError, "업체명이 필요"):
            service.analyze(
                ProcurementAnalysisRequest(
                    question="최근 사업영역을 어떻게 확장했는지 보여줘",
                    generate_summary=False,
                    use_gds=False,
                )
            )

    def test_supplier_expansion_defaults_to_five_collected_agencies(self) -> None:
        class FakeGraph:
            def __init__(self) -> None:
                self.supplier_parameters: list[dict[str, object]] = []

            def run(self, query, parameters=None):
                if "MATCH (supplier:Supplier)" in query:
                    self.supplier_parameters.append(parameters or {})
                return []

        graph = FakeGraph()
        service = ProcurementQuestionAnalysisService(graph)
        service.search_service.search = lambda *args, **kwargs: ([], {"warnings": []})
        response = service.analyze(
            ProcurementAnalysisRequest(
                question="(주)엔디에스가 어느 기관에서 어떤 IT 사업을 수주했는지 보여줘",
                question_type=ProcurementQuestionType.SUPPLIER_EXPANSION,
                supplier_name="(주)엔디에스",
                generate_summary=False,
                use_gds=False,
            )
        )

        expected_agencies = [
            "국민건강보험공단",
            "국립공원공단",
            "대한석탄공사",
            "행정안전부 국립과학수사연구원",
            "건강보험심사평가원",
        ]
        self.assertTrue(graph.supplier_parameters)
        self.assertTrue(
            all(
                parameters["agency_names"] == expected_agencies
                for parameters in graph.supplier_parameters
            )
        )
        self.assertEqual(response.filters["agency_names"], expected_agencies)

    def test_explicit_question_type_takes_precedence(self) -> None:
        self.assertEqual(
            classify_question(
                "유지보수 업체를 알려줘",
                ProcurementQuestionType.AGENCY_RELATIONSHIP,
            ),
            ProcurementQuestionType.AGENCY_RELATIONSHIP,
        )

    def test_supplier_yearly_path_question_is_classified_as_supplier_expansion(self) -> None:
        self.assertEqual(
            classify_question(
                (
                    "주식회사 엠티데이타가 2022년부터 2025년까지 국민건강보험공단과 "
                    "건강보험심사평가원에서 수주한 사업을 연도별로 보여줘. "
                    "각 사업의 기관과 IT 분야를 연결해서 보여줘."
                ),
                ProcurementQuestionType.AUTO,
            ),
            ProcurementQuestionType.SUPPLIER_EXPANSION,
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

    def test_calls_separate_reranker_service(self) -> None:
        captured: dict[str, object] = {}

        class FakeResponse:
            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict[str, object]:
                return {"scores": [{"id": "A", "score": 0.875}]}

        class FakeClient:
            def __init__(self, *, timeout: int) -> None:
                captured["timeout"] = timeout

            def __enter__(self):
                return self

            def __exit__(self, *args) -> None:
                return None

            def post(self, url: str, *, json: dict[str, object]):
                captured["url"] = url
                captured["payload"] = json
                return FakeResponse()

        httpx_stub = types.ModuleType("httpx")
        httpx_stub.Client = FakeClient
        with patch.dict(sys.modules, {"httpx": httpx_stub}):
            scores = ProcurementHybridSearchService._rerank(
                "AI 클라우드 사업",
                [
                    {
                        "bid_key": "A",
                        "title": "AI 기반 클라우드 통합유지보수 사업",
                        "agency_name": "국민건강보험공단",
                        "business_type": "용역",
                    }
                ],
            )

        self.assertEqual(scores, {"A": 0.875})
        self.assertTrue(str(captured["url"]).endswith("/rerank"))
        payload = captured["payload"]
        self.assertEqual(payload["query"], "AI 클라우드 사업")
        self.assertEqual(payload["candidates"][0]["id"], "A")

    def test_reports_why_reranker_was_not_applied(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                return []

        service = ProcurementHybridSearchService(FakeGraph())
        ollama_stub = types.ModuleType("app.services.ollama_service")
        ollama_stub.embed_with_ollama = lambda *args, **kwargs: [[0.0] * 1024]
        with patch.dict(sys.modules, {"app.services.ollama_service": ollama_stub}):
            hits, metadata = service.search(
                "AI 클라우드 사업",
                start_year=2022,
                end_year=2025,
                business_types=["용역"],
                it_only=True,
                limit=5,
            )

        self.assertEqual(hits, [])
        self.assertFalse(metadata["reranker_used"])
        self.assertEqual(metadata["reranker_status"], "no_candidates")
        self.assertIn("검색 후보", metadata["reranker_reason"])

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
                        },
                        {
                            "agency_key": "B550928",
                            "agency_name": "국민건강보험공단",
                            "bid_key": "20230002:000",
                            "bid_notice_no": "20230002",
                            "bid_title": "클라우드 운영 사업",
                            "business_type": "용역",
                            "notice_date": "2023-08-01T00:00:00Z",
                            "categories": ["정보화사업"],
                            "suppliers": [{"key": "1078653160", "name": "굿모닝아이텍(주)"}],
                        },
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
        self.assertEqual(response.metrics["bid_count"], 2)
        self.assertEqual(response.metrics["agency_name"], "국민건강보험공단")
        self.assertEqual(response.rankings[0].name, "굿모닝아이텍(주)")
        self.assertEqual(
            response.rankings[0].metrics["project_titles"],
            ["AI 기반 시스템 구축", "클라우드 운영 사업"],
        )
        self.assertEqual(set(response.business_type_results), {"물품", "공사", "용역"})
        self.assertTrue(any(node.label == "Agency" for node in response.graph_nodes))
        self.assertTrue(any(node.label == "BusinessType" and node.name == "용역" for node in response.graph_nodes))
        self.assertEqual(response.evidence[0].source_id, "20230001:000")

    def test_agency_ranking_excludes_one_time_award_suppliers(self) -> None:
        class FakeGraph:
            call_count = 0

            def run(self, query, parameters=None):
                self.call_count += 1
                if self.call_count == 1:
                    self.parameters = parameters
                    return [
                        {
                            "agency_key": "B550928",
                            "agency_name": "국민건강보험공단",
                            "bid_key": "A",
                            "bid_title": "일회성 사업",
                            "business_type": "용역",
                            "notice_date": "2024-01-01",
                            "categories": [],
                            "suppliers": [{"key": "S1", "name": "일회업체"}],
                        }
                    ]
                return []

        graph = FakeGraph()
        service = ProcurementQuestionAnalysisService(graph)
        service.search_service.search = lambda *args, **kwargs: ([], {"warnings": []})
        response = service.analyze(
            ProcurementAnalysisRequest(
                question="국민건강보험공단 반복 수주업체",
                question_type=ProcurementQuestionType.AGENCY_RELATIONSHIP,
                agency_name="국민건강보험공단",
                generate_summary=False,
                use_gds=False,
            )
        )

        self.assertEqual(response.rankings, [])
        self.assertEqual(graph.parameters["row_limit"], 10_000)

    def test_it_only_analysis_uses_one_filtered_bid_count(self) -> None:
        class FakeGraph:
            call_count = 0

            def run(self, query, parameters=None):
                self.call_count += 1
                if self.call_count == 1:
                    return [
                        {
                            "agency_key": "B550928",
                            "agency_name": "국민건강보험공단",
                            "analyzed_bid_total": 2,
                            "analyzed_contract_count": 1,
                            "participant_supplier_count": 3,
                            "bid_key": "IT-1",
                            "bid_title": "AI 시스템 구축",
                            "business_type": "용역",
                            "is_it": True,
                            "it_categories": ["AI"],
                            "notice_date": "2024-01-01",
                            "categories": [],
                            "suppliers": [],
                        },
                        {
                            "agency_key": "B550928",
                            "agency_name": "국민건강보험공단",
                            "analyzed_bid_total": 2,
                            "analyzed_contract_count": 1,
                            "participant_supplier_count": 3,
                            "bid_key": "IT-2",
                            "bid_title": "클라우드 운영",
                            "business_type": "용역",
                            "is_it": True,
                            "it_categories": ["클라우드"],
                            "notice_date": "2024-02-01",
                            "categories": [],
                            "suppliers": [],
                        },
                    ]
                return []

        service = ProcurementQuestionAnalysisService(FakeGraph())
        service.search_service.search = lambda *args, **kwargs: ([], {"warnings": []})
        response = service.analyze(
            ProcurementAnalysisRequest(
                question="국민건강보험공단 IT 사업",
                question_type=ProcurementQuestionType.AGENCY_RELATIONSHIP,
                agency_name="국민건강보험공단",
                it_only=True,
                generate_summary=False,
                use_gds=False,
            )
        )

        self.assertEqual(response.metrics["bid_count"], 2)
        self.assertEqual(response.metrics["contract_count"], 1)
        self.assertEqual(response.metrics["participant_supplier_count"], 3)
        self.assertNotIn("it_bid_count", response.metrics)

    def test_searches_similar_businesses_separately_by_business_type(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                return []

        service = ProcurementQuestionAnalysisService(FakeGraph())
        searched_types: list[list[str]] = []

        def fake_search(*args, **kwargs):
            searched_types.append(kwargs["business_types"])
            return [], {"vector_candidates": 0, "lexical_candidates": 0, "warnings": []}

        service.search_service.search = fake_search
        response = service.analyze(
            ProcurementAnalysisRequest(
                question="AI 클라우드 사업의 유사사업과 경쟁업체를 알려줘",
                question_type=ProcurementQuestionType.COMPETITION_LANDSCAPE,
                generate_summary=False,
                use_gds=False,
            )
        )

        self.assertEqual(searched_types, [["물품"], ["공사"], ["용역"]])
        self.assertEqual(set(response.business_type_results), {"물품", "공사", "용역"})

    def test_similar_businesses_are_display_only_not_analysis_evidence(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                return []

        service = ProcurementQuestionAnalysisService(FakeGraph())
        service.search_service.search = lambda *args, **kwargs: (
            [
                {
                    "bid_key": "SIMILAR-1",
                    "bid_notice_no": "20250000001",
                    "title": "참고용 유사사업",
                    "business_type": kwargs["business_types"][0],
                    "is_it": True,
                    "it_categories": ["AI"],
                    "agency_name": "참고기관",
                    "final_score": 0.99,
                }
            ],
            {
                "vector_candidates": 1,
                "lexical_candidates": 1,
                "reranker_used": True,
                "reranker_status": "applied",
                "warnings": [],
            },
        )

        response = service.analyze(
            ProcurementAnalysisRequest(
                question="AI 사업의 경쟁업체를 분석해줘",
                question_type=ProcurementQuestionType.COMPETITION_LANDSCAPE,
                generate_summary=True,
                use_gds=True,
            )
        )

        self.assertEqual(len(response.similar_bids), 1)
        self.assertEqual(response.rankings, [])
        self.assertEqual(response.evidence, [])
        self.assertEqual(response.graph_nodes, [])
        self.assertEqual(response.graph_edges, [])
        self.assertEqual(
            response.search_metadata["similar_results_usage"], "display_only"
        )
        self.assertIn("근거 데이터를 찾지 못했습니다", response.answer)

    def test_repeats_primary_analysis_for_each_business_type(self) -> None:
        service = ProcurementQuestionAnalysisService(object())
        service.search_service.search = lambda *args, **kwargs: ([], {"warnings": []})
        analyzed_types: list[list[str]] = []

        def fake_agency_analysis(builder, request, agency_name, **kwargs):
            analyzed_types.append(request.business_types)

        service._agency_relationship = fake_agency_analysis
        service.analyze(
            ProcurementAnalysisRequest(
                question="국민건강보험공단 반복 수주업체",
                question_type=ProcurementQuestionType.AGENCY_RELATIONSHIP,
                agency_name="국민건강보험공단",
                generate_summary=False,
                use_gds=False,
            )
        )

        self.assertEqual(
            analyzed_types,
            [["물품", "공사", "용역"], ["물품"], ["공사"], ["용역"]],
        )

    def test_summary_prompt_excludes_similar_business_results(self) -> None:
        captured: dict[str, str] = {}
        ollama_stub = types.ModuleType("app.services.ollama_service")

        def fake_generate(prompt, *, system):
            captured["prompt"] = prompt
            return "유사 사업(`similar_bids`) 데이터의 추천도는 (`final_score`: 0.996812)입니다."

        ollama_stub.generate_with_ollama = fake_generate
        builder = ResultBuilder()
        builder.metrics = {
            "bid_count": 10,
            "other_agency_business": [{"supplier_name": "인지테크", "contract_count": 8}],
        }
        builder.rankings = [
            {"rank": 1, "key": "S", "name": "테스트업체", "score": 2, "metrics": {"award_count": 2}}
        ]

        with patch.dict(sys.modules, {"app.services.ollama_service": ollama_stub}):
            answer = ProcurementQuestionAnalysisService._generate_answer(
                "반복 수주업체를 알려줘",
                ProcurementQuestionType.AGENCY_RELATIONSHIP,
                {"agency_name": "국민건강보험공단"},
                builder,
            )

        self.assertEqual(answer, "유사 사업 데이터의 추천도는 (0.996812)입니다.")
        self.assertIn('"primary_scope"', captured["prompt"])
        self.assertIn('"other_agency_scope"', captured["prompt"])
        self.assertIn("질문 대상 기관의 수주 건수로 절대 표현하지 마세요", captured["prompt"])
        self.assertIn("내부 영문 필드명은 답변에 표시하지 말고", captured["prompt"])
        self.assertNotIn("similar_bids", captured["prompt"])
        self.assertIn("자연스러운 한국어로만 설명하세요", captured["prompt"])
        self.assertIn("실제 계약 행에 존재할 때만 거래기관", captured["prompt"])

    def test_resolves_agency_name_from_free_question(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                self.query = query
                self.parameters = parameters
                return [{"matched_name": "국민건강보험공단"}]

        graph = FakeGraph()
        service = ProcurementQuestionAnalysisService(graph)
        matched = service._resolve_entity_name(
            "Agency",
            "국민건강보험공단이 발주한 사업을 분석해줘",
        )

        self.assertEqual(matched, "국민건강보험공단")
        self.assertIn("MATCH (entity:Agency)", graph.query)
        self.assertEqual(
            graph.parameters["normalized_question"],
            "국민건강보험공단이발주한사업을분석해줘",
        )

    def test_rejects_unsupported_entity_label(self) -> None:
        service = ProcurementQuestionAnalysisService(object())
        with self.assertRaises(ValueError):
            service._resolve_entity_name("BidNotice", "질문")

    def test_aggregated_analysis_queries_order_by_returned_aliases(self) -> None:
        class FakeGraph:
            def __init__(self) -> None:
                self.queries: list[str] = []

            def run(self, query, parameters=None):
                self.queries.append(query)
                return []

        graph = FakeGraph()
        service = ProcurementQuestionAnalysisService(graph)
        request = ProcurementAnalysisRequest(
            question="테스트 질문",
            generate_summary=False,
            use_gds=False,
        )

        service._agency_relationship(ResultBuilder(), request, "국민건강보험공단")
        service._supplier_expansion(ResultBuilder(), request, "굿모닝아이텍(주)")
        service._maintenance_relationship(ResultBuilder(), request, "국민건강보험공단")

        self.assertIn("ORDER BY notice_date DESC", graph.queries[0])
        self.assertIn("ORDER BY contract_date", graph.queries[1])
        self.assertIn("ORDER BY notice_date DESC", graph.queries[2])
        self.assertNotIn("ORDER BY bid.notice_date", "\n".join(graph.queries))
        self.assertNotIn("ORDER BY contract.contract_date", "\n".join(graph.queries))

    def test_supplier_expansion_can_scope_contracts_to_named_agencies(self) -> None:
        class FakeGraph:
            def __init__(self) -> None:
                self.query = ""
                self.parameters: dict[str, object] = {}

            def run(self, query, parameters=None):
                self.query = query
                self.parameters = parameters or {}
                return []

        graph = FakeGraph()
        service = ProcurementQuestionAnalysisService(graph)
        service._supplier_expansion(
            ResultBuilder(),
            ProcurementAnalysisRequest(
                question="엠티데이타의 연도별 사업",
                generate_summary=False,
                use_gds=False,
            ),
            "주식회사 엠티데이타",
            agency_names=["국민건강보험공단", "건강보험심사평가원"],
        )

        self.assertIn("size($agency_names) = 0", graph.query)
        self.assertIn("scoped_agency.name IN $agency_names", graph.query)
        self.assertIn("OR agency.name IN $agency_names", graph.query)
        self.assertEqual(
            graph.parameters["agency_names"],
            ["국민건강보험공단", "건강보험심사평가원"],
        )

    def test_other_agency_query_inherits_it_classification_from_related_bid(self) -> None:
        class FakeGraph:
            def __init__(self) -> None:
                self.queries: list[str] = []

            def run(self, query, parameters=None):
                self.queries.append(query)
                if "UNWIND $supplier_keys" in query:
                    return [
                        {
                            "supplier_key": "S-1",
                            "supplier_name": "주식회사 인터루바인",
                            "agency_key": "OTHER-1",
                            "agency_name": "다른 공공기관",
                            "institution_role": "수요기관",
                            "contract_count": 1,
                            "contract_titles": ["외부 IT 사업"],
                            "contracts": [
                                {
                                    "key": "EXT-C-1",
                                    "title": "외부 IT 사업",
                                    "contract_date": "2025-03-01",
                                    "business_type": "용역",
                                    "is_it": True,
                                    "it_categories": ["SW개발"],
                                }
                            ],
                        }
                    ]
                return [
                    {
                        "agency_key": "B550928",
                        "agency_name": "국민건강보험공단",
                        "total_bid_count": 2,
                        "bid_key": "BID-1",
                        "bid_title": "IT 사업",
                        "business_type": "용역",
                        "is_it": True,
                        "it_categories": ["SW개발"],
                        "notice_date": "2025-01-01",
                        "categories": [],
                        "suppliers": [{"key": "S-1", "name": "주식회사 인터루바인"}],
                    },
                    {
                        "agency_key": "B550928",
                        "agency_name": "국민건강보험공단",
                        "total_bid_count": 2,
                        "bid_key": "BID-2",
                        "bid_title": "IT 사업 2",
                        "business_type": "용역",
                        "is_it": True,
                        "it_categories": ["SW개발"],
                        "notice_date": "2025-02-01",
                        "categories": [],
                        "suppliers": [{"key": "S-1", "name": "주식회사 인터루바인"}],
                    },
                ]

        graph = FakeGraph()
        service = ProcurementQuestionAnalysisService(graph)
        builder = ResultBuilder()
        service._agency_relationship(
            builder,
            ProcurementAnalysisRequest(
                question="반복 수주업체와 다른 기관 사업을 보여줘",
                agency_name="국민건강보험공단",
                it_only=True,
                generate_summary=False,
                use_gds=False,
            ),
            "국민건강보험공단",
        )

        other_query = next(query for query in graph.queries if "UNWIND $supplier_keys" in query)
        self.assertIn("MATCH (related_bid:BidNotice)-[:RESULTED_IN]->(contract)", other_query)
        self.assertIn("coalesce(related_bid.is_it, false)", other_query)
        self.assertIn("related_bid.business_type IN $business_types", other_query)
        self.assertIn("contracts", other_query)
        self.assertIn("MATCH (other:Agency)-[:DEMANDED_CONTRACT]->(contract)", other_query)
        self.assertNotIn("agency_role:SIGNED|DEMANDED_CONTRACT", other_query)
        self.assertIn("Agency:OTHER-1", builder.nodes)
        self.assertIn("Contract:EXT-C-1", builder.nodes)
        self.assertIn(
            ("Agency:OTHER-1", "Contract:EXT-C-1", "SIGNED_OR_DEMANDED"),
            builder.edges,
        )
        self.assertIn(
            ("Contract:EXT-C-1", "Supplier:S-1", "AWARDED_TO"),
            builder.edges,
        )

    def test_supplier_expansion_counts_duplicate_it_domains_as_one_contract(self) -> None:
        class FakeGraph:
            def run(self, query, parameters=None):
                base = {
                    "supplier_key": "2148886449",
                    "supplier_name": "주식회사 인지테크",
                    "contract_title": "데이터분석 소프트웨어 라이선스 갱신",
                    "unified_contract_no": None,
                    "decision_contract_no": None,
                    "contract_date": "2025-03-01T00:00:00+09:00",
                    "amount": 1000000,
                    "business_type": "물품",
                    "is_it": True,
                    "agencies": [{"key": "B550928", "name": "국민건강보험공단"}],
                    "technologies": ["소프트웨어"],
                }
                return [
                    {
                        **base,
                        "contract_key": "API-A",
                        "amount": 1000000,
                        "it_categories": ["SW개발"],
                        "categories": ["소프트웨어"],
                    },
                    {
                        **base,
                        "contract_key": "API-B",
                        "amount": 1200000,
                        "it_categories": ["데이터"],
                        "categories": ["데이터"],
                    },
                ]

        builder = ResultBuilder()
        service = ProcurementQuestionAnalysisService(FakeGraph())
        service._supplier_expansion(
            builder,
            ProcurementAnalysisRequest(
                question="인지테크의 사업영역 확장을 보여줘",
                supplier_name="주식회사 인지테크",
                generate_summary=False,
                use_gds=False,
            ),
            "주식회사 인지테크",
        )

        self.assertEqual(builder.metrics["supplier_name"], "주식회사 인지테크")
        self.assertEqual(builder.metrics["contract_count"], 1)
        contract_nodes = [
            node for node in builder.nodes.values() if node.get("label") == "Contract"
        ]
        self.assertEqual(len(contract_nodes), 1)
        self.assertEqual(len(builder.evidence), 1)
        self.assertEqual(len(builder.rankings), 1)
        self.assertEqual(builder.rankings[0]["name"], "국민건강보험공단")
        self.assertEqual(builder.rankings[0]["score"], 1)
        self.assertEqual(builder.rankings[0]["metrics"]["contract_count"], 1)
        self.assertNotIn("active_years", builder.rankings[0]["metrics"])

    def test_analysis_queries_handle_iso_datetime_strings(self) -> None:
        source = inspect.getsource(ProcurementQuestionAnalysisService)
        self.assertNotIn("date(bid.notice_date)", source)
        self.assertNotIn("contract.contract_date >= date(", source)
        self.assertNotIn("contract.contract_date <= date(", source)
        self.assertGreaterEqual(
            source.count("left(toString(bid.notice_date), 10)"),
            6,
        )
        self.assertGreaterEqual(
            source.count("left(toString(contract.contract_date), 10)"),
            4,
        )
        self.assertIn("MATCH (other:Agency)-[:DEMANDED_CONTRACT]->(contract)", source)
        self.assertIn("'수요기관' AS institution_role", source)
        self.assertNotIn("agency_role:SIGNED|DEMANDED_CONTRACT", source)
        self.assertIn("count(DISTINCT contract) AS contract_count", source)

    def test_gds_supplier_ranking_projects_scores_and_drops_graph(self) -> None:
        class FakeGraph:
            queries: list[str] = []

            def run(self, query, parameters=None):
                self.queries.append(query)
                if "pageRank.stream" in query:
                    return [
                        {
                            "key": "supplier-1",
                            "name": "테스트업체",
                            "score": 0.125,
                            "counterpart_count": 3,
                            "relationship_count": 7,
                        }
                    ]
                return [{"graphName": (parameters or {}).get("graph_name", "test")}]

        graph = FakeGraph()
        rows = ProcurementGdsService(graph).supplier_centrality(
            relationship_type="COMPETED_WITH",
            limit=5,
        )
        self.assertEqual(rows[0]["name"], "테스트업체")
        self.assertEqual(rows[0]["algorithm"], "PageRank")
        self.assertTrue(any("gds.graph.project" in query for query in graph.queries))
        self.assertTrue(any("gds.graph.drop" in query for query in graph.queries))

    def test_gds_it_ranking_projects_only_selected_scope(self) -> None:
        class FakeGraph:
            queries: list[str] = []
            parameters: list[dict] = []

            def run(self, query, parameters=None):
                self.queries.append(query)
                self.parameters.append(parameters or {})
                if "pageRank.stream" in query:
                    return [{"key": "supplier-1", "name": "IT업체", "score": 0.2}]
                return [{"graphName": (parameters or {}).get("graph_name", "test")}]

        graph = FakeGraph()
        rows = ProcurementGdsService(graph).supplier_centrality(
            relationship_type="COMPETED_WITH",
            limit=5,
            business_types=["용역"],
            start_year=2022,
            end_year=2025,
            it_only=True,
            it_categories=["보안"],
        )

        projection_query = next(query for query in graph.queries if "gds.graph.project" in query)
        self.assertIn("PARTICIPATED_IN", projection_query)
        self.assertIn("coalesce(item.is_it, false)", projection_query)
        self.assertIn("item.it_categories", projection_query)
        self.assertEqual(graph.parameters[0]["business_types"], ["용역"])
        self.assertEqual(graph.parameters[0]["it_categories"], ["보안"])
        self.assertEqual(rows[0]["name"], "IT업체")

    def test_hybrid_search_accepts_iso_datetime_notice_dates(self) -> None:
        class FakeGraph:
            queries: list[str] = []

            def run(self, query, parameters=None):
                self.queries.append(query)
                return []

        fake_graph = FakeGraph()
        ollama_stub = types.ModuleType("app.services.ollama_service")
        ollama_stub.embed_with_ollama = lambda *args, **kwargs: [[0.0] * 1024]
        with patch.dict(sys.modules, {"app.services.ollama_service": ollama_stub}):
            ProcurementHybridSearchService(fake_graph).search(
                "AI 클라우드",
                start_year=2022,
                end_year=2025,
                business_types=["용역"],
                limit=5,
                use_reranker=False,
            )
        self.assertEqual(len(fake_graph.queries), 2)
        self.assertTrue(all("left(toString(node.notice_date), 10)" in query for query in fake_graph.queries))
        self.assertTrue(all("date(node.notice_date)" not in query for query in fake_graph.queries))


if __name__ == "__main__":
    unittest.main()
