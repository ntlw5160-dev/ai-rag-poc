from __future__ import annotations

from pathlib import Path
import sys
import unittest


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
sys.path.insert(0, str(FRONTEND))

from procurement_ui import (  # noqa: E402
    _visible_graph,
    analysis_context_html,
    awarded_supplier_path_graph,
    escape_markdown_tildes,
    filter_relationship_graph,
    graph_mode_relationships,
    hide_internal_parameter_markers,
    merge_other_agency_business_rows,
    relationship_graph_html,
    result_graph_view_mode,
    scoped_agency_graph,
    search_supplier_nodes,
)


class ProcurementUiTests(unittest.TestCase):
    def test_question_analysis_shows_live_elapsed_seconds(self) -> None:
        source = (
            FRONTEND / "screens" / "scr018_procurement_analysis.py"
        ).read_text(encoding="utf-8")

        self.assertIn("ThreadPoolExecutor", source)
        self.assertIn("request_headers = api._headers()", source)
        self.assertIn('"/procurement-analysis/run"', source)
        self.assertIn("headers=request_headers", source)
        self.assertIn('status_box.info("분석중 · 경과 0초")', source)
        self.assertIn('status_box.info(f"분석중 · 경과 {elapsed}초")', source)
        self.assertIn('status_box.success(f"분석완료 · 경과 {elapsed_seconds}초")', source)
        self.assertIn('status_box.error(f"분석실패 · 경과 {elapsed}초")', source)

    def test_hides_internal_parameter_markers_in_saved_answers(self) -> None:
        answer = "유사 사업 (`similar_bids`) 데이터와 순위(`rankings`)를 확인했습니다."

        self.assertEqual(
            hide_internal_parameter_markers(answer),
            "유사 사업 데이터와 순위를 확인했습니다.",
        )

    def test_escapes_year_range_tildes_for_markdown(self) -> None:
        self.assertEqual(
            escape_markdown_tildes("2023~2025년 정보통신시스템 유지관리"),
            r"2023\~2025년 정보통신시스템 유지관리",
        )

    def test_merges_same_supplier_agency_contract_and_demand_roles(self) -> None:
        rows = merge_other_agency_business_rows(
            [
                {
                    "supplier_key": "supplier-1",
                    "supplier_name": "주식회사 트루본",
                    "agency_key": "B553991",
                    "agency_name": "국립공원공단",
                    "institution_role": "수요기관",
                    "contract_count": 9,
                    "contract_titles": ["통합 유지관리"],
                },
                {
                    "supplier_key": "supplier-1",
                    "supplier_name": "주식회사 트루본",
                    "agency_key": "B553991",
                    "agency_name": "국립공원공단",
                    "institution_role": "계약기관",
                    "contract_count": 9,
                    "contract_titles": ["통합 유지관리"],
                },
            ]
        )

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["institution_role"], "계약·수요기관")
        self.assertEqual(rows[0]["contract_count"], 9)
        self.assertEqual(rows[0]["contract_titles"], ["통합 유지관리"])

    def test_keeps_different_agencies_as_separate_rows(self) -> None:
        rows = merge_other_agency_business_rows(
            [
                {
                    "supplier_key": "supplier-1",
                    "agency_key": "A",
                    "institution_role": "계약기관",
                    "contract_count": 1,
                },
                {
                    "supplier_key": "supplier-1",
                    "agency_key": "B",
                    "institution_role": "수요기관",
                    "contract_count": 1,
                },
            ]
        )

        self.assertEqual(len(rows), 2)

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
        self.assertIn("cytoscape.min.js", rendered)
        self.assertIn("cytoscape({", rendered)
        self.assertIn("전체 분석 관계를 표시합니다", rendered)
        self.assertIn('id="relationshipFilter"', rendered)
        self.assertIn('id="coreView"', rendered)
        self.assertIn('id="allView"', rendered)
        self.assertIn('id="detailPanel"', rendered)
        self.assertIn("선택 노드 상세", rendered)
        self.assertIn("propertyLabels", rendered)
        self.assertIn("관계 건수", rendered)
        self.assertIn("공고·사업", rendered)
        self.assertIn("업무구분", rendered)
        self.assertIn("ResizeObserver", rendered)
        self.assertIn("cy.resize()", rendered)
        self.assertIn("horizontalPadding", rendered)
        self.assertIn("columns.length===1", rendered)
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

    def test_ranked_agency_graph_keeps_only_reciprocal_award_paths(self) -> None:
        nodes = [
            {"id": "Agency:A", "label": "Agency", "name": "기관 A"},
            {"id": "BidNotice:won", "label": "BidNotice", "name": "수주 사업"},
            {"id": "BidNotice:unlinked", "label": "BidNotice", "name": "업체 없는 공고"},
            {"id": "Supplier:S", "label": "Supplier", "name": "상위 업체"},
            {"id": "ITDomain:SW", "label": "ITDomain", "name": "SW개발"},
        ]
        edges = [
            {"source": "Agency:A", "target": "BidNotice:won", "relationship": "ISSUED"},
            {"source": "BidNotice:won", "target": "Supplier:S", "relationship": "AWARDED_TO"},
            {"source": "BidNotice:won", "target": "ITDomain:SW", "relationship": "IN_IT_DOMAIN"},
            {"source": "Agency:A", "target": "BidNotice:unlinked", "relationship": "ISSUED"},
            {"source": "BidNotice:unlinked", "target": "ITDomain:SW", "relationship": "IN_IT_DOMAIN"},
        ]

        filtered_nodes, filtered_edges = awarded_supplier_path_graph(nodes, edges)

        self.assertEqual(
            {node["id"] for node in filtered_nodes},
            {"Agency:A", "BidNotice:won", "Supplier:S", "ITDomain:SW"},
        )
        self.assertNotIn(
            "BidNotice:unlinked",
            {str(edge[endpoint]) for edge in filtered_edges for endpoint in ("source", "target")},
        )

    def test_scoped_supplier_graph_removes_unrequested_procurement_agency(self) -> None:
        nodes = [
            {"id": "Agency:HIRA", "label": "Agency", "name": "건강보험심사평가원"},
            {"id": "Agency:PPS", "label": "Agency", "name": "조달청"},
            {"id": "Contract:C", "label": "Contract", "name": "IT 유지관리"},
            {"id": "Contract:PPS", "label": "Contract", "name": "조달청 전용 사업"},
            {"id": "Supplier:S", "label": "Supplier", "name": "업체 S"},
        ]
        edges = [
            {"source": "Agency:HIRA", "target": "Contract:C", "relationship": "SIGNED_OR_DEMANDED"},
            {"source": "Agency:PPS", "target": "Contract:C", "relationship": "SIGNED_OR_DEMANDED"},
            {"source": "Agency:PPS", "target": "Contract:PPS", "relationship": "SIGNED_OR_DEMANDED"},
            {"source": "Contract:C", "target": "Supplier:S", "relationship": "AWARDED_TO"},
            {"source": "Contract:PPS", "target": "Supplier:S", "relationship": "AWARDED_TO"},
        ]

        filtered_nodes, filtered_edges = scoped_agency_graph(
            nodes,
            edges,
            ["건강보험심사평가원"],
        )

        self.assertNotIn("Agency:PPS", {node["id"] for node in filtered_nodes})
        self.assertIn("Agency:HIRA", {node["id"] for node in filtered_nodes})
        self.assertIn("Contract:C", {node["id"] for node in filtered_nodes})
        self.assertNotIn("Contract:PPS", {node["id"] for node in filtered_nodes})
        self.assertTrue(
            all("Agency:PPS" not in (edge["source"], edge["target"]) for edge in filtered_edges)
        )

    def test_external_supplier_path_keeps_only_demand_agencies_and_five_columns(self) -> None:
        nodes = [
            {"id": "Agency:TARGET", "label": "Agency", "name": "건강보험심사평가원"},
            {"id": "BidNotice:B", "label": "BidNotice", "name": "대상기관 사업"},
            {"id": "Supplier:S", "label": "Supplier", "name": "업체 S"},
            {
                "id": "Contract:C",
                "label": "Contract",
                "name": "외부 사업",
                "properties": {"visual_column": 3, "visual_column_name": "외부 수주사업"},
            },
            {
                "id": "Agency:DEMAND",
                "label": "Agency",
                "name": "실제 수요기관",
                "properties": {
                    "visual_column": 4,
                    "visual_column_name": "다른 수행기관",
                    "institution_role": "수요기관",
                },
            },
            {
                "id": "Agency:PPS",
                "label": "Agency",
                "name": "조달청",
                "properties": {
                    "visual_column": 4,
                    "visual_column_name": "다른 수행기관",
                    "institution_role": "계약기관",
                },
            },
            {"id": "BusinessType:용역", "label": "BusinessType", "name": "용역"},
            {"id": "ITDomain:SW", "label": "ITDomain", "name": "SW개발"},
        ]
        edges = [
            {"source": "Agency:TARGET", "target": "BidNotice:B", "relationship": "ISSUED"},
            {"source": "BidNotice:B", "target": "Supplier:S", "relationship": "AWARDED_TO"},
            {"source": "Contract:C", "target": "Supplier:S", "relationship": "AWARDED_TO"},
            {"source": "Agency:DEMAND", "target": "Contract:C", "relationship": "SIGNED_OR_DEMANDED"},
            {"source": "Agency:PPS", "target": "Contract:C", "relationship": "SIGNED_OR_DEMANDED"},
            {"source": "Contract:C", "target": "BusinessType:용역", "relationship": "IN_BUSINESS_TYPE"},
            {"source": "Contract:C", "target": "ITDomain:SW", "relationship": "IN_IT_DOMAIN"},
        ]

        mode_nodes, mode_edges = graph_mode_relationships(nodes, edges, "procurement_path")

        node_ids = {node["id"] for node in mode_nodes}
        self.assertNotIn("Agency:PPS", node_ids)
        self.assertNotIn("BusinessType:용역", node_ids)
        self.assertNotIn("ITDomain:SW", node_ids)
        self.assertIn("Agency:DEMAND", node_ids)
        self.assertTrue(
            all("Agency:PPS" not in (edge["source"], edge["target"]) for edge in mode_edges)
        )

    def test_supplier_search_matches_partial_name_and_ignores_spaces(self) -> None:
        nodes = [
            {"id": "Supplier:1", "label": "Supplier", "name": "주식회사 인지테크"},
            {"id": "Supplier:2", "label": "Supplier", "name": "한국전산감리원"},
            {"id": "Agency:A", "label": "Agency", "name": "인지테크 기관"},
        ]

        matches = search_supplier_nodes(nodes, "인지 테크")

        self.assertEqual([node["id"] for node in matches], ["Supplier:1"])
        self.assertEqual(search_supplier_nodes(nodes, ""), [])

    def test_analysis_context_uses_real_filters_and_escapes_values(self) -> None:
        rendered = analysis_context_html(
            {
                "question_type": "agency_relationship",
                "filters": {
                    "agency_name": "기관 <A>",
                    "start_year": 2022,
                    "end_year": 2025,
                    "business_types": ["용역", "물품"],
                    "it_only": True,
                    "use_gds": True,
                },
                "search_metadata": {
                    "vector_candidates": 7,
                    "lexical_candidates": 3,
                    "reranker_used": True,
                },
                "metrics": {"gds_competition_centrality": []},
                "similar_bids": [{"bid_key": "B1"}, {"bid_key": "B2"}],
            }
        )

        self.assertIn("기관 중심 사업관계", rendered)
        self.assertIn("기관 &lt;A&gt;", rendered)
        self.assertNotIn("기관 <A>", rendered)
        self.assertIn("Neo4j 직접 근거 조회", rendered)
        self.assertIn("GDS 네트워크 분석", rendered)
        self.assertIn("유사사업 참고 목록 2건", rendered)
        self.assertNotIn("하이브리드 검색", rendered)
        self.assertNotIn("유사도 재정렬", rendered)

    def test_legacy_single_agency_history_restores_agency_graph(self) -> None:
        self.assertEqual(
            result_graph_view_mode(
                {
                    "question_type": "agency_relationship",
                    "question": "건강보험심사평가원의 IT 사업을 기관별로 분석해줘",
                    "filters": {"graph_view_mode": "business_domain_pattern"},
                }
            ),
            "procurement_path",
        )
        self.assertEqual(
            result_graph_view_mode(
                {
                    "question_type": "agency_relationship",
                    "question": "IT 분야별 반복 수주 관계와 여러 분야 업체를 보여줘",
                    "filters": {"graph_view_mode": "business_domain_pattern"},
                }
            ),
            "business_domain_pattern",
        )

    def test_graph_supports_compact_preview_height(self) -> None:
        rendered = relationship_graph_html(
            [{"id": "Agency:A", "label": "Agency", "name": "기관 A"}],
            [],
            canvas_height=340,
        )

        self.assertIn("height:340px", rendered)
        self.assertIn("layout:{name:'preset'", rendered)
        self.assertIn("cy.ready(()=>requestAnimationFrame(()=>{showCore();}))", rendered)

    def test_full_graph_opens_with_all_available_relationships(self) -> None:
        rendered = relationship_graph_html(
            [{"id": "Agency:A", "label": "Agency", "name": "기관 A"}],
            [],
            canvas_height=720,
        )

        self.assertIn("전체 분석 관계를 표시합니다", rendered)
        self.assertIn("cy.ready(()=>requestAnimationFrame(()=>{showAll();}))", rendered)

    def test_node_focus_expands_the_full_procurement_path(self) -> None:
        rendered = relationship_graph_html(
            [
                {"id": "Agency:A", "label": "Agency", "name": "기관 A"},
                {"id": "BidNotice:B", "label": "BidNotice", "name": "공고 B"},
                {"id": "Contract:C", "label": "Contract", "name": "계약 C"},
                {"id": "Supplier:S", "label": "Supplier", "name": "업체 S"},
            ],
            [
                {"source": "Agency:A", "target": "BidNotice:B", "relationship": "ISSUED"},
                {"source": "BidNotice:B", "target": "Contract:C", "relationship": "RESULTED_IN"},
                {"source": "Contract:C", "target": "Supplier:S", "relationship": "AWARDED_TO"},
            ],
        )

        self.assertIn("procurementPathNeighborhood", rendered)
        self.assertIn("['BidNotice','Contract','Agency']", rendered)
        self.assertIn("['BidNotice','Contract','Supplier']", rendered)
        self.assertIn("수주 경로", rendered)
        self.assertIn("removeClass('focused').addClass('faded')", rendered)

    def test_two_target_agencies_are_both_emphasized(self) -> None:
        rendered = relationship_graph_html(
            [
                {"id": "Agency:A", "label": "Agency", "name": "기관 A"},
                {"id": "Agency:B", "label": "Agency", "name": "기관 B"},
            ],
            [],
        )

        self.assertEqual(rendered.count('"classes": "primary"'), 2)

    def test_common_supplier_mode_uses_folded_and_expanded_controls(self) -> None:
        nodes = [
            {"id": "Agency:A", "label": "Agency", "name": "기관 A"},
            {"id": "Agency:B", "label": "Agency", "name": "기관 B"},
            {"id": "Supplier:S", "label": "Supplier", "name": "공통 업체"},
            {"id": "BidNotice:P", "label": "BidNotice", "name": "수주 사업"},
            {"id": "ITDomain:D", "label": "ITDomain", "name": "데이터"},
        ]
        edges = [
            {"source": "Agency:A", "target": "Supplier:S", "relationship": "COMMON_AWARDEE", "properties": {"summary": True, "count": 2}},
            {"source": "Agency:B", "target": "Supplier:S", "relationship": "COMMON_AWARDEE", "properties": {"summary": True, "count": 1}},
            {"source": "Agency:A", "target": "BidNotice:P", "relationship": "ISSUED"},
            {"source": "BidNotice:P", "target": "Supplier:S", "relationship": "AWARDED_TO"},
            {"source": "BidNotice:P", "target": "ITDomain:D", "relationship": "IN_IT_DOMAIN"},
        ]

        mode_nodes, mode_edges = graph_mode_relationships(nodes, edges, "common_supplier")
        rendered = relationship_graph_html(nodes, edges, graph_mode="common_supplier")

        self.assertFalse(any(node["label"] == "ITDomain" for node in mode_nodes))
        self.assertFalse(any(edge["relationship"] == "IN_IT_DOMAIN" for edge in mode_edges))
        self.assertIn("두 기관의 공통 수주업체", rendered)
        self.assertIn("공통업체 보기", rendered)
        self.assertIn("수주사업 펼치기", rendered)
        self.assertIn('const graphMode="common_supplier"', rendered)
        self.assertIn("edge.data('summary')===true", rendered)
        self.assertIn("cy.ready(()=>requestAnimationFrame(()=>{showCore();}))", rendered)

    def test_supplier_timeline_mode_builds_supplier_project_target_year_path(self) -> None:
        nodes = [
            {"id": "Supplier:S", "label": "Supplier", "name": "업체 S"},
            {"id": "Contract:C", "label": "Contract", "name": "수주 사업"},
            {"id": "Agency:A", "label": "Agency", "name": "기관 A"},
            {"id": "ITDomain:D", "label": "ITDomain", "name": "데이터"},
            {"id": "Year:2025", "label": "Year", "name": "2025년"},
        ]
        edges = [
            {"source": "Contract:C", "target": "Supplier:S", "relationship": "AWARDED_TO"},
            {"source": "Agency:A", "target": "Contract:C", "relationship": "SIGNED_OR_DEMANDED"},
            {"source": "Contract:C", "target": "ITDomain:D", "relationship": "IN_IT_DOMAIN"},
            {"source": "Contract:C", "target": "Year:2025", "relationship": "IN_YEAR"},
        ]

        mode_nodes, mode_edges = graph_mode_relationships(nodes, edges, "supplier_timeline")
        rendered = relationship_graph_html(nodes, edges, graph_mode="supplier_timeline")

        self.assertIn("업체의 기관·사업 관계와 시간 변화", rendered)
        self.assertIn("2025년", rendered)
        self.assertIn("#cy{position:absolute;left:0;right:0", rendered)
        self.assertIn("detail-panel{display:none", rendered)
        self.assertIn(".graph-stage.detail-open #cy", rendered)
        self.assertIn("timelineNodeNeighborhood", rendered)
        self.assertIn("edge.source().id()===node.id()", rendered)
        self.assertIn("edge.target().id()===node.id()", rendered)
        self.assertIn("pathSupplierEdges", rendered)
        self.assertIn("pathAgencyEdges", rendered)
        self.assertIn("pathDomainEdges", rendered)
        self.assertIn("pathObservedEdges", rendered)
        self.assertIn("work_ids", rendered)
        self.assertIn("else if(label==='Year')", rendered)
        self.assertIn(
            "['BidNotice','Contract','Agency','ITDomain','Year','Supplier']",
            rendered,
        )
        columns = {
            node["label"]: (node.get("properties") or {}).get("visual_column")
            for node in mode_nodes
        }
        self.assertEqual(columns["Supplier"], 0)
        self.assertEqual(columns["Contract"], 1)
        self.assertEqual(columns["Agency"], 2)
        self.assertEqual(columns["ITDomain"], 3)
        self.assertEqual(columns["Year"], 4)
        self.assertEqual(
            {edge["relationship"] for edge in mode_edges},
            {"SUPPLIER_PROJECT", "PERFORMED_FOR", "IN_IT_DOMAIN", "OBSERVED_IN_YEAR"},
        )
        observed_edges = [
            edge for edge in mode_edges if edge["relationship"] == "OBSERVED_IN_YEAR"
        ]
        self.assertTrue(observed_edges)
        self.assertTrue(
            all(
                edge["properties"]["work_ids"] == ["Contract:C"]
                for edge in observed_edges
            )
        )

    def test_business_domain_mode_builds_mirrored_project_paths(self) -> None:
        nodes = [
            {"id": "Supplier:S", "label": "Supplier", "name": "업체 S"},
            {"id": "BidNotice:L", "label": "BidNotice", "name": "AI 사업"},
            {"id": "BidNotice:R", "label": "BidNotice", "name": "보안 사업"},
            {"id": "ITDomain:AI", "label": "ITDomain", "name": "AI"},
            {"id": "ITDomain:SEC", "label": "ITDomain", "name": "보안"},
        ]
        edges = [
            {"source": "BidNotice:L", "target": "Supplier:S", "relationship": "AWARDED_TO"},
            {"source": "BidNotice:R", "target": "Supplier:S", "relationship": "AWARDED_TO"},
            {"source": "BidNotice:L", "target": "ITDomain:AI", "relationship": "IN_IT_DOMAIN"},
            {"source": "BidNotice:R", "target": "ITDomain:SEC", "relationship": "IN_IT_DOMAIN"},
        ]

        mode_nodes, mode_edges = graph_mode_relationships(
            nodes, edges, "business_domain_pattern"
        )

        self.assertEqual(
            {(node.get("properties") or {}).get("visual_column") for node in mode_nodes},
            {0, 1, 2, 3, 4},
        )
        self.assertEqual(
            [node["label"] for node in mode_nodes].count("BidNotice"), 2
        )
        self.assertEqual(
            {edge["relationship"] for edge in mode_edges},
            {"AWARDED_TO", "SUPPLIER_PROJECT", "IN_IT_DOMAIN"},
        )


if __name__ == "__main__":
    unittest.main()
