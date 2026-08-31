from datetime import date, datetime, timedelta

from app.services import nara_bid_service as service
from app.services.nara_bid_service import _base_params, _collect_matching_notices


def _raw_notice(
    number: str,
    order: str,
    *,
    service_division: str = "일반용역",
    notice_date: str = "2026-08-20 10:00:00",
    close_date: str = "2026-08-20 11:00:00",
    price: str = "100000000",
) -> dict:
    return {
        "bidNtceNo": number,
        "bidNtceOrd": order,
        "bidNtceNm": "테스트 공고",
        "dminsttNm": "인천국제공항공사",
        "ntceInsttNm": "인천국제공항공사",
        "bidNtceDt": notice_date,
        "bidClseDt": close_date,
        "ntceKindNm": "등록공고",
        "srvceDivNm": service_division,
        "presmptPrce": price,
    }


def test_base_params_passes_pps_search_conditions_to_api():
    params = _base_params(
        "secret",
        date(2026, 8, 20),
        date(2026, 8, 27),
        1,
        100,
        "클라우드",
        "인천국제공항공사",
    )

    assert params["inqryDiv"] == "1"
    assert params["inqryBgnDt"] == "202608200000"
    assert params["inqryEndDt"] == "202608272359"
    assert params["bidNtceNm"] == "클라우드"
    assert params["dminsttNm"] == "인천국제공항공사"


def test_demand_search_starts_all_first_page_jobs_concurrently():
    assert service._effective_search_workers(8, 12, demand_search=True) == 12
    assert service._effective_search_workers(8, 20, demand_search=True) == 16
    assert service._effective_search_workers(8, 12, demand_search=False) == 8


def test_demand_page_disk_cache_reuses_api_response(monkeypatch, tmp_path):
    monkeypatch.setattr(service, "_DEMAND_PAGE_CACHE_DIR", tmp_path)
    monkeypatch.setattr(service.settings, "nara_bid_search_cache_ttl_seconds", 300)
    monkeypatch.setattr(service.settings, "nara_demand_history_cache_ttl_seconds", 86400)

    calls = 0

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "response": {
                    "header": {"resultCode": "00"},
                    "body": {"totalCount": 1, "items": [_raw_notice("R26BK00000100", "000")]},
                }
            }

    class FakeClient:
        def get(self, _url, *, params):
            nonlocal calls
            calls += 1
            assert params["dminsttNm"] == "인천국제공항공사"
            return FakeResponse()

    kwargs = {
        "api_key": "secret",
        "item_type": "물품",
        "operation": service.BID_OPERATION_BY_TYPE["물품"],
        "page_no": 1,
        "rows": 999,
        "start_date": date(2026, 8, 1),
        "end_date": date(2026, 8, 31),
        "keyword": None,
        "demand_org_name": "인천국제공항공사",
        "client": FakeClient(),
    }

    first = service._fetch_bid_page(**kwargs)
    second = service._fetch_bid_page(**kwargs)

    assert calls == 1
    assert first["source"] == "nara_api"
    assert second["source"] == "demand_disk_cache"
    assert second["total_count"] == 1


def test_collect_matches_splits_service_types_and_keeps_latest_order():
    pages = [
        {
            "item_type": "서비스",
            "items": [
                _raw_notice("R26BK00000001", "000", notice_date="2026-08-21 10:00:00"),
                _raw_notice("R26BK00000001", "001", notice_date="2026-08-25 10:00:00"),
                _raw_notice("R26BK00000002", "000", service_division="기술용역"),
            ],
        }
    ]

    matches = _collect_matching_notices(
        pages,
        None,
        "인천국제공항공사",
        None,
        {"일반용역", "기술용역"},
        latest_only=True,
    )

    assert {(item["bid_notice_no"], item["bid_notice_ord"]) for item in matches} == {
        ("R26BK00000001", "001"),
        ("R26BK00000002", "000"),
    }
    assert {item["business_type"] for item in matches} == {"일반용역", "기술용역"}


def test_collect_applies_estimated_price_when_deadline_filter_is_disabled():
    pages = [
        {
            "item_type": "물품",
            "items": [
                _raw_notice("R26BK00000003", "000", close_date="2020-01-01 00:00:00", price="50000000"),
                _raw_notice("R26BK00000004", "000", price="150000000"),
            ],
        }
    ]

    matches = _collect_matching_notices(
        pages,
        None,
        None,
        None,
        {"물품"},
        min_estimated_price=10_000_000,
        max_estimated_price=100_000_000,
        exclude_closed=False,
    )

    assert [item["bid_notice_no"] for item in matches] == ["R26BK00000003"]


def test_collect_excludes_closed_notices_and_keeps_missing_deadlines():
    now = datetime.now()
    pages = [
        {
            "item_type": "일반용역",
            "items": [
                _raw_notice(
                    "R26BK00000008",
                    "000",
                    close_date=(now - timedelta(minutes=1)).isoformat(sep=" ", timespec="seconds"),
                ),
                _raw_notice(
                    "R26BK00000009",
                    "000",
                    close_date=(now + timedelta(days=1)).isoformat(sep=" ", timespec="seconds"),
                ),
                _raw_notice("R26BK00000010", "000", close_date=""),
            ],
        }
    ]

    matches = _collect_matching_notices(
        pages,
        None,
        None,
        None,
        {"일반용역"},
        exclude_closed=True,
    )

    assert [item["bid_notice_no"] for item in matches] == [
        "R26BK00000009",
        "R26BK00000010",
    ]


def test_collect_excludes_notices_below_minimum_estimated_price():
    pages = [
        {
            "item_type": "공사",
            "items": [
                _raw_notice("R26BK00000005", "000", price="49796000"),
                _raw_notice("R26BK00000006", "000", price="100000000"),
                _raw_notice("R26BK00000007", "000", price="4479023127"),
            ],
        }
    ]

    matches = _collect_matching_notices(
        pages,
        None,
        None,
        None,
        {"공사"},
        min_estimated_price=100_000_000,
    )

    assert [item["bid_notice_no"] for item in matches] == [
        "R26BK00000006",
        "R26BK00000007",
    ]


def test_search_id_reuses_filtered_results_for_next_page(monkeypatch):
    service._raw_search_cache.clear()
    service._filtered_search_cache.clear()
    service._filtered_search_id_index.clear()
    monkeypatch.setattr(service.settings, "nara_api_key", "test-key")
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
            "page_no": args[3],
            "total_count": 2,
            "items": [
                _raw_notice("R26BK00000011", "000", notice_date="2026-08-20 10:00:00"),
                _raw_notice("R26BK00000012", "000", notice_date="2026-08-21 10:00:00"),
            ],
        }

    monkeypatch.setattr(service, "_fetch_bid_page", fake_fetch)

    first = service.search_bid_notices(
        business_types=["물품"],
        start_date=date(2026, 8, 20),
        end_date=date(2026, 8, 21),
        page_no=1,
        num_of_rows=1,
    )
    second = service.search_bid_notices(
        business_types=["물품"],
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
