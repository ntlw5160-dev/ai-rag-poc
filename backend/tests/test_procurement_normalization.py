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


class ProcurementNormalizationTests(unittest.TestCase):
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
