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
import re
import secrets
from threading import Lock
import time
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import settings

# 입찰결과 조회 화면은 나라장터의 "개찰결과분류조회"와 맞춘다.
# 즉 최종 낙찰 목록(getScsbidListSttus*)이 아니라 개찰결과 목록(getOpengResultListInfo*)을 조회한다.
RESULT_OPERATION_BY_TYPE = {
    "전체": "",
    "서비스": "getOpengResultListInfoServcPPSSrch",
    "용역": "getOpengResultListInfoServcPPSSrch",
    "일반용역": "getOpengResultListInfoServcPPSSrch",
    "기술용역": "getOpengResultListInfoServcPPSSrch",
    "물품": "getOpengResultListInfoThngPPSSrch",
    "공사": "getOpengResultListInfoCnstwkPPSSrch",
    "외자": "getOpengResultListInfoFrgcptPPSSrch",
}

RESULT_SEARCH_TYPES = ["서비스", "물품", "공사", "외자"]
PUBLIC_RESULT_BUSINESS_TYPES = ["물품", "일반용역", "기술용역", "공사"]

SUCCESS_BID_OPERATION_BY_TYPE = {
    "서비스": "getScsbidListSttusServcPPSSrch",
    "용역": "getScsbidListSttusServcPPSSrch",
    "일반용역": "getScsbidListSttusServcPPSSrch",
    "기술용역": "getScsbidListSttusServcPPSSrch",
    "물품": "getScsbidListSttusThngPPSSrch",
    "공사": "getScsbidListSttusCnstwkPPSSrch",
    "외자": "getScsbidListSttusFrgcptPPSSrch",
}

COMPANY_SEARCH_FIELDS = (
    # 공공데이터 낙찰정보서비스의 검색조건/응답명은 상세기능별로 조금씩 다르다.
    # 사용자가 입력한 업체명 키워드는 특정 업체명으로 하드코딩하지 않고,
    # 최종낙찰업체명/참가업체명/개찰업체명 계열 파라미터 후보에 공통 적용한다.
    ("company-success-bidder", "sucsfbidEntrpsNm"),
    ("company-final-winner", "fnlSucsfEntrpsNm"),
    ("company-participant", "prcbdrNm"),
)

RESULT_COMPANY_SEARCH_FIELDS = (
    ("result-company-success-bidder", "sucsfbidEntrpsNm"),
    ("result-company-final-winner", "fnlSucsfEntrpsNm"),
    ("result-company-participant", "prcbdrNm"),
    ("result-company-opening-bidder", "opengEntrpsNm"),
)

RAW_COMPANY_NAME_FIELDS = (
    "prcbdrNm",
    "opengEntrpsNm",
    "sucsfbidEntrpsNm",
    "sucsfbidCorpNm",
    "scsbidEntrpsNm",
    "scsbidCorpNm",
    "fnlSucsfEntrpsNm",
    "fnlSucsfCorpNm",
    "bidwinnrNm",
    "bidEntrpsNm",
    "entrpsNm",
    "corpNm",
)

OPENING_RESULT_OPERATION_BY_TYPE = {
    "서비스": "getOpengResultListInfoServc",
    "용역": "getOpengResultListInfoServc",
    "일반용역": "getOpengResultListInfoServc",
    "기술용역": "getOpengResultListInfoServc",
    "물품": "getOpengResultListInfoThng",
    "공사": "getOpengResultListInfoCnstwk",
    "외자": "getOpengResultListInfoFrgcpt",
}

OPENING_COMPLETED_OPERATION = "getOpengResultListInfoOpengCompt"
OPENING_FAILING_OPERATION = "getOpengResultListInfoFailing"
OPENING_REBID_OPERATION = "getOpengResultListInfoRebid"

_FILTERED_RESULT_CACHE_MAX_ENTRIES = 16
_COMPANY_CATALOG_CACHE_MAX_ENTRIES = 16
_COMPANY_PAGE_CACHE_MAX_ENTRIES = 512
_COMPANY_PAGE_CACHE_DIR = Path(__file__).resolve().parents[2] / ".cache" / "nara_result_company_pages"
KOREA_TIMEZONE = timezone(timedelta(hours=9))
logger = logging.getLogger("uvicorn.error")


@dataclass
class _FilteredResultCacheEntry:
    created_at: float
    search_id: str
    items: list[dict[str, Any]]
    api_total_count: int


@dataclass
class _CompanyCatalogCacheEntry:
    created_at: float
    items: list[dict[str, Any]]
    api_total_count: int


_filtered_result_cache: dict[tuple[Any, ...], _FilteredResultCacheEntry] = {}
_filtered_result_id_index: dict[str, tuple[Any, ...]] = {}
_filtered_result_cache_lock = Lock()
_company_catalog_cache: dict[tuple[Any, ...], _CompanyCatalogCacheEntry] = {}
_company_catalog_cache_lock = Lock()
_company_page_cache_lock = Lock()


def _date_param(value: date | None, suffix: str) -> str | None:
    if value is None:
        return None
    return value.strftime("%Y%m%d") + suffix


def _text(value: Any) -> str:
    return str(value or "").strip()


def _is_company_search_field(search_field: str | None) -> bool:
    return _text(search_field) in {
        "sucsfbidEntrpsNm",
        "sucsfbidCorpNm",
        "scsbidEntrpsNm",
        "scsbidCorpNm",
        "fnlSucsfEntrpsNm",
        "fnlSucsfCorpNm",
        "bidwinnrNm",
        "prcbdrNm",
        "opengEntrpsNm",
    }


def _company_page_cache_key(
    *,
    operation: str,
    page_no: int,
    rows: int,
    start_date: date | None,
    end_date: date | None,
    notice_name: str | None,
    demand_org_name: str | None,
    min_estimated_price: int | None,
    max_estimated_price: int | None,
) -> str:
    """Identify an unfiltered result page shared by every company keyword."""
    payload = {
        "base_url": settings.nara_result_api_base_url.rstrip("/"),
        "operation": operation,
        "page_no": page_no,
        "rows": rows,
        "start_date": start_date.isoformat() if start_date else None,
        "end_date": end_date.isoformat() if end_date else None,
        "notice_name": _text(notice_name).lower(),
        "demand_org_name": _text(demand_org_name).lower(),
        "min_estimated_price": min_estimated_price,
        "max_estimated_price": max_estimated_price,
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _company_page_cache_ttl(end_date: date | None) -> int:
    normal_ttl = max(int(settings.nara_bid_search_cache_ttl_seconds or 0), 0)
    if end_date is None or end_date >= datetime.now(KOREA_TIMEZONE).date():
        return normal_ttl
    history_ttl = max(
        int(getattr(settings, "nara_result_company_history_cache_ttl_seconds", 86400) or 0),
        0,
    )
    return max(normal_ttl, history_ttl)


def _get_cached_company_page(cache_key: str, *, end_date: date | None) -> dict[str, Any] | None:
    ttl_seconds = _company_page_cache_ttl(end_date)
    if ttl_seconds <= 0:
        return None
    cache_path = _COMPANY_PAGE_CACHE_DIR / f"{cache_key}.json"
    try:
        if time.time() - cache_path.stat().st_mtime > ttl_seconds:
            cache_path.unlink(missing_ok=True)
            return None
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def _set_cached_company_page(cache_key: str, payload: dict[str, Any]) -> None:
    try:
        with _company_page_cache_lock:
            _COMPANY_PAGE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            cache_files = list(_COMPANY_PAGE_CACHE_DIR.glob("*.json"))
            if len(cache_files) >= _COMPANY_PAGE_CACHE_MAX_ENTRIES:
                oldest = min(cache_files, key=lambda path: path.stat().st_mtime)
                oldest.unlink(missing_ok=True)
            cache_path = _COMPANY_PAGE_CACHE_DIR / f"{cache_key}.json"
            temporary_path = cache_path.with_suffix(f".{os.getpid()}.{secrets.token_hex(4)}.tmp")
            temporary_path.write_text(
                json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
                encoding="utf-8",
            )
            temporary_path.replace(cache_path)
    except (OSError, TypeError, ValueError):
        logger.warning("나라장터 입찰결과 업체명 디스크 캐시 저장에 실패했습니다.", exc_info=True)


def _get_cached_company_catalog(
    cache_key: tuple[Any, ...],
    *,
    end_date: date | None,
) -> _CompanyCatalogCacheEntry | None:
    ttl_seconds = _company_page_cache_ttl(end_date)
    if ttl_seconds <= 0:
        return None
    now = time.monotonic()
    with _company_catalog_cache_lock:
        cached = _company_catalog_cache.get(cache_key)
        if cached is None:
            return None
        if now - cached.created_at > ttl_seconds:
            _company_catalog_cache.pop(cache_key, None)
            return None
        return cached


def _set_cached_company_catalog(
    cache_key: tuple[Any, ...],
    items: list[dict[str, Any]],
    api_total_count: int,
) -> _CompanyCatalogCacheEntry:
    entry = _CompanyCatalogCacheEntry(
        created_at=time.monotonic(),
        items=[dict(item) for item in items],
        api_total_count=api_total_count,
    )
    with _company_catalog_cache_lock:
        if len(_company_catalog_cache) >= _COMPANY_CATALOG_CACHE_MAX_ENTRIES:
            oldest_key = min(
                _company_catalog_cache,
                key=lambda key: _company_catalog_cache[key].created_at,
            )
            _company_catalog_cache.pop(oldest_key, None)
        _company_catalog_cache[cache_key] = entry
    return entry


def _first_text(item: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = _text(item.get(key))
        if value:
            return value
    return ""


def _items_from_payload(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items = payload.get("response", {}).get("body", {}).get("items") or []
    if isinstance(items, dict):
        item = items.get("item")
        if isinstance(item, list):
            return item
        if isinstance(item, dict):
            return [item]
        return []
    if isinstance(items, list):
        return items
    return []


def _raise_nara_http_error(response: httpx.Response, *, service_label: str) -> None:
    if response.status_code == 403:
        raise PermissionError(
            "나라장터 낙찰정보서비스 API 권한이 없습니다. "
            "공공데이터포털에서 조달청_나라장터 낙찰정보서비스 활용신청 후 승인된 인증키를 "
            "backend/.env의 NARA_RESULT_API_KEY에 설정하세요."
        )
    if response.status_code == 429:
        raise RuntimeError(
            f"{service_label} API 호출량이 많아 일시 제한되었습니다. "
            "잠시 후 다시 조회하거나 기간/업무구분을 좁혀주세요."
        )
    if response.status_code >= 500:
        raise RuntimeError(
            f"{service_label} API 서버가 일시적으로 불안정합니다({response.status_code}). "
            "잠시 후 다시 조회해주세요."
        )
    response.raise_for_status()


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


def _date_windows_for_search(search_label: str, start_date: date | None, end_date: date | None) -> list[tuple[date | None, date | None]]:
    # 공고번호는 inqryDiv=3 직접조회이므로 기간별로 같은 번호를 반복 호출할
    # 필요가 없다. 번호 검색은 업무구분별 한 번만 요청한다.
    if search_label == "notice-number":
        return [(None, None)]
    # Nara result APIs can miss rows when a long date range and a filter are
    # combined. Split date-based searches into monthly windows.
    return _date_windows(start_date, end_date)


def _split_bid_notice_identity(value: str | None) -> tuple[str, str]:
    """Split a displayed notice number into API notice number and order."""
    value = _text(value)
    match = re.fullmatch(r"(.+)-(\d{2,3})", value)
    if match:
        return match.group(1), match.group(2)
    return value, ""


def _normalized_result_business_type(item: dict[str, Any], business_type: str) -> str:
    if business_type not in {"서비스", "용역", "일반용역", "기술용역"}:
        return business_type
    service_division = _first_text(item, "srvceDivNm", "srvceDivCdNm", "serviceDivNm")
    return "기술용역" if "기술" in service_division else "일반용역"


def _notice_detail_url(notice_no: str, notice_ord: str) -> str:
    if not notice_no:
        return ""
    query = urlencode({"bidPbancNo": notice_no, "bidPbancOrd": notice_ord or "000"})
    return f"https://www.g2b.go.kr/link/PNPE027_01/single/?{query}"


def _opening_result_detail_url(
    notice_no: str,
    notice_ord: str,
    bid_clsfc_no: str,
    rebid_no: str,
    business_type: str,
    progress_status: str,
    *,
    business_code: str = "",
    progress_code: str = "",
) -> str:
    """Build the public G2B ``개찰결과`` deep link.

    PBOC007_01 expects the same flat parameters that the official notice-detail
    screen wraps in its popup request.  ``pbancType=pbanc`` is essential; without
    it the page treats the request as a classification-list transition and does
    not load the requested opening result.
    """
    if not notice_no:
        return ""

    resolved_business_code = business_code or {
        "물품": "01",
        "외자": "02",
        "서비스": "05",
        "용역": "05",
        "일반용역": "05",
        "기술용역": "05",
        "공사": "07",
    }.get(business_type, "")
    resolved_progress_code = progress_code or {
        "개찰완료": "입160004",
        "유찰": "입160005",
        "재입찰": "입160006",
        "입찰취소": "입160012",
        "취소": "입160012",
    }.get(progress_status, "")

    params = {
        "pbancType": "pbanc",
        "bidPbancNo": notice_no,
        "bidPbancOrd": notice_ord or "000",
        "reBidNo": rebid_no or "000",
        "bidClsfNo": bid_clsfc_no or "0",
    }
    if resolved_progress_code:
        params["bidPgstCd"] = resolved_progress_code
    if resolved_business_code:
        params["prcmBsneSeCd"] = resolved_business_code
    return f"https://www.g2b.go.kr/link/PBOC007_01/single/?{urlencode(params)}"


def _notice_status(item: dict[str, Any], notice_name: str) -> str:
    status = _first_text(
        item,
        "ntceKindNm",
        "bidNtceKindNm",
        "bidNtceSttusNm",
        "bidNtceSttusCdNm",
    )
    if status:
        return status
    compact_name = notice_name.replace(" ", "")
    for keyword in ("취소공고", "변경공고", "정정공고", "재공고"):
        if keyword in compact_name:
            return keyword
    return "등록공고"


def _opening_company_summary(item: dict[str, Any]) -> dict[str, str]:
    """Parse the first-ranked bidder embedded in opening-list responses."""
    value = _first_text(item, "opengCorpInfo", "opengEntrpsInfo")
    if not value:
        return {}
    first_line = next(
        (part.strip() for part in re.split(r"<br\s*/?>|\r?\n", value, flags=re.IGNORECASE) if part.strip()),
        "",
    )
    fields = [part.strip() for part in first_line.split("^")]
    return {
        "name": fields[0] if len(fields) > 0 else "",
        "business_no": fields[1] if len(fields) > 1 else "",
        "ceo_name": fields[2] if len(fields) > 2 else "",
        "amount": fields[3] if len(fields) > 3 else "",
        "rate": fields[4] if len(fields) > 4 else "",
    }


def normalize_bid_result(item: dict[str, Any], business_type: str) -> dict[str, Any]:
    notice_no = _first_text(item, "bidNtceNo", "bidNo")
    notice_ord = _first_text(item, "bidNtceOrd", "bidOrd", "bidNtceOdr") or "000"
    notice_name = _first_text(item, "bidNtceNm", "bidNm", "bsnsNm")
    open_date = _first_text(item, "opengDt", "opengDate", "bidOpengDt", "rlOpengDt")
    award_date = _first_text(item, "sucsfbidDate", "scsbidDt", "fnlSucsfDate", "cntrctCnclsDt")
    winner_name = _first_text(
        item,
        "prcbdrNm",
        "sucsfbidEntrpsNm",
        "sucsfbidCorpNm",
        "fnlSucsfEntrpsNm",
        "fnlSucsfCorpNm",
        "bidwinnrNm",
        "bidEntrpsNm",
        "opengEntrpsNm",
        "corpNm",
        "entrpsNm",
    )
    award_amount = _first_text(item, "sucsfbidAmt", "fnlSucsfAmt", "scsbidAmt", "cntrctAmt")
    result_status = _first_text(item, "opengRsltDivNm", "opengResultDivNm", "bidResultNm", "bidRsltNm", "bidPrcsStatNm", "progrsDivCdNm")
    progress_status = _first_text(item, "progrsDivCdNm", "opengRsltDivNm", "opengResultDivNm") or result_status
    opening_company = _opening_company_summary(item)
    winner_name = winner_name or opening_company.get("name", "")
    award_amount = award_amount or opening_company.get("amount", "")
    award_rate = _first_text(item, "sucsfbidRate", "scsbidRate", "bidRate") or opening_company.get("rate", "")
    rebid_no = _first_text(item, "rbidNo", "rebidNo") or "000"
    bid_clsfc_no = _first_text(item, "bidClsfcNo", "bidClsfNo", "bidClassNo") or "0"
    normalized_type = _normalized_result_business_type(item, business_type)
    result_id = ":".join(
        [
            normalized_type,
            notice_no or "-",
            notice_ord or "-",
            bid_clsfc_no,
            rebid_no,
        ]
    )
    detail_url = _first_text(item, "bidNtceDtlUrl", "bidNtceUrl", "link") or _notice_detail_url(notice_no, notice_ord)
    opening_result_url = _first_text(
        item,
        "opengRsltDtlUrl",
        "opengResultDtlUrl",
        "bidOpengRsltUrl",
        "opengRsltUrl",
    ) or _opening_result_detail_url(
        notice_no,
        notice_ord,
        bid_clsfc_no,
        rebid_no,
        normalized_type,
        progress_status,
        business_code=_first_text(item, "prcmBsneSeCd", "bsnsDivCd"),
        progress_code=_first_text(item, "bidPgstCd", "bidPrcsStatCd"),
    )
    return {
        "result_id": result_id,
        "business_type": normalized_type,
        "bid_notice_no": notice_no,
        "bid_notice_ord": notice_ord,
        "bid_clsfc_no": bid_clsfc_no,
        "rebid_no": rebid_no,
        "notice_status": _notice_status(item, notice_name),
        "notice_name": notice_name,
        "demand_org_name": _first_text(item, "dminsttNm", "realDminsttNm", "orderInsttNm"),
        "notice_org_name": _first_text(item, "ntceInsttNm", "rgstTyNm", "orderInsttNm"),
        "open_date": open_date,
        "award_date": award_date,
        "result_status": result_status,
        "progress_status": progress_status,
        "contract_method": _first_text(item, "cntrctCnclsMthdNm", "cntrctMthdNm"),
        "award_method": _first_text(item, "sucsfbidMthdNm", "scsbidMthdNm"),
        "bid_method": _first_text(item, "bidMethdNm", "bidMthdNm"),
        "estimated_price": _first_text(item, "presmptPrce", "bssamt", "rsrvtnPrce", "rsrvtnPrceRngBgnRate"),
        "budget_amount": _first_text(item, "asignBdgtAmt", "bdgtAmt"),
        "award_amount": award_amount,
        "award_rate": award_rate,
        "participant_count": _first_text(item, "prtcptCnum", "participantCount", "prtcptCnt"),
        "prospective_winner_name": opening_company.get("name", "") or winner_name,
        "bid_amount": opening_company.get("amount", "") or award_amount,
        "bid_rate": opening_company.get("rate", "") or award_rate,
        "winner_name": winner_name,
        "winner_ceo_name": _first_text(item, "rprsntvNm", "ceoNm") or opening_company.get("ceo_name", ""),
        "winner_business_no": _first_text(item, "bizrno", "bsnmRegistNo", "entrpsBizrno") or opening_company.get("business_no", ""),
        "detail_url": detail_url,
        "opening_result_url": opening_result_url,
        "raw": item,
    }


def _result_api_key() -> str:
    return (
        settings.nara_result_api_key
        or os.getenv("NARA_RESULT_API_KEY", "")
        or settings.data_go_kr_service_key
        or os.getenv("DATA_GO_KR_SERVICE_KEY", "")
        or settings.nara_api_key
        or os.getenv("PUBLIC_DATA_API_KEY", "")
    )


def _pick_int(value: str) -> int | None:
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    if not digits:
        return None
    try:
        return int(digits)
    except ValueError:
        return None


def _remove_filtered_result_cache_entry(cache_key: tuple[Any, ...]) -> None:
    entry = _filtered_result_cache.pop(cache_key, None)
    if entry is not None:
        _filtered_result_id_index.pop(entry.search_id, None)


def _get_cached_filtered_results(
    *,
    cache_key: tuple[Any, ...] | None = None,
    search_id: str | None = None,
) -> _FilteredResultCacheEntry | None:
    ttl_seconds = max(int(settings.nara_bid_search_cache_ttl_seconds or 0), 0)
    if ttl_seconds == 0:
        return None
    now = time.monotonic()
    with _filtered_result_cache_lock:
        resolved_key = _filtered_result_id_index.get(search_id) if search_id else cache_key
        if resolved_key is None:
            return None
        entry = _filtered_result_cache.get(resolved_key)
        if entry is None or (search_id and entry.search_id != search_id):
            return None
        if now - entry.created_at > ttl_seconds:
            _remove_filtered_result_cache_entry(resolved_key)
            return None
        return entry


def _set_cached_filtered_results(
    cache_key: tuple[Any, ...],
    items: list[dict[str, Any]],
    api_total_count: int,
) -> _FilteredResultCacheEntry | None:
    if int(settings.nara_bid_search_cache_ttl_seconds or 0) <= 0:
        return None
    entry = _FilteredResultCacheEntry(
        created_at=time.monotonic(),
        search_id=secrets.token_urlsafe(18),
        items=list(items),
        api_total_count=api_total_count,
    )
    with _filtered_result_cache_lock:
        previous = _filtered_result_cache.get(cache_key)
        if previous is not None:
            _filtered_result_id_index.pop(previous.search_id, None)
        elif len(_filtered_result_cache) >= _FILTERED_RESULT_CACHE_MAX_ENTRIES:
            oldest_key = min(
                _filtered_result_cache,
                key=lambda key: _filtered_result_cache[key].created_at,
            )
            _remove_filtered_result_cache_entry(oldest_key)
        _filtered_result_cache[cache_key] = entry
        _filtered_result_id_index[entry.search_id] = cache_key
    return entry


def _page_from_cached_results(
    entry: _FilteredResultCacheEntry,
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
        "items": [dict(item) for item in entry.items[start:end]],
        "errors": [],
    }


def _normalize_result_reason(participant: dict[str, Any], winner_name: str | None) -> str:
    status = participant.get("result_status") or ""
    note = participant.get("note") or ""
    rank_text = participant.get("rank") or ""
    company_name = participant.get("company_name") or ""
    winner_name = _text(winner_name)

    if status:
        return status
    if winner_name and company_name and winner_name == company_name:
        return "낙찰/선정"
    for keyword in ("무효", "실격", "부적격", "취소", "제외", "포기"):
        if keyword in note:
            return note
    rank_no = _pick_int(rank_text)
    if rank_no == 1:
        return "1순위 또는 낙찰 후보"
    if rank_no and rank_no > 1:
        return f"{rank_no}순위로 낙찰자보다 후순위"
    if note:
        return note
    return "공식 응답에 탈락 사유 없음 - 순위/비고 확인 필요"


def normalize_opening_participant(item: dict[str, Any], winner_name: str | None = None) -> dict[str, Any]:
    company_name = _first_text(
        item,
        "prcbdrNm",
        "bidEntrpsNm",
        "opengEntrpsNm",
        "entrpsNm",
        "sucsfbidEntrpsNm",
        "opengCorpNm",
        "corpNm",
    )
    amount = _first_text(item, "bidprcAmt", "bidAmt", "tndrAmt", "sucsfbidAmt", "fnlSucsfAmt", "opengAmt")
    rank = _first_text(item, "opengRank", "rank", "bidRank", "bidOpenRank", "opengOrder")
    note = _first_text(item, "rmrk", "rmark", "bidNtceCn", "opengRsn", "failRsn", "failingRsn", "etc")
    result_status = _first_text(item, "sucsfbidYn", "fnlSucsfYn", "opengRsltNm", "bidRsltNm", "bidResultNm")
    participant = {
        "rank": rank,
        "company_name": company_name,
        "business_no": _first_text(
            item,
            "prcbdrBizno",
            "prcbdrBizrno",
            "bizrno",
            "bsnmRegistNo",
            "entrpsBizrno",
            "opengEntrpsBizrno",
        ),
        "ceo_name": _first_text(item, "rprsntvNm", "ceoNm", "rpstNm"),
        "bid_amount": amount,
        "bid_rate": _first_text(item, "bidRate", "bidprcRate", "sucsfbidRate", "scsbidRate", "tndrRate"),
        "bid_datetime": _first_text(item, "bidDt", "bidDate", "bidInputDt", "tndrDt", "opengDt"),
        "result_status": result_status,
        "note": note,
        "raw": item,
    }
    participant["loss_reason"] = _normalize_result_reason(participant, winner_name)
    return participant


def _detail_params(
    api_key: str,
    bid_notice_no: str,
    bid_notice_ord: str | None,
    rebid_no: str | None,
    bid_clsfc_no: str | None,
    page_no: int,
    rows: int,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "serviceKey": api_key,
        "pageNo": page_no,
        "numOfRows": rows,
        "type": "json",
        "inqryDiv": "2",
        "bidNtceNo": bid_notice_no,
    }
    if bid_notice_ord:
        params["bidNtceOrd"] = bid_notice_ord
    if rebid_no:
        params["rbidNo"] = rebid_no
    if bid_clsfc_no:
        params["bidClsfcNo"] = bid_clsfc_no
    return params


def _fetch_detail_items(
    api_key: str,
    operation: str,
    bid_notice_no: str,
    bid_notice_ord: str | None = None,
    rebid_no: str | None = None,
    bid_clsfc_no: str | None = None,
    *,
    rows: int = 999,
) -> dict[str, Any]:
    url = f"{settings.nara_result_api_base_url.rstrip('/')}/{operation}"
    response = httpx.get(
        url,
        params=_detail_params(api_key, bid_notice_no, bid_notice_ord, rebid_no, bid_clsfc_no, 1, rows),
        timeout=settings.nara_api_timeout_seconds,
    )
    _raise_nara_http_error(response, service_label="나라장터 상세조회")
    payload = response.json()
    header = payload.get("response", {}).get("header", {})
    if header.get("resultCode") not in (None, "00"):
        raise ValueError(str(header.get("resultMsg") or header.get("resultCode")))
    body = payload.get("response", {}).get("body", {})
    return {
        "total_count": int(body.get("totalCount") or 0),
        "items": _items_from_payload(payload),
    }


def _dedupe_participants(participants: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for participant in participants:
        key = (
            participant.get("company_name") or "",
            participant.get("business_no") or "",
            participant.get("bid_amount") or "",
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(participant)
    return unique


def get_bid_opening_details(
    *,
    bid_notice_no: str,
    bid_notice_ord: str | None = None,
    rebid_no: str | None = None,
    bid_clsfc_no: str | None = None,
    business_type: str | None = None,
    winner_name: str | None = None,
) -> dict[str, Any]:
    api_key = _result_api_key()
    if not api_key:
        raise ValueError("NARA_RESULT_API_KEY 또는 NARA_API_KEY를 backend/.env에 설정하세요.")
    if not _text(bid_notice_no):
        raise ValueError("입찰공고번호가 필요합니다.")

    errors: list[str] = []
    completed_items: list[dict[str, Any]] = []
    opening_items: list[dict[str, Any]] = []
    failing_items: list[dict[str, Any]] = []
    rebid_items: list[dict[str, Any]] = []

    try:
        completed_items.extend(
            _fetch_detail_items(
                api_key, OPENING_COMPLETED_OPERATION, bid_notice_no, bid_notice_ord, rebid_no, bid_clsfc_no
            ).get("items") or []
        )
    except Exception as exc:
        errors.append(f"개찰완료 조회 실패: {exc}")

    operation = OPENING_RESULT_OPERATION_BY_TYPE.get(business_type or "")
    if operation and not completed_items:
        try:
            opening_items.extend(
                _fetch_detail_items(api_key, operation, bid_notice_no, bid_notice_ord, rebid_no, bid_clsfc_no).get("items") or []
            )
        except Exception as exc:
            errors.append(f"개찰결과 조회 실패: {exc}")

    if not completed_items and not opening_items:
        for label, operation, target in [
            ("유찰", OPENING_FAILING_OPERATION, failing_items),
            ("재입찰", OPENING_REBID_OPERATION, rebid_items),
        ]:
            try:
                target.extend(
                    _fetch_detail_items(api_key, operation, bid_notice_no, bid_notice_ord, rebid_no, bid_clsfc_no).get("items") or []
                )
            except Exception as exc:
                errors.append(f"{label} 조회 실패: {exc}")

    raw_participant_items = completed_items or opening_items
    participants = _dedupe_participants(
        [
            normalize_opening_participant(item, winner_name=winner_name)
            for item in raw_participant_items
            if _first_text(item, "prcbdrNm", "bidEntrpsNm", "opengEntrpsNm", "entrpsNm", "sucsfbidEntrpsNm", "sucsfbidCorpNm", "corpNm")
            or _first_text(item, "bidprcAmt", "bidAmt", "tndrAmt", "sucsfbidAmt", "fnlSucsfAmt")
        ]
    )

    failure_reasons = [
        _first_text(item, "failingRsn", "failRsn", "opengRsn", "rmrk", "rmark")
        for item in failing_items
    ]
    rebid_reasons = [
        _first_text(item, "rbidRsn", "rebidRsn", "opengRsn", "rmrk", "rmark")
        for item in rebid_items
    ]

    return {
        "bid_notice_no": bid_notice_no,
        "bid_notice_ord": bid_notice_ord,
        "bid_clsfc_no": bid_clsfc_no,
        "rebid_no": rebid_no,
        "participant_count": len(participants),
        "participants": participants,
        "failure_reasons": [reason for reason in dict.fromkeys(failure_reasons) if reason],
        "rebid_reasons": [reason for reason in dict.fromkeys(rebid_reasons) if reason],
        "errors": list(dict.fromkeys(errors)),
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
                result.get("matched_company_name") or "",
            ]
        ).lower()
        if keyword not in searchable:
            return False
    if demand_org_name and demand_org_name not in (result.get("demand_org_name") or "").lower():
        return False
    return True


def _matches_result_filters(
    result: dict[str, Any],
    *,
    notice_name: str | None = None,
    bid_notice_no: str | None = None,
    demand_org_name: str | None = None,
    company_name: str | None = None,
    business_types: set[str] | None = None,
    min_estimated_price: int | None = None,
    max_estimated_price: int | None = None,
    legacy_keyword: str | None = None,
) -> bool:
    if _text(notice_name).lower() not in _text(result.get("notice_name")).lower():
        return False
    requested_no = "".join(ch for ch in _text(bid_notice_no).lower() if ch.isalnum())
    actual_no = "".join(
        ch
        for ch in f"{_text(result.get('bid_notice_no'))}{_text(result.get('bid_notice_ord'))}".lower()
        if ch.isalnum()
    )
    if requested_no and requested_no not in actual_no:
        return False
    if _text(demand_org_name).lower() not in _text(result.get("demand_org_name")).lower():
        return False
    if _text(company_name):
        # 화면의 "업체명" 조건은 결과 표의 "낙찰예정자" 한 컬럼에만
        # 대응한다. 참가업체/개찰업체/원문 전체 값으로 범위를 넓히지 않는다.
        prospective_winner = _text(result.get("prospective_winner_name") or result.get("winner_name"))
        if _text(company_name).lower() not in prospective_winner.lower():
            return False
    if business_types and _text(result.get("business_type")) not in business_types:
        return False
    price = _pick_int(result.get("estimated_price") or result.get("budget_amount") or "")
    # PPSSrch applies presmptPrceBgn/End upstream. Some opening-list responses
    # omit presmptPrce, so compare locally only when a price is present.
    if min_estimated_price is not None and price is not None and price < min_estimated_price:
        return False
    if max_estimated_price is not None and price is not None and price > max_estimated_price:
        return False
    if _text(legacy_keyword) and not _matches_filter(result, legacy_keyword, None):
        return False
    return True


def _raw_item_matches_keyword(item: dict[str, Any], keyword: str | None) -> bool:
    keyword = _text(keyword).lower()
    if not keyword:
        return False
    return keyword in " ".join(_text(value) for value in item.values()).lower()


def _raw_company_name_match(
    item: dict[str, Any],
    keyword: str | None,
    *,
    fallback_any_value: bool = False,
) -> str:
    keyword = _text(keyword).lower()
    if not keyword:
        return ""
    for field in RAW_COMPANY_NAME_FIELDS:
        value = _text(item.get(field))
        if value and keyword in value.lower():
            return value
    if fallback_any_value:
        for value in item.values():
            value = _text(value)
            if value and keyword in value.lower():
                return value
    return ""


def _matches_demand_filter(result: dict[str, Any], demand_org_name: str | None) -> bool:
    demand_org_name = _text(demand_org_name).lower()
    if not demand_org_name:
        return True
    return demand_org_name in (result.get("demand_org_name") or "").lower()


def _matches_participant_keyword(participant: dict[str, Any], keyword: str) -> bool:
    keyword = _text(keyword).lower()
    if not keyword:
        return False
    searchable = " ".join(
        [
            participant.get("company_name") or "",
            participant.get("business_no") or "",
            participant.get("ceo_name") or "",
            participant.get("result_status") or "",
            participant.get("loss_reason") or "",
            participant.get("note") or "",
        ]
    ).lower()
    return keyword in searchable


def _attach_participant_keyword_match(api_key: str, result: dict[str, Any], keyword: str) -> bool:
    if not _text(keyword) or not result.get("bid_notice_no"):
        return False

    raw_participant_items: list[dict[str, Any]] = []
    try:
        raw_participant_items.extend(
            _fetch_detail_items(
                api_key,
                OPENING_COMPLETED_OPERATION,
                result["bid_notice_no"],
                result.get("bid_notice_ord"),
                result.get("rebid_no"),
                result.get("bid_clsfc_no"),
            ).get("items")
            or []
        )
    except Exception:
        raw_participant_items = []

    if not raw_participant_items:
        operation = OPENING_RESULT_OPERATION_BY_TYPE.get(result.get("business_type") or "")
        if operation:
            try:
                raw_participant_items.extend(
                    _fetch_detail_items(
                        api_key,
                        operation,
                        result["bid_notice_no"],
                        result.get("bid_notice_ord"),
                        result.get("rebid_no"),
                        result.get("bid_clsfc_no"),
                    ).get("items")
                    or []
                )
            except Exception:
                raw_participant_items = []

    participants = _dedupe_participants(
        [
            normalize_opening_participant(item, winner_name=result.get("winner_name"))
            for item in raw_participant_items
            if _first_text(item, "prcbdrNm", "bidEntrpsNm", "opengEntrpsNm", "entrpsNm", "sucsfbidEntrpsNm", "sucsfbidCorpNm", "corpNm")
            or _first_text(item, "bidprcAmt", "bidAmt", "tndrAmt", "sucsfbidAmt", "fnlSucsfAmt")
        ]
    )

    for participant in participants:
        if not _matches_participant_keyword(participant, keyword):
            continue

        result["matched_company_name"] = participant.get("company_name")
        result["matched_company_business_no"] = participant.get("business_no")
        result["matched_company_bid_amount"] = participant.get("bid_amount")
        result["matched_company_bid_rate"] = participant.get("bid_rate")
        result["matched_company_status"] = participant.get("loss_reason") or participant.get("result_status")
        result["matched_company_rank"] = participant.get("rank")
        result["matched_company_note"] = participant.get("note")
        return True

    return False


def _sort_result_key(result: dict[str, Any]) -> str:
    return result.get("open_date") or result.get("award_date") or ""


def _base_params(
    api_key: str,
    start_date: date | None,
    end_date: date | None,
    page_no: int,
    rows: int,
    *,
    notice_name: str | None = None,
    bid_notice_no: str | None = None,
    search_value: str | None = None,
    search_field: str | None = None,
    demand_org_name: str | None = None,
    min_estimated_price: int | None = None,
    max_estimated_price: int | None = None,
) -> dict[str, Any]:
    direct_notice_no, direct_notice_ord = _split_bid_notice_identity(bid_notice_no)
    params: dict[str, Any] = {
        "serviceKey": api_key,
        "pageNo": page_no,
        "numOfRows": rows,
        "type": "json",
        # 화면의 공고기간은 공고일 기준(1), 공고번호가 있으면 번호 직접조회(3)로 요청한다.
        "inqryDiv": "3" if direct_notice_no else "1",
    }
    if direct_notice_no:
        # 공고번호는 가장 선택도가 높은 단건 조건이다. 다른 조건을 함께
        # 전송하면 API가 번호 직접조회를 일반 조건검색처럼 처리할 수 있으므로
        # 번호/차수만 요청하고 나머지는 정규화된 결과에서 후처리한다.
        params["bidNtceNo"] = direct_notice_no
        if direct_notice_ord:
            params["bidNtceOrd"] = direct_notice_ord
        return params

    if not direct_notice_no:
        begin = _date_param(start_date, "0000")
        end = _date_param(end_date, "2359")
        if begin:
            params["inqryBgnDt"] = begin
        if end:
            params["inqryEndDt"] = end
    if _text(notice_name):
        params["bidNtceNm"] = _text(notice_name)
    if _text(search_value) and search_field and not search_field.startswith("__"):
        params[search_field] = _text(search_value)
    if _text(demand_org_name):
        params["dminsttNm"] = _text(demand_org_name)
    if min_estimated_price is not None:
        params["presmptPrceBgn"] = min_estimated_price
    if max_estimated_price is not None:
        params["presmptPrceEnd"] = max_estimated_price
    return params


def _keyword_search_specs(keyword: str | None) -> list[tuple[str, str | None, dict[str, str]]]:
    if not _text(keyword):
        return [("all", None, RESULT_OPERATION_BY_TYPE)]
    return [
        ("notice", "bidNtceNm", RESULT_OPERATION_BY_TYPE),
        # Search by the same user keyword against the API fields that can hold
        # bidder/winner company names. Do not broad-scan every notice and then
        # call detail APIs for each candidate: that path times out on yearly
        # ranges and also hits public-data throttling.
        ("winner", "sucsfbidEntrpsNm", SUCCESS_BID_OPERATION_BY_TYPE),
        ("winner-corp", "sucsfbidCorpNm", SUCCESS_BID_OPERATION_BY_TYPE),
        ("scsbid-winner", "scsbidEntrpsNm", SUCCESS_BID_OPERATION_BY_TYPE),
        ("scsbid-winner-corp", "scsbidCorpNm", SUCCESS_BID_OPERATION_BY_TYPE),
        ("final-winner", "fnlSucsfEntrpsNm", SUCCESS_BID_OPERATION_BY_TYPE),
        ("final-winner-corp", "fnlSucsfCorpNm", SUCCESS_BID_OPERATION_BY_TYPE),
        ("bid-winner", "bidwinnrNm", SUCCESS_BID_OPERATION_BY_TYPE),
        ("success-participant", "prcbdrNm", SUCCESS_BID_OPERATION_BY_TYPE),
        ("opening-participant", "prcbdrNm", RESULT_OPERATION_BY_TYPE),
        ("opening-company", "opengEntrpsNm", RESULT_OPERATION_BY_TYPE),
        # Some Nara result endpoints do not reliably apply company-name query
        # parameters for long ranges. This fallback intentionally sends no
        # keyword parameter, then filters the returned raw winner/company fields
        # on our server. That is what lets "굿모닝아이텍" match a notice whose
        # title does not contain that company name.
        ("opening-company-fallback", "__raw_company__", RESULT_OPERATION_BY_TYPE),
        ("success-company-fallback", "__raw_company__", SUCCESS_BID_OPERATION_BY_TYPE),
    ]


def _result_search_specs(
    *,
    notice_name: str | None,
    bid_notice_no: str | None,
    company_name: str | None,
    legacy_keyword: str | None,
) -> list[tuple[str, str | None, dict[str, str], str | None]]:
    """Build the smallest set of upstream searches for the entered fields.

    A notice-only search must not fan out into every company-name API mode. The
    company field maps only to the displayed prospective winner. A single
    winner-result stream prevents the previous fan-out over participant and
    opening-company APIs; its pages are shared through the persistent cache.
    """
    # 번호가 함께 입력되면 가장 선택도가 높은 공고번호 직접조회를 먼저
    # 사용하고 나머지 조건은 결과 컬럼에 후처리한다.
    if _text(bid_notice_no):
        return [("notice-number", None, RESULT_OPERATION_BY_TYPE, None)]
    if _text(company_name):
        value = _text(company_name)
        return [("winner", "sucsfbidEntrpsNm", SUCCESS_BID_OPERATION_BY_TYPE, value)]
    if _text(legacy_keyword):
        return [(*spec, _text(legacy_keyword)) for spec in _keyword_search_specs(legacy_keyword)]
    label = "notice" if _text(notice_name) else "all"
    return [(label, None, RESULT_OPERATION_BY_TYPE, None)]


def _search_mode_max_pages(search_label: str, total_pages: int, max_scan_pages: int) -> int:
    if search_label == "notice-number":
        # 번호+차수 직접조회는 한 페이지에 충분하며 잘못 보고된 totalCount로
        # 동일 공고를 추가 호출하지 않는다.
        return 1
    if search_label.endswith("-fallback"):
        return min(total_pages, max_scan_pages)
    if search_label not in ("all", "notice"):
        return min(total_pages, 2)
    return min(total_pages, max_scan_pages)


def _fetch_result_page(
    api_key: str,
    item_type: str,
    operation: str,
    page_no: int,
    rows: int,
    start_date: date | None,
    end_date: date | None,
    notice_name: str | None,
    bid_notice_no: str | None,
    search_value: str | None,
    search_field: str | None,
    demand_org_name: str | None,
    min_estimated_price: int | None = None,
    max_estimated_price: int | None = None,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    company_cache_key = None
    company_search = _is_company_search_field(search_field)
    if company_search:
        company_cache_key = _company_page_cache_key(
            operation=operation,
            page_no=page_no,
            rows=rows,
            start_date=start_date,
            end_date=end_date,
            notice_name=notice_name,
            demand_org_name=demand_org_name,
            min_estimated_price=min_estimated_price,
            max_estimated_price=max_estimated_price,
        )
        cached_page = _get_cached_company_page(company_cache_key, end_date=end_date)
        if cached_page is not None:
            cached_page["search_field"] = search_field
            cached_page["source"] = "company_disk_cache"
            return cached_page

    url = f"{settings.nara_result_api_base_url.rstrip('/')}/{operation}"
    params = _base_params(
        api_key,
        start_date,
        end_date,
        page_no,
        rows,
        notice_name=notice_name,
        bid_notice_no=bid_notice_no,
        # 최종낙찰 PPSSrch API는 업체명 조건을 보내도 전체 totalCount와
        # 동일한 데이터를 반환한다. 조건 없는 원본을 한 번 저장한 뒤
        # 낙찰예정자 컬럼을 로컬에서 비교해야 다른 업체명 검색도 재사용된다.
        search_value=None if company_search else search_value,
        search_field=None if company_search else search_field,
        demand_org_name=demand_org_name,
        min_estimated_price=min_estimated_price,
        max_estimated_price=max_estimated_price,
    )
    response = (
        client.get(url, params=params)
        if client is not None
        else httpx.get(url, params=params, timeout=settings.nara_api_timeout_seconds)
    )
    _raise_nara_http_error(response, service_label="나라장터 입찰결과")
    payload = response.json()
    header = payload.get("response", {}).get("header", {})
    if header.get("resultCode") not in (None, "00"):
        raise ValueError(str(header.get("resultMsg") or header.get("resultCode")))
    body = payload.get("response", {}).get("body", {})
    result = {
        "item_type": item_type,
        "search_field": search_field,
        "page_no": page_no,
        "total_count": int(body.get("totalCount") or 0),
        "items": _items_from_payload(payload),
        "source": "nara_api",
    }
    if company_cache_key is not None:
        _set_cached_company_page(company_cache_key, result)
    return result


def _collect_matching_results(
    pages: list[dict[str, Any]],
    notice_name: str | None,
    bid_notice_no: str | None,
    demand_org_name: str | None,
    company_name: str | None,
    business_types: set[str] | None = None,
    min_estimated_price: int | None = None,
    max_estimated_price: int | None = None,
    legacy_keyword: str | None = None,
) -> list[dict[str, Any]]:
    matches_by_id: dict[str, dict[str, Any]] = {}
    for page in pages:
        item_type = page["item_type"]
        search_field = page.get("search_field")
        for raw_item in page.get("items") or []:
            result = normalize_bid_result(raw_item, item_type)
            if _text(company_name):
                prospective_winner = _text(result.get("prospective_winner_name") or result.get("winner_name"))
                matched_company_name = (
                    prospective_winner
                    if _text(company_name).lower() in prospective_winner.lower()
                    else ""
                )
            else:
                is_company_search = _text(search_field).lower() not in ("", "bidntcenm")
                matched_company_name = _raw_company_name_match(
                    raw_item,
                    legacy_keyword,
                    fallback_any_value=is_company_search,
                )
            if matched_company_name:
                result["matched_company_name"] = matched_company_name
                if not result.get("winner_name") or result.get("winner_name") == "-":
                    result["winner_name"] = matched_company_name

            if _matches_result_filters(
                result,
                notice_name=notice_name,
                bid_notice_no=bid_notice_no,
                demand_org_name=demand_org_name,
                company_name=company_name,
                business_types=business_types,
                min_estimated_price=min_estimated_price,
                max_estimated_price=max_estimated_price,
                legacy_keyword=legacy_keyword,
            ):
                existing = matches_by_id.get(result["result_id"])
                if existing is None:
                    matches_by_id[result["result_id"]] = result
                    continue
                for key, value in result.items():
                    if key == "raw":
                        existing.setdefault("raw", {}).update(value or {})
                    elif _text(value) and not _text(existing.get(key)):
                        existing[key] = value
                for preferred_key in (
                    "participant_count",
                    "prospective_winner_name",
                    "bid_amount",
                    "bid_rate",
                    "progress_status",
                ):
                    if _text(result.get(preferred_key)):
                        existing[preferred_key] = result[preferred_key]
    return list(matches_by_id.values())


def _is_success_result(result: dict[str, Any]) -> bool:
    status = _text(result.get("result_status"))
    if not status:
        return True
    return any(keyword in status for keyword in ("개찰완료", "낙찰", "선정"))


def _pick_award_participant(participants: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not participants:
        return None
    for participant in participants:
        status = _text(participant.get("result_status")) + " " + _text(participant.get("loss_reason"))
        if any(keyword in status for keyword in ("낙찰", "선정", "1순위", "Y")):
            return participant
    ranked = sorted(
        participants,
        key=lambda row: _pick_int(row.get("rank") or "") or 999999,
    )
    return ranked[0] if ranked else participants[0]


def _enrich_award_summary(api_key: str, result: dict[str, Any]) -> None:
    if result.get("winner_name") and result.get("award_amount") and result.get("award_rate"):
        return
    if not result.get("bid_notice_no") or not _is_success_result(result):
        return

    try:
        completed_items = _fetch_detail_items(
            api_key,
            OPENING_COMPLETED_OPERATION,
            result["bid_notice_no"],
            result.get("bid_notice_ord"),
            result.get("rebid_no"),
            result.get("bid_clsfc_no"),
        ).get("items") or []
    except Exception:
        return

    participants = _dedupe_participants(
        [
            normalize_opening_participant(item, winner_name=result.get("winner_name"))
            for item in completed_items
            if _first_text(item, "prcbdrNm", "bidEntrpsNm", "opengEntrpsNm", "entrpsNm", "sucsfbidEntrpsNm", "sucsfbidCorpNm", "corpNm")
            or _first_text(item, "bidprcAmt", "bidAmt", "tndrAmt", "sucsfbidAmt", "fnlSucsfAmt")
        ]
    )
    winner = _pick_award_participant(participants)
    if not winner:
        return

    result["winner_name"] = result.get("winner_name") or winner.get("company_name")
    result["winner_ceo_name"] = result.get("winner_ceo_name") or winner.get("ceo_name")
    result["winner_business_no"] = result.get("winner_business_no") or winner.get("business_no")
    result["award_amount"] = result.get("award_amount") or winner.get("bid_amount")
    result["award_rate"] = result.get("award_rate") or winner.get("bid_rate")


def search_bid_results(
    *,
    keyword: str | None = None,
    notice_name: str | None = None,
    bid_notice_no: str | None = None,
    demand_org_name: str | None = None,
    company_name: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    business_type: str | None = "전체",
    business_types: list[str] | None = None,
    min_estimated_price: int | None = None,
    max_estimated_price: int | None = None,
    page_no: int = 1,
    num_of_rows: int = 100,
    search_id: str | None = None,
) -> dict[str, Any]:
    search_started_at = time.perf_counter()
    api_key = _result_api_key()
    if not api_key:
        raise ValueError("NARA_RESULT_API_KEY 또는 NARA_API_KEY를 backend/.env에 설정하세요.")

    if search_id:
        cached_by_id = _get_cached_filtered_results(search_id=search_id)
        if cached_by_id is not None:
            response = _page_from_cached_results(cached_by_id, page_no=page_no, num_of_rows=num_of_rows)
            logger.info(
                "bid_result_search timing total=%.3fs source=search_id page=%d rows=%d filtered=%d",
                time.perf_counter() - search_started_at,
                page_no,
                num_of_rows,
                len(cached_by_id.items),
            )
            return response

    if business_types is not None:
        selected_types = [item for item in business_types if item in PUBLIC_RESULT_BUSINESS_TYPES]
    elif not business_type or business_type == "전체":
        selected_types = list(PUBLIC_RESULT_BUSINESS_TYPES)
    else:
        selected_types = [business_type]
    selected_type_set = set(selected_types)
    if "서비스" in selected_type_set or "용역" in selected_type_set:
        selected_type_set.discard("서비스")
        selected_type_set.discard("용역")
        selected_type_set.update({"일반용역", "기술용역"})

    api_rows = max(min(int(settings.nara_api_page_size or 999), 999), 100)
    max_scan_pages = max(int(settings.nara_api_max_scan_pages or 1), 1)
    max_workers = max(min(int(settings.nara_api_parallel_workers or 4), 16), 1)
    errors: list[str] = []
    api_total_count = 0
    fetched_pages: list[dict[str, Any]] = []
    search_specs = _result_search_specs(
        notice_name=notice_name,
        bid_notice_no=bid_notice_no,
        company_name=company_name,
        legacy_keyword=keyword,
    )
    direct_number_search = bool(_text(bid_notice_no))
    cache_key = (
        settings.nara_result_api_base_url.rstrip("/"),
        _text(notice_name).lower(),
        _text(bid_notice_no).lower(),
        _text(demand_org_name).lower(),
        _text(company_name).lower(),
        _text(keyword).lower(),
        None if direct_number_search else start_date,
        None if direct_number_search else end_date,
        tuple(sorted(selected_type_set)),
        min_estimated_price,
        max_estimated_price,
        api_rows,
        max_scan_pages,
    )
    cached_filtered = _get_cached_filtered_results(cache_key=cache_key)
    if cached_filtered is not None:
        response = _page_from_cached_results(cached_filtered, page_no=page_no, num_of_rows=num_of_rows)
        logger.info(
            "bid_result_search timing total=%.3fs source=filtered_cache page=%d rows=%d filtered=%d",
            time.perf_counter() - search_started_at,
            page_no,
            num_of_rows,
            len(cached_filtered.items),
        )
        return response

    company_catalog_key = None
    if _text(company_name) and not direct_number_search:
        company_catalog_key = (
            settings.nara_result_api_base_url.rstrip("/"),
            _text(notice_name).lower(),
            _text(demand_org_name).lower(),
            start_date,
            end_date,
            tuple(sorted(selected_type_set)),
            min_estimated_price,
            max_estimated_price,
            api_rows,
            max_scan_pages,
        )
        cached_catalog = _get_cached_company_catalog(company_catalog_key, end_date=end_date)
        if cached_catalog is not None:
            company_matches = [
                dict(item)
                for item in cached_catalog.items
                if _matches_result_filters(item, company_name=company_name)
            ]
            company_matches.sort(key=_sort_result_key, reverse=True)
            filtered_entry = _set_cached_filtered_results(
                cache_key,
                company_matches,
                cached_catalog.api_total_count,
            )
            response = _page_from_cached_results(
                filtered_entry,
                page_no=page_no,
                num_of_rows=num_of_rows,
            )
            logger.info(
                "bid_result_search timing total=%.3fs source=company_catalog page=%d rows=%d filtered=%d",
                time.perf_counter() - search_started_at,
                page_no,
                num_of_rows,
                len(company_matches),
            )
            return response

    # 일반/기술용역은 같은 API operation을 한 번만 호출하고 srvceDivNm으로 구분한다.
    job_keys: set[tuple[Any, ...]] = set()
    first_page_jobs: list[tuple[str, str, int, date | None, date | None, str, str | None, str | None]] = []
    for search_label, search_field, operation_map, search_value in search_specs:
        for selected_type in selected_types:
            operation = operation_map.get(selected_type)
            if not operation:
                continue
            item_type = "서비스" if "Servc" in operation else selected_type
            for window_start, window_end in _date_windows_for_search(search_label, start_date, end_date):
                key = (item_type, operation, window_start, window_end, search_label, search_field, search_value)
                if key in job_keys:
                    continue
                job_keys.add(key)
                first_page_jobs.append(
                    (item_type, operation, 1, window_start, window_end, search_label, search_field, search_value)
                )

    api_started_at = time.perf_counter()
    api_request_count = 0
    limits = httpx.Limits(max_connections=max_workers, max_keepalive_connections=max_workers)
    with (
        httpx.Client(timeout=settings.nara_api_timeout_seconds, limits=limits) as client,
        ThreadPoolExecutor(max_workers=max_workers) as executor,
    ):
        future_map = {
            executor.submit(
                _fetch_result_page,
                api_key,
                item_type,
                operation,
                api_page,
                api_rows,
                window_start,
                window_end,
                notice_name,
                bid_notice_no,
                search_value,
                search_field,
                demand_org_name,
                min_estimated_price,
                max_estimated_price,
                client,
            ): (item_type, operation, api_page, window_start, window_end, search_label, search_field, search_value)
            for item_type, operation, api_page, window_start, window_end, search_label, search_field, search_value in first_page_jobs
        }
        api_request_count = len(future_map)
        while future_map:
            completed, _ = wait(future_map, return_when=FIRST_COMPLETED)
            for future in completed:
                item_type, operation, api_page, window_start, window_end, search_label, search_field, search_value = future_map.pop(future)
                try:
                    page = future.result()
                    fetched_pages.append(page)
                    if api_page == 1:
                        total_count = int(page.get("total_count") or 0)
                        total_pages = max(math.ceil(total_count / api_rows), 1) if total_count else 1
                        scan_pages = _search_mode_max_pages(search_label, total_pages, max_scan_pages)
                        api_total_count += min(total_count, scan_pages * api_rows)
                        for next_page in range(2, scan_pages + 1):
                            next_future = executor.submit(
                                _fetch_result_page,
                                api_key,
                                item_type,
                                operation,
                                next_page,
                                api_rows,
                                window_start,
                                window_end,
                                notice_name,
                                bid_notice_no,
                                search_value,
                                search_field,
                                demand_org_name,
                                min_estimated_price,
                                max_estimated_price,
                                client,
                            )
                            future_map[next_future] = (
                                item_type, operation, next_page, window_start, window_end,
                                search_label, search_field, search_value,
                            )
                            api_request_count += 1
                except Exception as exc:
                    range_label = f"{window_start or '-'}~{window_end or '-'}"
                    page_label = "" if api_page == 1 else f" {api_page}페이지"
                    errors.append(f"{item_type} {range_label} {search_label}{page_label}: {exc}")

    api_elapsed = time.perf_counter() - api_started_at
    filter_started_at = time.perf_counter()
    catalog_items = _collect_matching_results(
        fetched_pages,
        notice_name,
        bid_notice_no,
        demand_org_name,
        None if company_catalog_key is not None else company_name,
        business_types=selected_type_set,
        min_estimated_price=min_estimated_price,
        max_estimated_price=max_estimated_price,
        legacy_keyword=keyword,
    )
    if company_catalog_key is not None:
        if not errors:
            _set_cached_company_catalog(company_catalog_key, catalog_items, api_total_count)
        all_matches = [
            dict(item)
            for item in catalog_items
            if _matches_result_filters(item, company_name=company_name)
        ]
    else:
        all_matches = catalog_items
    filter_elapsed = time.perf_counter() - filter_started_at
    errors = list(dict.fromkeys(errors))
    all_matches.sort(key=_sort_result_key, reverse=True)
    start = (page_no - 1) * num_of_rows
    end = start + num_of_rows
    page_items = [dict(item) for item in all_matches[start:end]]
    cache_entry = _set_cached_filtered_results(cache_key, all_matches, api_total_count) if not errors else None

    response = {
        "search_id": cache_entry.search_id if cache_entry else None,
        "page_no": page_no,
        "num_of_rows": num_of_rows,
        "api_total_count": api_total_count,
        "filtered_count": len(all_matches),
        "items": page_items,
        "errors": errors,
    }
    logger.info(
        "bid_result_search timing total=%.3fs source=nara_api api=%.3fs filter=%.3fs "
        "requests=%d pages=%d disk_pages=%d raw_items=%d filtered=%d errors=%d",
        time.perf_counter() - search_started_at,
        api_elapsed,
        filter_elapsed,
        api_request_count,
        len(fetched_pages),
        sum(1 for page in fetched_pages if page.get("source") == "company_disk_cache"),
        sum(len(page.get("items") or []) for page in fetched_pages),
        len(all_matches),
        len(errors),
    )
    return response
