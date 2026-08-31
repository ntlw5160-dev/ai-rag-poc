from datetime import date
from urllib.parse import parse_qs, urlparse

from app.services import nara_result_service as service


def _raw_result(
    number: str,
    *,
    notice_name: str = "AI 통합 플랫폼 구축",
    demand_org: str = "한국전력공사",
    company_name: str = "테스트업체",
    service_division: str = "일반용역",
    price: str = "100000000",
    open_date: str = "2026-08-28 10:00:00",
) -> dict:
    return {
        "bidNtceNo": number,
        "bidNtceOrd": "000",
        "bidNtceNm": notice_name,
        "dminsttNm": demand_org,
        "ntceInsttNm": demand_org,
        "prcbdrNm": company_name,
        "srvceDivNm": service_division,
        "presmptPrce": price,
        "opengDt": open_date,
        "opengRsltDivNm": "개찰완료",
    }


def test_result_specs_do_not_expand_notice_search_into_company_modes():
    specs = service._result_search_specs(
        notice_name="AI",
        bid_notice_no=None,
        company_name=None,
        legacy_keyword=None,
    )

    assert specs == [("notice", None, service.RESULT_OPERATION_BY_TYPE, None)]


def test_result_specs_company_search_only_uses_prospective_winner():
    specs = service._result_search_specs(
        notice_name=None,
        bid_notice_no=None,
        company_name="대륜",
        legacy_keyword=None,
    )

    assert specs == [
        ("winner", "sucsfbidEntrpsNm", service.SUCCESS_BID_OPERATION_BY_TYPE, "대륜")
    ]

    combined_specs = service._result_search_specs(
        notice_name=None,
        bid_notice_no="R26BK01644175-000",
        company_name="대륜",
        legacy_keyword=None,
    )
    assert combined_specs == [
        ("notice-number", None, service.RESULT_OPERATION_BY_TYPE, None)
    ]


def test_result_search_excludes_other_business_type_without_api_call(monkeypatch):
    service._filtered_result_cache.clear()
    service._filtered_result_id_index.clear()
    monkeypatch.setattr(service, "_result_api_key", lambda: "test-key")
    monkeypatch.setattr(service.settings, "nara_bid_search_cache_ttl_seconds", 0)

    calls = []

    def fake_fetch(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("'기타' 업무구분은 낙찰정보 API를 호출하면 안 됩니다.")

    monkeypatch.setattr(service, "_fetch_result_page", fake_fetch)

    result = service.search_bid_results(
        business_types=["기타"],
        start_date=date(2026, 8, 1),
        end_date=date(2026, 8, 28),
    )

    assert "기타" not in service.PUBLIC_RESULT_BUSINESS_TYPES
    assert calls == []
    assert result["api_total_count"] == 0
    assert result["filtered_count"] == 0


def test_company_search_issues_one_winner_request_per_type_and_window(monkeypatch):
    service._filtered_result_cache.clear()
    service._filtered_result_id_index.clear()
    monkeypatch.setattr(service, "_result_api_key", lambda: "test-key")
    monkeypatch.setattr(service.settings, "nara_api_page_size", 100)
    monkeypatch.setattr(service.settings, "nara_api_max_scan_pages", 1)
    monkeypatch.setattr(service.settings, "nara_api_parallel_workers", 2)
    monkeypatch.setattr(service.settings, "nara_bid_search_cache_ttl_seconds", 0)

    calls = []

    def fake_fetch(*args, **_kwargs):
        calls.append({"operation": args[2], "search_value": args[9], "search_field": args[10]})
        return {
            "item_type": args[1],
            "search_field": args[10],
            "page_no": args[3],
            "total_count": 1,
            "items": [_raw_result("R26BK00000021", company_name="대륜")],
        }

    monkeypatch.setattr(service, "_fetch_result_page", fake_fetch)

    result = service.search_bid_results(
        company_name="대륜",
        business_types=["일반용역"],
        start_date=date(2026, 8, 1),
        end_date=date(2026, 8, 28),
    )

    assert len(calls) == 1
    assert calls[0]["operation"] == service.SUCCESS_BID_OPERATION_BY_TYPE["일반용역"]
    assert calls[0]["search_field"] == "sucsfbidEntrpsNm"
    assert calls[0]["search_value"] == "대륜"
    assert result["filtered_count"] == 1


def test_collect_results_applies_separate_filters_and_service_type():
    pages = [
        {
            "item_type": "서비스",
            "items": [
                _raw_result("R26BK00000001", company_name="굿모닝아이텍"),
                _raw_result("R26BK00000002", company_name="다른업체", price="50000000"),
                _raw_result(
                    "R26BK00000003",
                    company_name="굿모닝아이텍",
                    service_division="기술용역",
                ),
            ],
        }
    ]

    matches = service._collect_matching_results(
        pages,
        "AI",
        "R26BK00000001",
        "한국전력",
        "굿모닝",
        business_types={"일반용역"},
        min_estimated_price=100_000_000,
        max_estimated_price=200_000_000,
    )

    assert [item["bid_notice_no"] for item in matches] == ["R26BK00000001"]
    assert matches[0]["business_type"] == "일반용역"


def test_normalize_opening_result_builds_grid_fields_and_links():
    result = service.normalize_bid_result(
        {
            "bidNtceNo": "R26BK00000123",
            "bidNtceOrd": "001",
            "bidClsfcNo": "2",
            "rbidNo": "003",
            "bidNtceNm": "(재공고) AI 분석 시스템",
            "opengDt": "2026-08-28 10:00:00",
            "prtcptCnum": "4",
            "opengCorpInfo": "테스트업체^1234567890^홍길동^45000000^99.5",
            "progrsDivCdNm": "개찰완료",
        },
        "물품",
    )

    assert result["notice_status"] == "재공고"
    assert result["bid_clsfc_no"] == "2"
    assert result["rebid_no"] == "003"
    assert result["participant_count"] == "4"
    assert result["prospective_winner_name"] == "테스트업체"
    assert result["bid_amount"] == "45000000"
    assert result["bid_rate"] == "99.5"
    assert result["progress_status"] == "개찰완료"
    assert "bidPbancNo=R26BK00000123" in result["detail_url"]
    assert "bidPbancOrd=001" in result["detail_url"]

    opening_url = urlparse(result["opening_result_url"])
    opening_params = parse_qs(opening_url.query)
    assert opening_url.path == "/link/PBOC007_01/single/"
    assert opening_params == {
        "pbancType": ["pbanc"],
        "bidPbancNo": ["R26BK00000123"],
        "bidPbancOrd": ["001"],
        "reBidNo": ["003"],
        "bidClsfNo": ["2"],
        "bidPgstCd": ["입160004"],
        "prcmBsneSeCd": ["01"],
    }


def test_normalize_opening_result_accepts_official_bid_clsf_field_name():
    result = service.normalize_bid_result(
        {
            "bidNtceNo": "R26BK01644175",
            "bidNtceOrd": "000",
            "bidClsfNo": "1",
            "rbidNo": "000",
            "bidNtceNm": "생성형 AI기반 침해대응체계 도입 및 구축",
            "progrsDivCdNm": "개찰완료",
            "prcmBsneSeCd": "05",
        },
        "일반용역",
    )

    params = parse_qs(urlparse(result["opening_result_url"]).query)
    assert result["bid_clsfc_no"] == "1"
    assert params["bidClsfNo"] == ["1"]
    assert params["prcmBsneSeCd"] == ["05"]


def test_result_api_params_forward_price_and_detail_identity():
    params = service._base_params(
        "key",
        date(2026, 8, 1),
        date(2026, 8, 28),
        1,
        100,
        notice_name="AI",
        min_estimated_price=100_000_000,
        max_estimated_price=500_000_000,
    )
    detail_params = service._detail_params("key", "R26BK00000123", "001", "003", "2", 1, 999)

    assert params["presmptPrceBgn"] == 100_000_000
    assert params["presmptPrceEnd"] == 500_000_000
    assert detail_params["bidNtceOrd"] == "001"
    assert detail_params["rbidNo"] == "003"
    assert detail_params["bidClsfcNo"] == "2"


def test_result_api_params_optimize_notice_number_and_forward_demand_org():
    number_params = service._base_params(
        "key",
        date(2026, 5, 31),
        date(2026, 8, 31),
        1,
        100,
        notice_name="AI",
        bid_notice_no="R26BK01644175-000",
        demand_org_name="한국인터넷진흥원",
        search_value="낙찰업체",
        search_field="sucsfbidEntrpsNm",
        min_estimated_price=100_000_000,
        max_estimated_price=500_000_000,
    )
    demand_params = service._base_params(
        "key",
        date(2026, 8, 1),
        date(2026, 8, 31),
        1,
        100,
        demand_org_name="한국인터넷진흥원",
    )

    assert number_params["inqryDiv"] == "3"
    assert number_params["bidNtceNo"] == "R26BK01644175"
    assert number_params["bidNtceOrd"] == "000"
    assert "inqryBgnDt" not in number_params
    assert "inqryEndDt" not in number_params
    assert "bidNtceNm" not in number_params
    assert "dminsttNm" not in number_params
    assert "sucsfbidEntrpsNm" not in number_params
    assert "presmptPrceBgn" not in number_params
    assert "presmptPrceEnd" not in number_params
    assert service._date_windows_for_search(
        "notice-number", date(2026, 5, 31), date(2026, 8, 31)
    ) == [(None, None)]
    assert demand_params["inqryDiv"] == "1"
    assert demand_params["dminsttNm"] == "한국인터넷진흥원"
    assert demand_params["inqryBgnDt"] == "202608010000"
    assert demand_params["inqryEndDt"] == "202608312359"


def test_notice_number_direct_search_never_scans_additional_pages(monkeypatch):
    service._filtered_result_cache.clear()
    service._filtered_result_id_index.clear()
    monkeypatch.setattr(service, "_result_api_key", lambda: "test-key")
    monkeypatch.setattr(service.settings, "nara_api_page_size", 100)
    monkeypatch.setattr(service.settings, "nara_api_max_scan_pages", 30)
    monkeypatch.setattr(service.settings, "nara_api_parallel_workers", 2)
    monkeypatch.setattr(service.settings, "nara_bid_search_cache_ttl_seconds", 0)

    pages = []

    def fake_fetch(*args, **_kwargs):
        pages.append(args[3])
        return {
            "item_type": args[1],
            "search_field": args[10],
            "page_no": args[3],
            # 비정상적으로 큰 totalCount가 와도 번호 직접조회는 1페이지만 처리한다.
            "total_count": 10_000,
            "items": [_raw_result("R26BK01644175")],
        }

    monkeypatch.setattr(service, "_fetch_result_page", fake_fetch)

    result = service.search_bid_results(
        bid_notice_no="R26BK01644175-000",
        business_types=["일반용역"],
        start_date=date(2026, 5, 31),
        end_date=date(2026, 8, 31),
    )

    assert pages == [1]
    assert result["filtered_count"] == 1


def test_company_result_pages_are_shared_across_company_keywords(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "_COMPANY_PAGE_CACHE_DIR", tmp_path)
    monkeypatch.setattr(service.settings, "nara_bid_search_cache_ttl_seconds", 300)
    monkeypatch.setattr(service.settings, "nara_result_company_history_cache_ttl_seconds", 86400)

    calls = []

    class FakeResponse:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {
                        "totalCount": 1,
                        "items": [_raw_result("R26BK00000031", company_name="대륜")],
                    },
                }
            }

    def fake_get(_url, *, params, timeout):
        calls.append(dict(params))
        return FakeResponse()

    monkeypatch.setattr(service.httpx, "get", fake_get)
    common = {
        "api_key": "test-key",
        "item_type": "물품",
        "operation": service.SUCCESS_BID_OPERATION_BY_TYPE["물품"],
        "page_no": 1,
        "rows": 100,
        "start_date": date(2026, 8, 1),
        "end_date": date(2026, 8, 30),
        "notice_name": None,
        "bid_notice_no": None,
        "search_field": "sucsfbidEntrpsNm",
        "demand_org_name": None,
    }

    first = service._fetch_result_page(search_value="대륜", **common)
    second = service._fetch_result_page(search_value="유크", **common)

    assert len(calls) == 1
    assert "sucsfbidEntrpsNm" not in calls[0]
    assert first["source"] == "nara_api"
    assert second["source"] == "company_disk_cache"
    assert second["search_field"] == "sucsfbidEntrpsNm"
    assert second["items"] == first["items"]


def test_company_result_page_cache_uses_longer_ttl_for_history(monkeypatch):
    monkeypatch.setattr(service.settings, "nara_bid_search_cache_ttl_seconds", 300)
    monkeypatch.setattr(service.settings, "nara_result_company_history_cache_ttl_seconds", 86400)

    assert service._company_page_cache_ttl(date(2000, 1, 1)) == 86400
    assert service._company_page_cache_ttl(service.datetime.now(service.KOREA_TIMEZONE).date()) == 300


def test_notice_number_direct_search_reuses_cache_across_ui_date_ranges(monkeypatch):
    service._filtered_result_cache.clear()
    service._filtered_result_id_index.clear()
    monkeypatch.setattr(service, "_result_api_key", lambda: "test-key")
    monkeypatch.setattr(service.settings, "nara_api_page_size", 100)
    monkeypatch.setattr(service.settings, "nara_api_max_scan_pages", 30)
    monkeypatch.setattr(service.settings, "nara_api_parallel_workers", 2)
    monkeypatch.setattr(service.settings, "nara_bid_search_cache_ttl_seconds", 300)

    api_calls = 0

    def fake_fetch(*args, **_kwargs):
        nonlocal api_calls
        api_calls += 1
        return {
            "item_type": args[1],
            "search_field": args[10],
            "page_no": args[3],
            "total_count": 1,
            "items": [_raw_result("R26BK01644175")],
        }

    monkeypatch.setattr(service, "_fetch_result_page", fake_fetch)

    first = service.search_bid_results(
        bid_notice_no="R26BK01644175-000",
        business_types=["일반용역"],
        start_date=date(2026, 5, 31),
        end_date=date(2026, 8, 31),
    )
    second = service.search_bid_results(
        bid_notice_no="R26BK01644175-000",
        business_types=["일반용역"],
        start_date=date(2026, 8, 1),
        end_date=date(2026, 8, 31),
    )

    assert first["search_id"]
    assert second["search_id"] == first["search_id"]
    assert api_calls == 1


def test_demand_search_forwards_filter_and_issues_one_request_per_type_and_window(monkeypatch):
    service._filtered_result_cache.clear()
    service._filtered_result_id_index.clear()
    monkeypatch.setattr(service, "_result_api_key", lambda: "test-key")
    monkeypatch.setattr(service.settings, "nara_api_page_size", 100)
    monkeypatch.setattr(service.settings, "nara_api_max_scan_pages", 1)
    monkeypatch.setattr(service.settings, "nara_api_parallel_workers", 2)
    monkeypatch.setattr(service.settings, "nara_bid_search_cache_ttl_seconds", 0)

    calls = []

    def fake_fetch(*args, **_kwargs):
        calls.append(
            {
                "operation": args[2],
                "demand_org_name": args[11],
                "start_date": args[5],
                "end_date": args[6],
            }
        )
        return {
            "item_type": args[1],
            "search_field": args[10],
            "page_no": args[3],
            "total_count": 1,
            "items": [_raw_result("R26BK00000022", demand_org="한국인터넷진흥원")],
        }

    monkeypatch.setattr(service, "_fetch_result_page", fake_fetch)

    result = service.search_bid_results(
        demand_org_name="한국인터넷진흥원",
        business_types=["일반용역"],
        start_date=date(2026, 8, 1),
        end_date=date(2026, 8, 28),
    )

    assert calls == [
        {
            "operation": service.RESULT_OPERATION_BY_TYPE["일반용역"],
            "demand_org_name": "한국인터넷진흥원",
            "start_date": date(2026, 8, 1),
            "end_date": date(2026, 8, 28),
        }
    ]
    assert result["filtered_count"] == 1


def test_company_and_demand_filters_match_only_displayed_columns():
    result = service.normalize_bid_result(
        {
            "bidNtceNo": "R26BK00000999",
            "bidNtceNm": "대륜 참가 AI 사업",
            "dminsttNm": "한국인터넷진흥원",
            "prcbdrNm": "실제 낙찰예정자",
            "opengEntrpsNm": "대륜 참가업체",
        },
        "일반용역",
    )

    assert service._matches_result_filters(result, company_name="실제 낙찰")
    assert not service._matches_result_filters(result, company_name="대륜")
    assert service._matches_result_filters(result, demand_org_name="인터넷진흥")
    assert not service._matches_result_filters(result, demand_org_name="조달청")


def test_collect_results_merges_duplicate_opening_and_award_rows():
    award_row = _raw_result("R26BK00000456", company_name="낙찰업체")
    award_row.update({"bidClsfcNo": "0", "rbidNo": "000", "sucsfbidAmt": "45000000"})
    opening_row = _raw_result("R26BK00000456", company_name="")
    opening_row.update(
        {
            "bidClsfcNo": "0",
            "rbidNo": "000",
            "prtcptCnum": "7",
            "opengCorpInfo": "낙찰업체^1234567890^대표^45000000^99.5",
            "progrsDivCdNm": "개찰완료",
        }
    )

    matches = service._collect_matching_results(
        [
            {"item_type": "서비스", "search_field": "sucsfbidEntrpsNm", "items": [award_row]},
            {"item_type": "서비스", "search_field": "opengEntrpsNm", "items": [opening_row]},
        ],
        "AI",
        None,
        "한국전력",
        None,
        business_types={"일반용역"},
    )

    assert len(matches) == 1
    assert matches[0]["participant_count"] == "7"
    assert matches[0]["bid_rate"] == "99.5"


def test_result_search_id_reuses_filtered_snapshot(monkeypatch):
    service._filtered_result_cache.clear()
    service._filtered_result_id_index.clear()
    monkeypatch.setattr(service, "_result_api_key", lambda: "test-key")
    monkeypatch.setattr(service.settings, "nara_api_page_size", 100)
    monkeypatch.setattr(service.settings, "nara_api_max_scan_pages", 1)
    monkeypatch.setattr(service.settings, "nara_api_parallel_workers", 2)
    monkeypatch.setattr(service.settings, "nara_bid_search_cache_ttl_seconds", 300)

    api_calls = 0

    def fake_fetch(*args, **_kwargs):
        nonlocal api_calls
        api_calls += 1
        return {
            "item_type": args[1],
            "search_field": args[10],
            "page_no": args[3],
            "total_count": 2,
            "items": [
                _raw_result("R26BK00000011", open_date="2026-08-20 10:00:00"),
                _raw_result("R26BK00000012", open_date="2026-08-21 10:00:00"),
            ],
        }

    monkeypatch.setattr(service, "_fetch_result_page", fake_fetch)

    first = service.search_bid_results(
        business_types=["일반용역"],
        start_date=date(2026, 8, 20),
        end_date=date(2026, 8, 21),
        page_no=1,
        num_of_rows=1,
    )
    second = service.search_bid_results(
        business_types=["일반용역"],
        start_date=date(2026, 8, 20),
        end_date=date(2026, 8, 21),
        page_no=2,
        num_of_rows=1,
        search_id=first["search_id"],
    )

    assert first["search_id"]
    assert second["search_id"] == first["search_id"]
    assert first["items"][0]["bid_notice_no"] == "R26BK00000012"
    assert second["items"][0]["bid_notice_no"] == "R26BK00000011"
    assert api_calls == 1
