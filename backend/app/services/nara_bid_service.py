from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import secrets
from threading import Lock
import time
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
KOREA_TIMEZONE = timezone(timedelta(hours=9))
_RAW_SEARCH_CACHE_MAX_ENTRIES = 16
_FILTERED_SEARCH_CACHE_MAX_ENTRIES = 16
_DEMAND_PAGE_CACHE_MAX_ENTRIES = 512
_DEMAND_PAGE_CACHE_DIR = Path(__file__).resolve().parents[2] / ".cache" / "nara_bid_demand_pages"
_raw_search_cache: dict[tuple[Any, ...], tuple[float, list[dict[str, Any]], int]] = {}
_raw_search_cache_lock = Lock()
_demand_page_cache_lock = Lock()
logger = logging.getLogger("uvicorn.error")


@dataclass
class _FilteredSearchCacheEntry:
    created_at: float
    search_id: str
    items: list[dict[str, Any]]
    api_total_count: int


_filtered_search_cache: dict[tuple[Any, ...], _FilteredSearchCacheEntry] = {}
_filtered_search_id_index: dict[str, tuple[Any, ...]] = {}
_filtered_search_cache_lock = Lock()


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


def _parse_bid_datetime(value: Any) -> datetime | None:
    text = _text(value)
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(KOREA_TIMEZONE).replace(tzinfo=None)
    return parsed


def _is_bid_closed(value: Any, now: datetime | None = None) -> bool:
    close_at = _parse_bid_datetime(value)
    if close_at is None:
        return False
    comparison_time = now or datetime.now(KOREA_TIMEZONE).replace(tzinfo=None)
    if comparison_time.tzinfo is not None:
        comparison_time = comparison_time.astimezone(KOREA_TIMEZONE).replace(tzinfo=None)
    return close_at <= comparison_time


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
    if exclude_closed and _is_bid_closed(notice.get("bid_close_datetime")):
        return False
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


def _demand_page_cache_key(
    *,
    operation: str,
    page_no: int,
    rows: int,
    start_date: date | None,
    end_date: date | None,
    keyword: str | None,
    demand_org_name: str,
) -> str:
    payload = {
        "base_url": settings.nara_api_base_url.rstrip("/"),
        "operation": operation,
        "page_no": page_no,
        "rows": rows,
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "keyword": _text(keyword).lower(),
        "demand_org_name": _text(demand_org_name).lower(),
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _demand_page_cache_ttl(end_date: date | None) -> int:
    normal_ttl = max(int(settings.nara_bid_search_cache_ttl_seconds or 0), 0)
    if end_date is None or end_date >= datetime.now(KOREA_TIMEZONE).date():
        return normal_ttl
    history_ttl = max(int(getattr(settings, "nara_demand_history_cache_ttl_seconds", 86400) or 0), 0)
    return max(normal_ttl, history_ttl)


def _effective_search_workers(configured_workers: int, first_page_job_count: int, *, demand_search: bool) -> int:
    configured_workers = max(min(int(configured_workers or 1), 16), 1)
    if not demand_search:
        return configured_workers
    return min(max(configured_workers, first_page_job_count), 16)


def _get_cached_demand_page(cache_key: str, *, end_date: date | None) -> dict[str, Any] | None:
    ttl_seconds = _demand_page_cache_ttl(end_date)
    if ttl_seconds <= 0:
        return None
    cache_path = _DEMAND_PAGE_CACHE_DIR / f"{cache_key}.json"
    try:
        if time.time() - cache_path.stat().st_mtime > ttl_seconds:
            cache_path.unlink(missing_ok=True)
            return None
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def _set_cached_demand_page(cache_key: str, payload: dict[str, Any]) -> None:
    try:
        with _demand_page_cache_lock:
            _DEMAND_PAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache_files = list(_DEMAND_PAGE_CACHE_DIR.glob("*.json"))
            if len(cache_files) >= _DEMAND_PAGE_CACHE_MAX_ENTRIES:
                oldest = min(cache_files, key=lambda path: path.stat().st_mtime)
                oldest.unlink(missing_ok=True)
            cache_path = _DEMAND_PAGE_CACHE_DIR / f"{cache_key}.json"
            temporary_path = cache_path.with_suffix(f".{os.getpid()}.{secrets.token_hex(4)}.tmp")
            temporary_path.write_text(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            temporary_path.replace(cache_path)
    except (OSError, TypeError, ValueError):
        logger.warning("나라장터 수요기관 디스크 캐시 저장에 실패했습니다.", exc_info=True)


def _get_cached_raw_search(
    cache_key: tuple[Any, ...],
) -> tuple[list[dict[str, Any]], int] | None:
    ttl_seconds = max(int(settings.nara_bid_search_cache_ttl_seconds or 0), 0)
    if ttl_seconds == 0:
        return None
    now = time.monotonic()
    with _raw_search_cache_lock:
        cached = _raw_search_cache.get(cache_key)
        if cached is None:
            return None
        cached_at, pages, total_count = cached
        if now - cached_at > ttl_seconds:
            _raw_search_cache.pop(cache_key, None)
            return None
        return list(pages), total_count


def _set_cached_raw_search(
    cache_key: tuple[Any, ...],
    pages: list[dict[str, Any]],
    total_count: int,
) -> None:
    if int(settings.nara_bid_search_cache_ttl_seconds or 0) <= 0:
        return
    with _raw_search_cache_lock:
        if len(_raw_search_cache) >= _RAW_SEARCH_CACHE_MAX_ENTRIES:
            oldest_key = min(_raw_search_cache, key=lambda key: _raw_search_cache[key][0])
            _raw_search_cache.pop(oldest_key, None)
        _raw_search_cache[cache_key] = (time.monotonic(), list(pages), total_count)


def _remove_filtered_cache_entry(cache_key: tuple[Any, ...]) -> None:
    entry = _filtered_search_cache.pop(cache_key, None)
    if entry is not None:
        _filtered_search_id_index.pop(entry.search_id, None)


def _get_cached_filtered_search(
    *,
    cache_key: tuple[Any, ...] | None = None,
    search_id: str | None = None,
) -> _FilteredSearchCacheEntry | None:
    ttl_seconds = max(int(settings.nara_bid_search_cache_ttl_seconds or 0), 0)
    if ttl_seconds == 0:
        return None
    now = time.monotonic()
    with _filtered_search_cache_lock:
        resolved_key = cache_key
        if search_id:
            resolved_key = _filtered_search_id_index.get(search_id)
        if resolved_key is None:
            return None
        entry = _filtered_search_cache.get(resolved_key)
        if entry is None or (search_id and entry.search_id != search_id):
            return None
        if now - entry.created_at > ttl_seconds:
            _remove_filtered_cache_entry(resolved_key)
            return None
        return entry


def _set_cached_filtered_search(
    cache_key: tuple[Any, ...],
    items: list[dict[str, Any]],
    api_total_count: int,
) -> _FilteredSearchCacheEntry | None:
    if int(settings.nara_bid_search_cache_ttl_seconds or 0) <= 0:
        return None
    entry = _FilteredSearchCacheEntry(
        created_at=time.monotonic(),
        search_id=secrets.token_urlsafe(18),
        items=list(items),
        api_total_count=api_total_count,
    )
    with _filtered_search_cache_lock:
        previous = _filtered_search_cache.get(cache_key)
        if previous is not None:
            _filtered_search_id_index.pop(previous.search_id, None)
        elif len(_filtered_search_cache) >= _FILTERED_SEARCH_CACHE_MAX_ENTRIES:
            oldest_key = min(
                _filtered_search_cache,
                key=lambda key: _filtered_search_cache[key].created_at,
            )
            _remove_filtered_cache_entry(oldest_key)
        _filtered_search_cache[cache_key] = entry
        _filtered_search_id_index[entry.search_id] = cache_key
    return entry


def _page_from_cached_search(
    entry: _FilteredSearchCacheEntry,
    *,
    page_no: int,
    num_of_rows: int,
) -> dict[str, Any]:
    start = (page_no - 1) * num_of_rows
    end = start + num_of_rows
    return {
        "search_id": entry.search_id,
        "page_no": page_no,
        "num_of_rows": num_of_rows,
        "api_total_count": entry.api_total_count,
        "filtered_count": len(entry.items),
        "items": entry.items[start:end],
        "errors": [],
    }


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
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    demand_cache_key = None
    if _text(demand_org_name):
        demand_cache_key = _demand_page_cache_key(
            operation=operation,
            page_no=page_no,
            rows=rows,
            start_date=start_date,
            end_date=end_date,
            keyword=keyword,
            demand_org_name=_text(demand_org_name),
        )
        cached_page = _get_cached_demand_page(demand_cache_key, end_date=end_date)
        if cached_page is not None:
            cached_page["source"] = "demand_disk_cache"
            return cached_page

    url = f"{settings.nara_api_base_url.rstrip('/')}/{operation}"
    params = _base_params(api_key, start_date, end_date, page_no, rows, keyword, demand_org_name)
    if client is None:
        response = httpx.get(url, params=params, timeout=settings.nara_api_timeout_seconds)
    else:
        response = client.get(url, params=params)
    response.raise_for_status()
    payload = response.json()
    header = payload.get("response", {}).get("header", {})
    if header.get("resultCode") not in (None, "00"):
        raise ValueError(str(header.get("resultMsg") or header.get("resultCode")))
    body = payload.get("response", {}).get("body", {})
    result = {
        "item_type": item_type,
        "page_no": page_no,
        "total_count": int(body.get("totalCount") or 0),
        "items": body.get("items") or [],
        "source": "nara_api",
    }
    if demand_cache_key is not None:
        _set_cached_demand_page(demand_cache_key, result)
    return result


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
    num_of_rows: int = 100,
    search_id: str | None = None,
) -> dict[str, Any]:
    search_started_at = time.perf_counter()
    if search_id:
        cached_by_id = _get_cached_filtered_search(search_id=search_id)
        if cached_by_id is not None:
            response = _page_from_cached_search(
                cached_by_id,
                page_no=page_no,
                num_of_rows=num_of_rows,
            )
            logger.info(
                "bid_search timing total=%.3fs source=search_id page=%d rows=%d filtered=%d",
                time.perf_counter() - search_started_at,
                page_no,
                num_of_rows,
                len(cached_by_id.items),
            )
            return response

    api_key = settings.nara_api_key or os.getenv("PUBLIC_DATA_API_KEY", "")
    if not api_key:
        raise ValueError("NARA_API_KEY 또는 PUBLIC_DATA_API_KEY를 backend/.env에 설정하세요.")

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
    api_rows = max(min(int(settings.nara_api_page_size or 999), 999), 100)
    max_scan_pages = max(int(settings.nara_api_max_scan_pages or 1), 1)
    max_workers = max(min(int(settings.nara_api_parallel_workers or 4), 16), 1)
    errors: list[str] = []
    api_total_count = 0
    fetched_pages: list[dict[str, Any]] = []

    date_windows = _date_windows(start_date, end_date)
    raw_cache_key = (
        settings.nara_api_base_url.rstrip("/"),
        tuple(sorted(operation_items.items())),
        tuple(date_windows),
        _text(keyword).lower(),
        _text(demand_org_name).lower(),
        api_rows,
        max_scan_pages,
    )
    filtered_cache_key = (
        raw_cache_key,
        _text(notice_type),
        tuple(sorted(selected_type_set)),
        min_estimated_price,
        max_estimated_price,
        bool(exclude_closed),
        bool(latest_only),
    )
    # 마감시각은 계속 변하므로 새 검색에서는 마감제외 결과 캐시를 재사용하지 않는다.
    # search_id로 이동하는 페이지는 동일 검색 스냅샷을 유지한다.
    cached_filtered = None if exclude_closed else _get_cached_filtered_search(cache_key=filtered_cache_key)
    if cached_filtered is not None:
        response = _page_from_cached_search(
            cached_filtered,
            page_no=page_no,
            num_of_rows=num_of_rows,
        )
        logger.info(
            "bid_search timing total=%.3fs source=filtered_cache page=%d rows=%d filtered=%d",
            time.perf_counter() - search_started_at,
            page_no,
            num_of_rows,
            len(cached_filtered.items),
        )
        return response

    raw_started_at = time.perf_counter()
    cached_search = _get_cached_raw_search(raw_cache_key)
    raw_cache_hit = cached_search is not None
    api_request_count = 0
    if cached_search is not None:
        fetched_pages, api_total_count = cached_search
    else:
        first_page_jobs = [
            (item_type, operation, 1, window_start, window_end)
            for operation, item_type in operation_items.items()
            for window_start, window_end in date_windows
        ]
        # 수요기관명 조회는 나라장터 서버의 응답시간이 길다. 첫 페이지
        # 요청을 대기열에 두지 않고(최대 16개) 동시에 시작해 총 대기시간을
        # 가장 느린 요청 한 건에 가깝게 제한한다.
        effective_workers = _effective_search_workers(
            max_workers,
            len(first_page_jobs),
            demand_search=bool(_text(demand_org_name)),
        )
        limits = httpx.Limits(
            max_connections=effective_workers,
            max_keepalive_connections=effective_workers,
        )
        with (
            httpx.Client(timeout=settings.nara_api_timeout_seconds, limits=limits) as client,
            ThreadPoolExecutor(max_workers=effective_workers) as executor,
        ):
            future_map = {
                executor.submit(
                    _fetch_bid_page, api_key, item_type, operation, api_page, api_rows,
                    window_start, window_end, keyword, demand_org_name, client,
                ): (
                    item_type,
                    operation,
                    api_page,
                    window_start,
                    window_end,
                )
                for item_type, operation, api_page, window_start, window_end in first_page_jobs
            }
            api_request_count = len(future_map)
            while future_map:
                completed, _ = wait(future_map, return_when=FIRST_COMPLETED)
                for future in completed:
                    item_type, operation, api_page, window_start, window_end = future_map.pop(future)
                    try:
                        page = future.result()
                        fetched_pages.append(page)
                        if api_page == 1:
                            total_count = int(page.get("total_count") or 0)
                            api_total_count += total_count
                            total_pages = max(math.ceil(total_count / api_rows), 1) if total_count else 1
                            for next_page in range(2, min(total_pages, max_scan_pages) + 1):
                                next_future = executor.submit(
                                    _fetch_bid_page,
                                    api_key,
                                    item_type,
                                    operation,
                                    next_page,
                                    api_rows,
                                    window_start,
                                    window_end,
                                    keyword,
                                    demand_org_name,
                                    client,
                                )
                                future_map[next_future] = (
                                    item_type,
                                    operation,
                                    next_page,
                                    window_start,
                                    window_end,
                                )
                                api_request_count += 1
                    except Exception as exc:
                        range_label = f"{window_start or '-'}~{window_end or '-'}"
                        page_label = "" if api_page == 1 else f" {api_page}페이지"
                        errors.append(f"{item_type} {range_label}{page_label}: {exc}")
        if not errors:
            _set_cached_raw_search(raw_cache_key, fetched_pages, api_total_count)

    raw_elapsed = time.perf_counter() - raw_started_at
    filter_started_at = time.perf_counter()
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
    filter_elapsed = time.perf_counter() - filter_started_at
    sort_started_at = time.perf_counter()
    all_matches.sort(key=_sort_notice_key, reverse=True)
    sort_elapsed = time.perf_counter() - sort_started_at
    start = (page_no - 1) * num_of_rows
    end = start + num_of_rows
    notices = all_matches[start:end]

    if len(all_matches) == 0 and api_total_count > 0 and any([_text(keyword), _text(demand_org_name), _text(notice_type)]):
        errors.append(
            f"조회된 원본 {len(fetched_pages)}페이지 안에서 조건과 일치하는 공고가 없습니다. 검색 기간을 줄이거나 NARA_API_MAX_SCAN_PAGES 값을 늘려보세요."
        )

    filtered_cache_entry = None
    if not errors:
        filtered_cache_entry = _set_cached_filtered_search(
            filtered_cache_key,
            all_matches,
            api_total_count,
        )

    response = {
        "search_id": filtered_cache_entry.search_id if filtered_cache_entry else None,
        "page_no": page_no,
        "num_of_rows": num_of_rows,
        "api_total_count": api_total_count,
        "filtered_count": len(all_matches),
        "items": notices,
        "errors": errors,
    }
    logger.info(
        "bid_search timing total=%.3fs source=%s api=%.3fs filter=%.3fs sort=%.3fs "
        "requests=%d pages=%d demand_disk_pages=%d raw_items=%d filtered=%d errors=%d",
        time.perf_counter() - search_started_at,
        "raw_cache" if raw_cache_hit else "nara_api",
        raw_elapsed,
        filter_elapsed,
        sort_elapsed,
        api_request_count,
        len(fetched_pages),
        sum(1 for page in fetched_pages if page.get("source") == "demand_disk_cache"),
        sum(len(page.get("items") or []) for page in fetched_pages),
        len(all_matches),
        len(errors),
    )
    return response
