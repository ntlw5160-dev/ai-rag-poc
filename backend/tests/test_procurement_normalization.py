from __future__ import annotations

import unittest

from app.services.procurement_normalization import (
    agency_identity,
    detect_technologies,
    extract_response_items,
    parse_bid_notice_numbers,
    parse_bracket_records,
    parse_opening_company,
    split_contract_bid_notice_number,
    supplier_identity,
)
from app.services.procurement_it_classification import classify_it_text


class ProcurementNormalizationTests(unittest.TestCase):
    def test_classifies_it_as_independent_domain(self) -> None:
        result = classify_it_text("AI 기반 클라우드 통합유지보수 사업")
        self.assertTrue(result.is_it)
        self.assertEqual(result.it_category, "AI")
        self.assertEqual(result.it_categories, ["AI", "클라우드", "유지보수"])
        self.assertIn("키워드:클라우드->클라우드", result.classification_basis)

    def test_does_not_classify_general_service_as_it(self) -> None:
        result = classify_it_text("청사 환경미화 및 시설관리 용역")
        self.assertFalse(result.is_it)
        self.assertIsNone(result.it_category)

    def test_classifies_product_detail_code_without_keyword(self) -> None:
        result = classify_it_text(product_codes=["8111159901"])
        self.assertTrue(result.is_it)
        self.assertEqual(result.it_category, "SW개발")
        self.assertIn("물품·세부품명코드:8111159901->SW개발", result.classification_basis)

    def test_classifies_maintenance_product_code(self) -> None:
        result = classify_it_text(product_codes=["8111189901"])
        self.assertEqual(result.it_categories, ["유지보수"])

    def test_extracts_product_detail_code_and_name_from_raw_item(self) -> None:
        result = classify_it_text(
            raw_item={
                "dtilPrdctClsfcNo": "8111229901",
                "dtilPrdctClsfcNoNm": "소프트웨어유지및지원서비스",
            }
        )
        self.assertIn("유지보수", result.it_categories)
        self.assertIn("물품·세부품명코드:8111229901->유지보수", result.classification_basis)

    def test_classifies_industry_and_license_codes(self) -> None:
        software = classify_it_text(industry_codes=["1468"])
        telecom = classify_it_text(industry_codes=["0036"])
        self.assertEqual(software.it_categories, ["SW개발"])
        self.assertEqual(telecom.it_categories, ["네트워크"])
        self.assertIn("업종·면허코드:1468->SW개발", software.classification_basis)

    def test_extracts_nested_industry_license_from_raw_item(self) -> None:
        result = classify_it_text(
            raw_item={
                "qualification": [
                    {"lmtIndstrytyCd": "1542", "lmtIndstrytyNm": "정보보호 전문서비스 기업"}
                ]
            }
        )
        self.assertEqual(result.it_categories, ["보안"])
        self.assertTrue(any(value.startswith("업종·면허코드:1542") for value in result.classification_basis))

    def test_arbitrary_procurement_code_is_not_it(self) -> None:
        result = classify_it_text(product_codes=["9999999999"], industry_codes=["9999"])
        self.assertFalse(result.is_it)

    def test_extracts_nested_response_items(self) -> None:
        payload = {"response": {"body": {"items": {"item": [{"id": 1}, {"id": 2}]}}}}
        self.assertEqual(extract_response_items(payload), [{"id": 1}, {"id": 2}])

    def test_parses_contract_list_fields(self) -> None:
        value = "[1^대표사^공동^굿모닝아이텍(주)^홍길동^대한민국^60^^^107-86-53160]"
        records = parse_bracket_records(value)
        self.assertEqual(records[0][3], "굿모닝아이텍(주)")
        self.assertEqual(records[0][9], "107-86-53160")

    def test_normalizes_identity_keys(self) -> None:
        self.assertEqual(agency_identity(" B550928 ", "국민건강보험공단")["agency_key"], "B550928")
        self.assertEqual(supplier_identity("107-86-53160", "굿모닝아이텍(주)")["supplier_key"], "1078653160")

    def test_parses_opening_company(self) -> None:
        company = parse_opening_company("굿모닝아이텍(주)^1078653160^홍길동^123,000^99.5")
        self.assertEqual(company["name"], "굿모닝아이텍(주)")
        self.assertEqual(str(company["bid_amount"]), "123000")

    def test_detects_technologies(self) -> None:
        self.assertEqual(
            detect_technologies("생성형 AI 기반 클라우드 데이터 플랫폼 구축"),
            ["AI", "클라우드", "데이터", "시스템구축"],
        )

    def test_deduplicates_bid_notice_numbers(self) -> None:
        self.assertEqual(parse_bid_notice_numbers("A001, A002 A001"), ["A001", "A002"])

    def test_splits_contract_bid_notice_number_and_order(self) -> None:
        self.assertEqual(split_contract_bid_notice_number("2022090877200"), ("20220908772", "00"))
        self.assertEqual(split_contract_bid_notice_number("20220908772"), ("20220908772", ""))


if __name__ == "__main__":
    unittest.main()
