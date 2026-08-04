from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
import math
import os
from typing import Any

import httpx

from app.config import settings

# 입찰결과 조회 화면은 나라장터의 "개찰결과분류조회"와 맞춘다.
# 즉 최종 낙찰 목록(getScsbidListSttus*)이 아니라 개찰결과 목록(getOpengResultListInfo*)을 조회한다.
RESULT_OPERATION_BY_TYPE = {
    "전체": "",
    "서비스": "getOpengResultListInfoServcPPSSrch",
    "용역": "getOpengResultListInfoServcPPSSrch",
    "물품": "getOpengResultListInfoThngPPSSrch",
    "공사": "getOpengResultListInfoCnstwkPPSSrch",
    "외자": "getOpengResultListInfoFrgcptPPSSrch",
}

RESULT_SEARCH_TYPES = ["서비스", "물품", "공사", "외자"]

SUCCESS_BID_OPERATION_BY_TYPE = {
    "서비스": "getScsbidListSttusServcPPSSrch",
    "용역": "getScsbidListSttusServcPPSSrch",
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
    "fnlSucsfEntrpsNm",
    "fnlSucsfCorpNm",
    "bidEntrpsNm",
    "entrpsNm",
    "corpNm",
)

OPENING_RESULT_OPERATION_BY_TYPE = {
    "서비스": "getOpengResultListInfoServc",
    "용역": "getOpengResultListInfoServc",
    "물품": "getOpengResultListInfoThng",
    "공사": "getOpengResultListInfoCnstwk",
    "외자": "getOpengResultListInfoFrgcpt",
}

OPENING_COMPLETED_OPERATION = "getOpengResultListInfoOpengCompt"
OPENING_FAILING_OPERATION = "getOpengResultListInfoFailing"
OPENING_REBID_OPERATION = "getOpengResultListInfoRebid"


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
    # Nara result APIs can return zero rows for a wide date range even when
    # the same keyword has matches in smaller windows. Keep the same 31-day
    # windowing for notice-name, winner, and participant-company searches.
    return _date_windows(start_date, end_date)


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
    result_id = ":".join(
        [
            business_type,
            notice_no or "-",
            notice_ord or "-",
            open_date or award_date or "-",
            result_status or "-",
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
        "result_status": result_status,
        "contract_method": _first_text(item, "cntrctCnclsMthdNm", "cntrctMthdNm"),
        "award_method": _first_text(item, "sucsfbidMthdNm", "scsbidMthdNm"),
        "bid_method": _first_text(item, "bidMethdNm", "bidMthdNm"),
        "estimated_price": _first_text(item, "presmptPrce", "bssamt", "rsrvtnPrce", "rsrvtnPrceRngBgnRate"),
        "budget_amount": _first_text(item, "asignBdgtAmt", "bdgtAmt"),
        "award_amount": award_amount,
        "award_rate": _first_text(item, "sucsfbidRate", "scsbidRate", "bidRate"),
        "winner_name": winner_name,
        "winner_ceo_name": _first_text(item, "rprsntvNm", "ceoNm"),
        "winner_business_no": _first_text(item, "bizrno", "bsnmRegistNo", "entrpsBizrno"),
        "detail_url": _first_text(item, "bidNtceDtlUrl", "bidNtceUrl", "link"),
        "raw": item,
    }


def _result_api_key() -> str:
    return (
        settings.nara_result_api_key
        or os.getenv("NARA_RESULT_API_KEY", "")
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


def _detail_params(api_key: str, bid_notice_no: str, bid_notice_ord: str | None, page_no: int, rows: int) -> dict[str, Any]:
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
    return params


def _fetch_detail_items(
    api_key: str,
    operation: str,
    bid_notice_no: str,
    bid_notice_ord: str | None = None,
    *,
    rows: int = 100,
) -> dict[str, Any]:
    url = f"{settings.nara_result_api_base_url.rstrip('/')}/{operation}"
    response = httpx.get(
        url,
        params=_detail_params(api_key, bid_notice_no, bid_notice_ord, 1, rows),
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
        completed_items.extend(_fetch_detail_items(api_key, OPENING_COMPLETED_OPERATION, bid_notice_no, bid_notice_ord).get("items") or [])
    except Exception as exc:
        errors.append(f"개찰완료 조회 실패: {exc}")

    operation = OPENING_RESULT_OPERATION_BY_TYPE.get(business_type or "")
    if operation and not completed_items:
        try:
            opening_items.extend(_fetch_detail_items(api_key, operation, bid_notice_no, bid_notice_ord).get("items") or [])
        except Exception as exc:
            errors.append(f"개찰결과 조회 실패: {exc}")

    if not completed_items and not opening_items:
        for label, operation, target in [
            ("유찰", OPENING_FAILING_OPERATION, failing_items),
            ("재입찰", OPENING_REBID_OPERATION, rebid_items),
        ]:
            try:
                target.extend(_fetch_detail_items(api_key, operation, bid_notice_no, bid_notice_ord).get("items") or [])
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


def _raw_item_matches_keyword(item: dict[str, Any], keyword: str | None) -> bool:
    keyword = _text(keyword).lower()
    if not keyword:
        return False
    return keyword in " ".join(_text(value) for value in item.values()).lower()


def _raw_company_name_match(item: dict[str, Any], keyword: str | None) -> str:
    keyword = _text(keyword).lower()
    if not keyword:
        return ""
    for field in RAW_COMPANY_NAME_FIELDS:
        value = _text(item.get(field))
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
    keyword: str | None = None,
    keyword_field: str | None = "bidNtceNm",
    demand_org_name: str | None = None,
) -> dict[str, Any]:
    params: dict[str, Any] = {
        "serviceKey": api_key,
        "pageNo": page_no,
        "numOfRows": rows,
        "type": "json",
        # 1: 공고일, 2: 개찰일, 3: 입찰공고번호로 쓰이는 서비스라 날짜검색은 개찰일 기준으로 맞춘다.
        "inqryDiv": "2",
    }
    begin = _date_param(start_date, "0000")
    end = _date_param(end_date, "2359")
    if begin:
        params["inqryBgnDt"] = begin
    if end:
        params["inqryEndDt"] = end
    if _text(keyword) and keyword_field and not keyword_field.startswith("__"):
        params[keyword_field] = _text(keyword)
    if _text(demand_org_name):
        params["dminsttNm"] = _text(demand_org_name)
    return params


def _keyword_search_specs(keyword: str | None) -> list[tuple[str, str | None, dict[str, str]]]:
    if not _text(keyword):
        return [("all", None, RESULT_OPERATION_BY_TYPE)]
    return [
        ("notice", "bidNtceNm", RESULT_OPERATION_BY_TYPE),
        # The public API keyword parameters are reliable for notice names, but
        # bidder/winner company parameters are inconsistent across operations.
        # For company-name search, fetch result-list pages without passing the
        # keyword and apply our own contains filter to raw bidder/winner fields.
        ("local-company-scan", "__local_company_scan", RESULT_OPERATION_BY_TYPE),
        ("local-success-company-scan", "__local_success_company_scan", SUCCESS_BID_OPERATION_BY_TYPE),
    ]


def _search_mode_max_pages(search_label: str, total_pages: int, max_scan_pages: int) -> int:
    if search_label in {"local-company-scan", "local-success-company-scan"}:
        return min(total_pages, max_scan_pages)
    if "company-" in search_label:
        return min(total_pages, max_scan_pages)
    if search_label.startswith("winner") and total_pages > max_scan_pages:
        return 1
    return min(total_pages, max_scan_pages)


def _fetch_result_page(
    api_key: str,
    item_type: str,
    operation: str,
    page_no: int,
    rows: int,
    start_date: date | None,
    end_date: date | None,
    keyword: str | None,
    keyword_field: str | None,
    demand_org_name: str | None,
) -> dict[str, Any]:
    url = f"{settings.nara_result_api_base_url.rstrip('/')}/{operation}"
    response = httpx.get(
        url,
        params=_base_params(
            api_key,
            start_date,
            end_date,
            page_no,
            rows,
            keyword=keyword,
            keyword_field=keyword_field,
            demand_org_name=demand_org_name,
        ),
        timeout=settings.nara_api_timeout_seconds,
    )
    _raise_nara_http_error(response, service_label="나라장터 입찰결과")
    payload = response.json()
    header = payload.get("response", {}).get("header", {})
    if header.get("resultCode") not in (None, "00"):
        raise ValueError(str(header.get("resultMsg") or header.get("resultCode")))
    body = payload.get("response", {}).get("body", {})
    return {
        "item_type": item_type,
        "keyword_field": keyword_field,
        "page_no": page_no,
        "total_count": int(body.get("totalCount") or 0),
        "items": _items_from_payload(payload),
    }


def _collect_matching_results(
    pages: list[dict[str, Any]],
    keyword: str | None,
    demand_org_name: str | None,
    api_key: str | None = None,
    errors: list[str] | None = None,
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    seen_result_ids: set[str] = set()
    participant_candidates: list[dict[str, Any]] = []
    normalized_keyword = _text(keyword)
    for page in pages:
        item_type = page["item_type"]
        keyword_field = page.get("keyword_field")
        for raw_item in page.get("items") or []:
            result = normalize_bid_result(raw_item, item_type)
            if result["result_id"] in seen_result_ids:
                continue
            if not _matches_demand_filter(result, demand_org_name):
                continue
            is_company_search = _text(keyword_field).lower() not in ("", "bidntcenm")
            matched_company_name = _raw_company_name_match(raw_item, keyword)
            if matched_company_name:
                result["matched_company_name"] = matched_company_name
                if not result.get("winner_name") or result.get("winner_name") == "-":
                    result["winner_name"] = matched_company_name
            if _matches_filter(result, keyword, demand_org_name) or (
                is_company_search and _raw_item_matches_keyword(raw_item, keyword)
            ):
                seen_result_ids.add(result["result_id"])
                matches.append(result)
            elif normalized_keyword and api_key and (
                keyword_field in (None, "bidNtceNm") or is_company_search
            ):
                participant_candidates.append(result)

    if normalized_keyword and api_key and participant_candidates:
        unique_candidates: list[dict[str, Any]] = []
        seen_candidate_ids: set[str] = set()
        for candidate in sorted(participant_candidates, key=_sort_result_key, reverse=True):
            candidate_id = candidate.get("result_id") or ""
            if not candidate_id or candidate_id in seen_candidate_ids:
                continue
            seen_candidate_ids.add(candidate_id)
            unique_candidates.append(candidate)

        limit = max(int(settings.nara_result_participant_search_limit or 0), 0)
        scan_targets = unique_candidates if limit <= 0 else unique_candidates[:limit]
        if limit > 0 and len(unique_candidates) > limit and errors is not None:
            errors.append(
                "참여업체명 상세 검색 후보가 많아 "
                f"상위 {limit:,}건까지만 개찰 상세를 확인했습니다. "
                "기간/업무구분을 좁히면 더 정확하게 조회됩니다."
            )

        max_workers = max(min(int(settings.nara_api_parallel_workers or 4), 16), 1)
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_map = {
                executor.submit(_attach_participant_keyword_match, api_key, result, normalized_keyword): result
                for result in scan_targets
            }
            for future in as_completed(future_map):
                result = future_map[future]
                try:
                    if future.result() and result["result_id"] not in seen_result_ids:
                        seen_result_ids.add(result["result_id"])
                        matches.append(result)
                except Exception:
                    continue
    return matches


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
    demand_org_name: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    business_type: str | None = "전체",
    page_no: int = 1,
    num_of_rows: int = 10,
) -> dict[str, Any]:
    api_key = _result_api_key()
    if not api_key:
        raise ValueError("NARA_RESULT_API_KEY 또는 NARA_API_KEY를 backend/.env에 설정하세요.")

    selected_types = RESULT_SEARCH_TYPES if not business_type or business_type == "전체" else [business_type]
    api_rows = 100
    max_scan_pages = max(int(settings.nara_api_max_scan_pages or 1), 1)
    max_workers = max(min(int(settings.nara_api_parallel_workers or 4), 16), 1)
    errors: list[str] = []
    api_total_count = 0
    fetched_pages: list[dict[str, Any]] = []
    keyword_specs = _keyword_search_specs(keyword)

    first_page_jobs = [
        (item_type, operation, 1, window_start, window_end, search_label, keyword_field)
        for item_type in selected_types
        for search_label, keyword_field, operation_map in keyword_specs
        for window_start, window_end in _date_windows_for_search(search_label, start_date, end_date)
        if (operation := operation_map.get(item_type)) is not None
    ]

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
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
                keyword,
                keyword_field,
                demand_org_name,
            ): (item_type, api_page, window_start, window_end, search_label, keyword_field)
            for item_type, operation, api_page, window_start, window_end, search_label, keyword_field in first_page_jobs
        }
        remaining_jobs: list[tuple[str, str, int, date | None, date | None, str, str | None]] = []
        for future in as_completed(future_map):
            item_type, api_page, window_start, window_end, search_label, keyword_field = future_map[future]
            try:
                page = future.result()
                fetched_pages.append(page)
                total_count = int(page.get("total_count") or 0)
                total_pages = max(math.ceil(total_count / api_rows), 1) if total_count else 1
                scan_pages = _search_mode_max_pages(search_label, total_pages, max_scan_pages)
                api_total_count += min(total_count, scan_pages * api_rows)
                for next_page in range(2, scan_pages + 1):
                    remaining_jobs.append((item_type, operation, next_page, window_start, window_end, search_label, keyword_field))
            except Exception as exc:
                range_label = f"{window_start or '-'}~{window_end or '-'}"
                errors.append(f"{item_type} {range_label} {search_label}: {exc}")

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
                keyword,
                keyword_field,
                demand_org_name,
            ): (item_type, api_page, window_start, window_end, search_label)
            for item_type, operation, api_page, window_start, window_end, search_label, keyword_field in remaining_jobs
        }
        for future in as_completed(future_map):
            item_type, api_page, window_start, window_end, search_label = future_map[future]
            try:
                fetched_pages.append(future.result())
            except Exception as exc:
                range_label = f"{window_start or '-'}~{window_end or '-'}"
                errors.append(f"{item_type} {range_label} {api_page}페이지: {exc}")

    errors = list(dict.fromkeys(errors))
    all_matches = _collect_matching_results(fetched_pages, keyword, demand_org_name, api_key=api_key, errors=errors)
    errors = list(dict.fromkeys(errors))
    all_matches.sort(key=_sort_result_key, reverse=True)
    start = (page_no - 1) * num_of_rows
    end = start + num_of_rows
    page_items = all_matches[start:end]
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        list(executor.map(lambda item: _enrich_award_summary(api_key, item), page_items))

    return {
        "page_no": page_no,
        "num_of_rows": num_of_rows,
        "api_total_count": api_total_count,
        "filtered_count": len(all_matches),
        "items": page_items,
        "errors": errors,
    }
