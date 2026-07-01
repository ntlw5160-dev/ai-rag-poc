from __future__ import annotations

from datetime import date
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


def search_bid_notices(
    *,
    keyword: str | None = None,
    demand_org_name: str | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    business_type: str | None = "서비스",
    notice_type: str | None = None,
    page_no: int = 1,
    num_of_rows: int = 10,
) -> dict[str, Any]:
    api_key = settings.nara_api_key or os.getenv("PUBLIC_DATA_API_KEY", "")
    if not api_key:
        raise ValueError("NARA_API_KEY 또는 PUBLIC_DATA_API_KEY를 backend/.env에 설정하세요.")

    selected_types = list(BID_OPERATION_BY_TYPE) if not business_type or business_type == "전체" else [business_type]
    all_matches: list[dict[str, Any]] = []
    seen_notice_ids: set[str] = set()
    api_total_count = 0
    scanned_pages = 0
    errors: list[str] = []
    api_rows = 100
    max_scan_pages = max(int(settings.nara_api_max_scan_pages or 1), 1)

    for item_type in selected_types:
        operation = BID_OPERATION_BY_TYPE.get(item_type)
        if operation is None:
            continue
        url = f"{settings.nara_api_base_url.rstrip('/')}/{operation}"
        type_total_count = 0
        for api_page in range(1, max_scan_pages + 1):
            params = {
                "serviceKey": api_key,
                "pageNo": api_page,
                "numOfRows": api_rows,
                "type": "json",
                "inqryDiv": "1",
            }
            begin = _date_param(start_date, "0000")
            end = _date_param(end_date, "2359")
            if begin:
                params["inqryBgnDt"] = begin
            if end:
                params["inqryEndDt"] = end
            try:
                response = httpx.get(url, params=params, timeout=settings.nara_api_timeout_seconds)
                response.raise_for_status()
                payload = response.json()
                header = payload.get("response", {}).get("header", {})
                if header.get("resultCode") not in (None, "00"):
                    errors.append(f"{item_type}: {header.get('resultMsg') or header.get('resultCode')}")
                    break
                body = payload.get("response", {}).get("body", {})
                if api_page == 1:
                    type_total_count = int(body.get("totalCount") or 0)
                    api_total_count += type_total_count
                raw_items = body.get("items") or []
                if not raw_items:
                    break
                scanned_pages += 1
                for raw_item in raw_items:
                    notice = normalize_bid_notice(raw_item, item_type)
                    if notice["notice_id"] in seen_notice_ids:
                        continue
                    if _matches_filter(notice, keyword, demand_org_name, notice_type):
                        seen_notice_ids.add(notice["notice_id"])
                        all_matches.append(notice)
                total_pages = max(math.ceil(type_total_count / api_rows), 1) if type_total_count else api_page
                if api_page >= total_pages:
                    break
            except Exception as exc:
                errors.append(f"{item_type}: {exc}")
                break

    all_matches.sort(key=_sort_notice_key, reverse=True)
    start = (page_no - 1) * num_of_rows
    end = start + num_of_rows
    notices = all_matches[start:end]

    if len(all_matches) == 0 and api_total_count > 0 and any([_text(keyword), _text(demand_org_name), _text(notice_type)]):
        errors.append(
            f"조회된 원본 {scanned_pages}페이지 안에서 조건과 일치하는 공고가 없습니다. 검색 기간을 줄이거나 NARA_API_MAX_SCAN_PAGES 값을 늘려보세요."
        )

    return {
        "page_no": page_no,
        "num_of_rows": num_of_rows,
        "api_total_count": api_total_count,
        "filtered_count": len(all_matches),
        "items": notices,
        "errors": errors,
    }
