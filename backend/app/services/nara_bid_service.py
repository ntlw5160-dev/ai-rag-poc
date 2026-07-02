from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
import math
import os
from typing import Any

import httpx

from app.config import settings

BID_OPERATION_BY_TYPE = {
    "서비스": "getBidPblancListInfoServc",
    "물품": "getBidPblancListInfoThng",
    "공사": "getBidPblancListInfoCnstwk",
    "외자": "getBidPblancListInfoFrgcpt",
}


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


def normalize_bid_notice(item: dict[str, Any], business_type: str) -> dict[str, Any]:
    attachments = _attachment_items(item)
    notice_no = _text(item.get("bidNtceNo"))
    notice_ord = _text(item.get("bidNtceOrd")) or "000"
    return {
        "notice_id": f"{business_type}:{notice_no}:{notice_ord}",
        "business_type": business_type,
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


def _matches_filter(notice: dict[str, Any], keyword: str | None, demand_org_name: str | None, notice_type: str | None) -> bool:
    keyword = _text(keyword).lower()
    demand_org_name = _text(demand_org_name).lower()
    notice_type = _text(notice_type)
    if keyword and keyword not in notice["notice_name"].lower():
        return False
    if demand_org_name and demand_org_name not in notice["demand_org_name"].lower():
        return False
    if notice_type and notice_type != "전체" and notice_type not in notice["notice_status"]:
        return False
    return True


def _sort_notice_key(notice: dict[str, Any]) -> str:
    return notice.get("notice_date") or ""


def _base_params(api_key: str, start_date: date | None, end_date: date | None, page_no: int, rows: int) -> dict[str, Any]:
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
) -> dict[str, Any]:
    url = f"{settings.nara_api_base_url.rstrip('/')}/{operation}"
    params = _base_params(api_key, start_date, end_date, page_no, rows)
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
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    seen_notice_ids: set[str] = set()
    for page in pages:
        item_type = page["item_type"]
        for raw_item in page.get("items") or []:
            notice = normalize_bid_notice(raw_item, item_type)
            if notice["notice_id"] in seen_notice_ids:
                continue
            if _matches_filter(notice, keyword, demand_org_name, notice_type):
                seen_notice_ids.add(notice["notice_id"])
                matches.append(notice)
    return matches


def search_bid_notices(
    *,
    keyword: str | None = None,
    demand_org_name: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    business_type: str | None = "전체",
    notice_type: str | None = None,
    page_no: int = 1,
    num_of_rows: int = 10,
) -> dict[str, Any]:
    api_key = settings.nara_api_key or os.getenv("PUBLIC_DATA_API_KEY", "")
    if not api_key:
        raise ValueError("NARA_API_KEY 또는 PUBLIC_DATA_API_KEY를 backend/.env에 설정하세요.")

    selected_types = list(BID_OPERATION_BY_TYPE) if not business_type or business_type == "전체" else [business_type]
    api_rows = 100
    max_scan_pages = max(int(settings.nara_api_max_scan_pages or 1), 1)
    max_workers = max(min(int(settings.nara_api_parallel_workers or 4), 16), 1)
    errors: list[str] = []
    api_total_count = 0
    fetched_pages: list[dict[str, Any]] = []

    date_windows = _date_windows(start_date, end_date)
    first_page_jobs = [
        (item_type, operation, 1, window_start, window_end)
        for item_type in selected_types
        for window_start, window_end in date_windows
        if (operation := BID_OPERATION_BY_TYPE.get(item_type)) is not None
    ]

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(_fetch_bid_page, api_key, item_type, operation, api_page, api_rows, window_start, window_end): (
                item_type,
                api_page,
                window_start,
                window_end,
            )
            for item_type, operation, api_page, window_start, window_end in first_page_jobs
        }
        remaining_jobs: list[tuple[str, str, int, date | None, date | None]] = []
        for future in as_completed(future_map):
            item_type, api_page, window_start, window_end = future_map[future]
            try:
                page = future.result()
                fetched_pages.append(page)
                total_count = int(page.get("total_count") or 0)
                api_total_count += total_count
                operation = BID_OPERATION_BY_TYPE[item_type]
                total_pages = max(math.ceil(total_count / api_rows), 1) if total_count else 1
                for next_page in range(2, min(total_pages, max_scan_pages) + 1):
                    remaining_jobs.append((item_type, operation, next_page, window_start, window_end))
            except Exception as exc:
                range_label = f"{window_start or '-'}~{window_end or '-'}"
                errors.append(f"{item_type} {range_label}: {exc}")

        future_map = {
            executor.submit(_fetch_bid_page, api_key, item_type, operation, api_page, api_rows, window_start, window_end): (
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

    all_matches = _collect_matching_notices(fetched_pages, keyword, demand_org_name, notice_type)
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
