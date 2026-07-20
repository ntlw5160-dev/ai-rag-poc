from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
import math
import os
from typing import Any

import httpx

from app.config import settings

RESULT_OPERATION_BY_TYPE = {
    "전체": "",
    "서비스": "getScsbidListSttusServc",
    "물품": "getScsbidListSttusThng",
    "공사": "getScsbidListSttusCnstwk",
    "외자": "getScsbidListSttusFrgcpt",
}


def _date_param(value: date | None, suffix: str) -> str | None:
    if value is None:
        return None
    return value.strftime("%Y%m%d") + suffix


def _text(value: Any) -> str:
    return str(value or "").strip()


def _first_text(item: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = _text(item.get(key))
        if value:
            return value
    return ""


def _date_windows(start_date: date | None, end_date: date | None, *, max_days: int = 31) -> list[tuple[date | None, date | None]]:
    if start_date is None or end_date is None or start_date > end_date:
        return [(start_date, end_date)]

    windows: list[tuple[date | None, date | None]] = []
    cursor = start_date
    while cursor <= end_date:
        window_end = min(cursor + timedelta(days=max_days - 1), end_date)
        windows.append((cursor, window_end))
        cursor = window_end + timedelta(days=1)
    return windows


def normalize_bid_result(item: dict[str, Any], business_type: str) -> dict[str, Any]:
    notice_no = _first_text(item, "bidNtceNo", "bidNo")
    notice_ord = _first_text(item, "bidNtceOrd", "bidOrd") or "000"
    notice_name = _first_text(item, "bidNtceNm", "bidNm", "bsnsNm")
    open_date = _first_text(item, "opengDt", "opengDate", "bidOpengDt", "rlOpengDt")
    award_date = _first_text(item, "sucsfbidDate", "scsbidDt", "fnlSucsfDate", "cntrctCnclsDt")
    winner_name = _first_text(item, "prcbdrNm", "sucsfbidEntrpsNm", "bidwinnrNm", "entrpsNm")
    award_amount = _first_text(item, "sucsfbidAmt", "fnlSucsfAmt", "scsbidAmt", "cntrctAmt")
    result_id = ":".join(
        [
            business_type,
            notice_no or "-",
            notice_ord or "-",
            open_date or award_date or "-",
            winner_name or "-",
            award_amount or "-",
        ]
    )
    return {
        "result_id": result_id,
        "business_type": business_type,
        "bid_notice_no": notice_no,
        "bid_notice_ord": notice_ord,
        "notice_name": notice_name,
        "demand_org_name": _first_text(item, "dminsttNm", "realDminsttNm", "orderInsttNm"),
        "notice_org_name": _first_text(item, "ntceInsttNm", "rgstTyNm", "orderInsttNm"),
        "open_date": open_date,
        "award_date": award_date,
        "contract_method": _first_text(item, "cntrctCnclsMthdNm", "cntrctMthdNm"),
        "award_method": _first_text(item, "sucsfbidMthdNm", "scsbidMthdNm"),
        "bid_method": _first_text(item, "bidMethdNm", "bidMthdNm"),
        "estimated_price": _first_text(item, "presmptPrce", "bssamt", "rsrvtnPrce"),
        "budget_amount": _first_text(item, "asignBdgtAmt", "bdgtAmt"),
        "award_amount": award_amount,
        "award_rate": _first_text(item, "sucsfbidRate", "scsbidRate", "bidRate"),
        "winner_name": winner_name,
        "winner_ceo_name": _first_text(item, "rprsntvNm", "ceoNm"),
        "winner_business_no": _first_text(item, "bizrno", "bsnmRegistNo", "entrpsBizrno"),
        "detail_url": _first_text(item, "bidNtceDtlUrl", "bidNtceUrl", "link"),
        "raw": item,
    }


def _matches_filter(result: dict[str, Any], keyword: str | None, demand_org_name: str | None) -> bool:
    keyword = _text(keyword).lower()
    demand_org_name = _text(demand_org_name).lower()
    if keyword:
        searchable = " ".join(
            [
                result.get("notice_name") or "",
                result.get("bid_notice_no") or "",
                result.get("winner_name") or "",
            ]
        ).lower()
        if keyword not in searchable:
            return False
    if demand_org_name and demand_org_name not in (result.get("demand_org_name") or "").lower():
        return False
    return True


def _sort_result_key(result: dict[str, Any]) -> str:
    return result.get("award_date") or result.get("open_date") or ""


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


def _fetch_result_page(
    api_key: str,
    item_type: str,
    operation: str,
    page_no: int,
    rows: int,
    start_date: date | None,
    end_date: date | None,
) -> dict[str, Any]:
    url = f"{settings.nara_result_api_base_url.rstrip('/')}/{operation}"
    response = httpx.get(
        url,
        params=_base_params(api_key, start_date, end_date, page_no, rows),
        timeout=settings.nara_api_timeout_seconds,
    )
    if response.status_code == 403:
        raise PermissionError(
            "나라장터 낙찰정보서비스 API 권한이 없습니다. "
            "공공데이터포털에서 '조달청_나라장터 낙찰정보서비스' 활용신청 후 "
            "승인된 서비스키를 backend/.env의 NARA_RESULT_API_KEY에 설정하세요."
        )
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


def _collect_matching_results(
    pages: list[dict[str, Any]],
    keyword: str | None,
    demand_org_name: str | None,
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    seen_result_ids: set[str] = set()
    for page in pages:
        item_type = page["item_type"]
        for raw_item in page.get("items") or []:
            result = normalize_bid_result(raw_item, item_type)
            if result["result_id"] in seen_result_ids:
                continue
            if _matches_filter(result, keyword, demand_org_name):
                seen_result_ids.add(result["result_id"])
                matches.append(result)
    return matches


def search_bid_results(
    *,
    keyword: str | None = None,
    demand_org_name: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    business_type: str | None = "전체",
    page_no: int = 1,
    num_of_rows: int = 10,
) -> dict[str, Any]:
    api_key = (
        settings.nara_result_api_key
        or os.getenv("NARA_RESULT_API_KEY", "")
        or settings.nara_api_key
        or os.getenv("PUBLIC_DATA_API_KEY", "")
    )
    if not api_key:
        raise ValueError("NARA_RESULT_API_KEY 또는 NARA_API_KEY를 backend/.env에 설정하세요.")

    selected_types = [key for key in RESULT_OPERATION_BY_TYPE if key != "전체"] if not business_type or business_type == "전체" else [business_type]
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
        if (operation := RESULT_OPERATION_BY_TYPE.get(item_type)) is not None
    ]

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        future_map = {
            executor.submit(_fetch_result_page, api_key, item_type, operation, api_page, api_rows, window_start, window_end): (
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
                operation = RESULT_OPERATION_BY_TYPE[item_type]
                total_pages = max(math.ceil(total_count / api_rows), 1) if total_count else 1
                for next_page in range(2, min(total_pages, max_scan_pages) + 1):
                    remaining_jobs.append((item_type, operation, next_page, window_start, window_end))
            except Exception as exc:
                range_label = f"{window_start or '-'}~{window_end or '-'}"
                errors.append(f"{item_type} {range_label}: {exc}")

        future_map = {
            executor.submit(_fetch_result_page, api_key, item_type, operation, api_page, api_rows, window_start, window_end): (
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

    all_matches = _collect_matching_results(fetched_pages, keyword, demand_org_name)
    errors = list(dict.fromkeys(errors))
    all_matches.sort(key=_sort_result_key, reverse=True)
    start = (page_no - 1) * num_of_rows
    end = start + num_of_rows

    return {
        "page_no": page_no,
        "num_of_rows": num_of_rows,
        "api_total_count": api_total_count,
        "filtered_count": len(all_matches),
        "items": all_matches[start:end],
        "errors": errors,
    }
