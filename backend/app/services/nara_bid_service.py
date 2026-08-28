from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
import math
import os
from typing import Any

import httpx

from app.config import settings

BID_OPERATION_BY_TYPE = {
    # 나라장터 화면과 같은 검색 조건이 적용되는 PPSSrch 오퍼레이션을 사용한다.
    # 일반용역/기술용역은 동일 API 응답의 srvceDivNm으로 구분한다.
    "서비스": "getBidPblancListInfoServcPPSSrch",  # 이전 클라이언트 호환
    "일반용역": "getBidPblancListInfoServcPPSSrch",
    "기술용역": "getBidPblancListInfoServcPPSSrch",
    "물품": "getBidPblancListInfoThngPPSSrch",
    "공사": "getBidPblancListInfoCnstwkPPSSrch",
    "기타": "getBidPblancListInfoEtcPPSSrch",
    "외자": "getBidPblancListInfoFrgcptPPSSrch",
}

PUBLIC_BUSINESS_TYPES = ["물품", "일반용역", "기술용역", "공사", "기타"]


def _date_param(value: date | None, suffix: str) -> str | None:
    if value is None:
        return None
    return value.strftime("%Y%m%d") + suffix


def _text(value: Any) -> str:
    return str(value or "").strip()


def _attachment_items(item: dict[str, Any]) -> list[dict[str, str]]:
    attachments: list[dict[str, str]] = []
    for idx in range(1, 11):
        name = _text(item.get(f"ntceSpecFileNm{idx}"))
        url = _text(item.get(f"ntceSpecDocUrl{idx}"))
        if name or url:
            attachments.append({"file_name": name or f"첨부파일 {idx}", "file_url": url})
    std_url = _text(item.get("stdNtceDocUrl"))
    if std_url and all(att["file_url"] != std_url for att in attachments):
        attachments.insert(0, {"file_name": "표준공고서", "file_url": std_url})
    return attachments


def _normalized_business_type(item: dict[str, Any], business_type: str) -> str:
    if business_type not in {"서비스", "일반용역", "기술용역"}:
        return business_type
    service_division = _text(item.get("srvceDivNm"))
    return "기술용역" if "기술" in service_division else "일반용역"


def normalize_bid_notice(item: dict[str, Any], business_type: str) -> dict[str, Any]:
    attachments = _attachment_items(item)
    notice_no = _text(item.get("bidNtceNo"))
    notice_ord = _text(item.get("bidNtceOrd")) or "000"
    normalized_type = _normalized_business_type(item, business_type)
    return {
        "notice_id": f"{normalized_type}:{notice_no}:{notice_ord}",
        "business_type": normalized_type,
        "bid_notice_no": notice_no,
        "bid_notice_ord": notice_ord,
        "notice_name": _text(item.get("bidNtceNm")),
        "demand_org_name": _text(item.get("dminsttNm")),
        "notice_org_name": _text(item.get("ntceInsttNm")),
        "notice_date": _text(item.get("bidNtceDt")),
        "bid_close_datetime": _text(item.get("bidClseDt")),
        "notice_status": _text(item.get("ntceKindNm")),
        "contract_method": _text(item.get("cntrctCnclsMthdNm")),
        "award_method": _text(item.get("sucsfbidMthdNm")),
        "bid_method": _text(item.get("bidMethdNm")),
        "budget_amount": _text(item.get("asignBdgtAmt")),
        "estimated_price": _text(item.get("presmptPrce")),
        "detail_url": _text(item.get("bidNtceDtlUrl") or item.get("bidNtceUrl")),
        "original_url": _text(item.get("bidNtceUrl") or item.get("bidNtceDtlUrl")),
        "attachments": attachments,
        "raw": item,
    }


def _number(value: Any) -> int | None:
    text = _text(value).replace(",", "")
    if not text:
        return None
    try:
        return int(float(text))
    except (TypeError, ValueError):
        return None


def _matches_filter(
    notice: dict[str, Any],
    keyword: str | None,
    demand_org_name: str | None,
    notice_type: str | None,
    business_types: set[str] | None = None,
    min_estimated_price: int | None = None,
    max_estimated_price: int | None = None,
    exclude_closed: bool = False,
) -> bool:
    keyword = _text(keyword).lower()
    demand_org_name = _text(demand_org_name).lower()
    notice_type = _text(notice_type)
    if keyword and keyword not in notice["notice_name"].lower():
        return False
    if demand_org_name and demand_org_name not in notice["demand_org_name"].lower():
        return False
    if notice_type and notice_type != "전체" and notice_type not in notice["notice_status"]:
        return False
    if business_types and notice["business_type"] not in business_types:
        return False
    price = _number(notice.get("estimated_price"))
    if min_estimated_price is not None and (price is None or price < min_estimated_price):
        return False
    if max_estimated_price is not None and (price is None or price > max_estimated_price):
        return False
    # 나라장터의 '입찰마감제외'는 이미 마감된 공고를 제거하는 상태 필터가
    # 아니라 조회 날짜 기준에서 입찰마감일을 제외하고 게시일자를 쓰는 옵션이다.
    # 이 서비스는 inqryDiv=1(공고 게시일)로 조회하므로 추가 행 필터는 하지 않는다.
    return True


def _sort_notice_key(notice: dict[str, Any]) -> str:
    return notice.get("notice_date") or ""


def _base_params(
    api_key: str,
    start_date: date | None,
    end_date: date | None,
    page_no: int,
    rows: int,
    keyword: str | None = None,
    demand_org_name: str | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "serviceKey": api_key,
        "pageNo": page_no,
        "numOfRows": rows,
        "type": "json",
        "inqryDiv": "1",
    }
    begin = _date_param(start_date, "0000")
    end = _date_param(end_date, "2359")
    if begin:
        params["inqryBgnDt"] = begin
    if end:
        params["inqryEndDt"] = end
    if _text(keyword):
        params["bidNtceNm"] = _text(keyword)
    if _text(demand_org_name):
        params["dminsttNm"] = _text(demand_org_name)
    return params


def _date_windows(start_date: date | None, end_date: date | None, *, max_days: int = 31) -> list[tuple[date | None, date | None]]:
    """Split long Nara date ranges into stable API-sized windows.

    The Nara bid API can return incomplete/empty results for wide ranges with
    broad keywords.  Querying smaller non-overlapping windows and merging the
    results makes "2026-05-01~2026-07-02" include the same notices that appear
    in "2026-06-25~2026-07-02".
    """
    if start_date is None or end_date is None or start_date > end_date:
        return [(start_date, end_date)]

    windows: list[tuple[date | None, date | None]] = []
    cursor = start_date
    while cursor <= end_date:
        window_end = min(cursor + timedelta(days=max_days - 1), end_date)
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(days=1)
    return windows


def _fetch_bid_page(
    api_key: str,
    item_type: str,
    operation: str,
    page_no: int,
    rows: int,
    start_date: date | None,
    end_date: date | None,
    keyword: str | None,
    demand_org_name: str | None,
) -> dict[str, Any]:
    url = f"{settings.nara_api_base_url.rstrip('/')}/{operation}"
    params = _base_params(api_key, start_date, end_date, page_no, rows, keyword, demand_org_name)
    response = httpx.get(url, params=params, timeout=settings.nara_api_timeout_seconds)
    response.raise_for_status()
    payload = response.json()
    header = payload.get("response", {}).get("header", {})
    if header.get("resultCode") not in (None, "00"):
        raise ValueError(str(header.get("resultMsg") or header.get("resultCode")))
    body = payload.get("response", {}).get("body", {})
    return {
        "item_type": item_type,
        "page_no": page_no,
        "total_count": int(body.get("totalCount") or 0),
        "items": body.get("items") or [],
    }


def _collect_matching_notices(
    pages: list[dict[str, Any]],
    keyword: str | None,
    demand_org_name: str | None,
    notice_type: str | None,
    business_types: set[str] | None = None,
    min_estimated_price: int | None = None,
    max_estimated_price: int | None = None,
    exclude_closed: bool = False,
    latest_only: bool = True,
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    seen_notice_ids: set[str] = set()
    for page in pages:
        item_type = page["item_type"]
        for raw_item in page.get("items") or []:
            notice = normalize_bid_notice(raw_item, item_type)
            if notice["notice_id"] in seen_notice_ids:
                continue
            if _matches_filter(
                notice,
                keyword,
                demand_org_name,
                notice_type,
                business_types,
                min_estimated_price,
                max_estimated_price,
                exclude_closed,
            ):
                seen_notice_ids.add(notice["notice_id"])
                matches.append(notice)
    if not latest_only:
        return matches

    latest_by_notice: dict[str, dict[str, Any]] = {}
    for notice in matches:
        key = notice.get("bid_notice_no") or notice.get("notice_id")
        current = latest_by_notice.get(key)
        notice_key = (_number(notice.get("bid_notice_ord")) or 0, notice.get("notice_date") or "")
        current_key = (
            _number(current.get("bid_notice_ord")) or 0,
            current.get("notice_date") or "",
        ) if current else (-1, "")
        if current is None or notice_key > current_key:
            latest_by_notice[key] = notice
    return list(latest_by_notice.values())


def search_bid_notices(
    *,
    keyword: str | None = None,
    demand_org_name: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    business_type: str | None = "전체",
    business_types: list[str] | None = None,
    notice_type: str | None = None,
    min_estimated_price: int | None = None,
    max_estimated_price: int | None = None,
    exclude_closed: bool = False,
    latest_only: bool = True,
    page_no: int = 1,
    num_of_rows: int = 10,
) -> dict[str, Any]:
    api_key = settings.nara_api_key or os.getenv("PUBLIC_DATA_API_KEY", "")
    if not api_key:
        raise ValueError("NARA_API_KEY 또는 PUBLIC_DATA_API_KEY를 backend/.env에 설정하세요.")

    private_requested = bool(business_types and "민간" in business_types)
    if business_types is not None:
        selected_types = [item for item in business_types if item in BID_OPERATION_BY_TYPE]
    elif not business_type or business_type == "전체":
        selected_types = list(PUBLIC_BUSINESS_TYPES)
    else:
        selected_types = [business_type]
    selected_type_set = set(selected_types)
    if "서비스" in selected_type_set:
        selected_type_set.remove("서비스")
        selected_type_set.update({"일반용역", "기술용역"})

    # 일반/기술용역은 같은 검색 API를 한 번만 호출하고 응답 필드로 다시 나눈다.
    operation_items: dict[str, str] = {}
    for item_type in selected_types:
        operation = BID_OPERATION_BY_TYPE[item_type]
        operation_items.setdefault(operation, "서비스" if "Servc" in operation else item_type)
    api_rows = 100
    max_scan_pages = max(int(settings.nara_api_max_scan_pages or 1), 1)
    max_workers = max(min(int(settings.nara_api_parallel_workers or 4), 16), 1)
    errors: list[str] = []
    if private_requested:
        errors.append(
            "민간 공고는 누리장터 민간입찰공고서비스의 별도 활용승인이 필요하여 현재 검색에서 제외되었습니다."
        )
    api_total_count = 0
    fetched_pages: list[dict[str, Any]] = []

    date_windows = _date_windows(start_date, end_date)
    first_page_jobs = [
        (item_type, operation, 1, window_start, window_end)
        for operation, item_type in operation_items.items()
        for window_start, window_end in date_windows
    ]

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(
                _fetch_bid_page, api_key, item_type, operation, api_page, api_rows,
                window_start, window_end, keyword, demand_org_name,
            ): (
                item_type,
                operation,
                api_page,
                window_start,
                window_end,
            )
            for item_type, operation, api_page, window_start, window_end in first_page_jobs
        }
        remaining_jobs: list[tuple[str, str, int, date | None, date | None]] = []
        for future in as_completed(future_map):
            item_type, operation, api_page, window_start, window_end = future_map[future]
            try:
                page = future.result()
                fetched_pages.append(page)
                total_count = int(page.get("total_count") or 0)
                api_total_count += total_count
                total_pages = max(math.ceil(total_count / api_rows), 1) if total_count else 1
                for next_page in range(2, min(total_pages, max_scan_pages) + 1):
                    remaining_jobs.append((item_type, operation, next_page, window_start, window_end))
            except Exception as exc:
                range_label = f"{window_start or '-'}~{window_end or '-'}"
                errors.append(f"{item_type} {range_label}: {exc}")

        future_map = {
            executor.submit(
                _fetch_bid_page, api_key, item_type, operation, api_page, api_rows,
                window_start, window_end, keyword, demand_org_name,
            ): (
                item_type,
                api_page,
                window_start,
                window_end,
            )
            for item_type, operation, api_page, window_start, window_end in remaining_jobs
        }
        for future in as_completed(future_map):
            item_type, api_page, window_start, window_end = future_map[future]
            try:
                fetched_pages.append(future.result())
            except Exception as exc:
                range_label = f"{window_start or '-'}~{window_end or '-'}"
                errors.append(f"{item_type} {range_label} {api_page}페이지: {exc}")

    all_matches = _collect_matching_notices(
        fetched_pages,
        keyword,
        demand_org_name,
        notice_type,
        selected_type_set,
        min_estimated_price,
        max_estimated_price,
        exclude_closed,
        latest_only,
    )
    all_matches.sort(key=_sort_notice_key, reverse=True)
    start = (page_no - 1) * num_of_rows
    end = start + num_of_rows
    notices = all_matches[start:end]

    if len(all_matches) == 0 and api_total_count > 0 and any([_text(keyword), _text(demand_org_name), _text(notice_type)]):
        errors.append(
            f"조회된 원본 {len(fetched_pages)}페이지 안에서 조건과 일치하는 공고가 없습니다. 검색 기간을 줄이거나 NARA_API_MAX_SCAN_PAGES 값을 늘려보세요."
        )

    return {
        "page_no": page_no,
        "num_of_rows": num_of_rows,
        "api_total_count": api_total_count,
        "filtered_count": len(all_matches),
        "items": notices,
        "errors": errors,
    }
