import calendar
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import math
import re
import time

import site_setup  # noqa: F401

import pandas as pd
import streamlit as st
from st_aggrid import AgGrid, GridOptionsBuilder, GridUpdateMode, JsCode

from api_client import api
from ui import hero
from utils import init_session, korean_date_picker, require_login, show_api_error

init_session()
require_login()

hero("입찰결과 조회", "나라장터 낙찰/개찰 결과를 검색하고 낙찰업체, 낙찰금액, 낙찰률을 확인합니다.")

public_business_types = ["물품", "일반용역", "기술용역", "공사", "기타"]
business_type_options = ["전체", *public_business_types]
page_size_options = [10, 30, 50, 100]

if "bid_result_search_page_no" not in st.session_state:
    st.session_state.bid_result_search_page_no = 1


def _months_ago(months: int) -> date:
    today = date.today()
    month_index = today.year * 12 + today.month - 1 - months
    year, zero_based_month = divmod(month_index, 12)
    month = zero_based_month + 1
    day = min(today.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _set_period(months: int) -> None:
    st.session_state.bid_result_search_start_date = _months_ago(months)
    st.session_state.bid_result_search_end_date = date.today()
    st.session_state.bid_result_search_page_no = 1


def _reset_search() -> None:
    st.session_state.bid_result_search_notice_name = ""
    st.session_state.bid_result_search_notice_no = ""
    st.session_state.bid_result_search_demand_org = ""
    st.session_state.bid_result_search_company_name = ""
    st.session_state.bid_result_search_start_date = _months_ago(1)
    st.session_state.bid_result_search_end_date = date.today()
    st.session_state.bid_result_search_min_price = ""
    st.session_state.bid_result_search_max_price = ""
    st.session_state.bid_result_search_business_types = business_type_options.copy()
    st.session_state.bid_result_search_business_types_previous = business_type_options.copy()
    st.session_state.bid_result_search_page_size = 100
    st.session_state.bid_result_search_page_no = 1
    st.session_state.bid_result_search_result = None
    st.session_state.bid_result_search_status = None
    st.session_state.selected_bid_result_id = None


search_defaults = {
    "bid_result_search_notice_name": "",
    "bid_result_search_notice_no": "",
    "bid_result_search_demand_org": "",
    "bid_result_search_company_name": "",
    "bid_result_search_start_date": _months_ago(1),
    "bid_result_search_end_date": date.today(),
    "bid_result_search_min_price": "",
    "bid_result_search_max_price": "",
    "bid_result_search_business_types": business_type_options.copy(),
    "bid_result_search_business_types_previous": business_type_options.copy(),
    "bid_result_search_page_size": 100,
}
for state_key, default_value in search_defaults.items():
    if state_key not in st.session_state:
        st.session_state[state_key] = default_value

# 이전 화면의 단일 업무구분/서비스·외자 상태를 새 복수 선택 형식으로 전환한다.
saved_types = list(st.session_state.get("bid_result_search_business_types") or [])
if "전체" in saved_types:
    saved_types = business_type_options.copy()
else:
    migrated_types: list[str] = []
    for item in saved_types:
        if item in {"서비스", "용역"}:
            migrated_types.extend(["일반용역", "기술용역"])
        elif item in public_business_types:
            migrated_types.append(item)
    saved_types = list(dict.fromkeys(migrated_types))
st.session_state.bid_result_search_business_types = saved_types
st.session_state.bid_result_search_business_types_previous = saved_types.copy()

for price_state_key in ("bid_result_search_min_price", "bid_result_search_max_price"):
    previous_price = st.session_state.get(price_state_key)
    if previous_price is None:
        st.session_state[price_state_key] = ""
    elif isinstance(previous_price, (int, float)):
        st.session_state[price_state_key] = f"{int(previous_price):,}원"


def _amount(value: str | None) -> str:
    if not value:
        return ""
    try:
        return f"{int(float(str(value).replace(',', ''))):,}"
    except Exception:
        return str(value)


def _safe(value: str | None) -> str:
    return str(value or "").strip()


def _notice_number(item: dict) -> str:
    notice_no = _safe(item.get("bid_notice_no"))
    notice_ord = _safe(item.get("bid_notice_ord"))
    if not notice_no:
        return "-"
    if not notice_ord or notice_no.endswith(f"-{notice_ord}"):
        return notice_no
    return f"{notice_no}-{notice_ord}"


def _result_summary(item: dict) -> str:
    summary_items = [
        ("공고명", _safe(item.get("notice_name"))),
        ("업무구분", _safe(item.get("business_type"))),
        ("구분", _safe(item.get("notice_status"))),
        ("개찰일시", _safe(item.get("open_date"))),
        ("참가수", _safe(item.get("participant_count"))),
        ("낙찰예정자", _safe(item.get("prospective_winner_name") or item.get("winner_name"))),
        ("투찰금액", _amount(item.get("bid_amount") or item.get("award_amount"))),
        ("투찰률", _safe(item.get("bid_rate") or item.get("award_rate"))),
        ("진행상황", _safe(item.get("progress_status") or item.get("result_status"))),
    ]
    return "\n".join(f"{label}: {value or '-'}" for label, value in summary_items)


def _parse_price(value: str | int | None) -> int | None:
    text = str(value or "").strip()
    if not text:
        return None
    normalized = re.sub(r"[\s,원]", "", text)
    if not normalized.isdigit():
        raise ValueError("추정가격은 숫자로 입력하세요.")
    return int(normalized)


def _format_price_input(state_key: str) -> None:
    try:
        value = _parse_price(st.session_state.get(state_key))
    except ValueError:
        return
    st.session_state[state_key] = f"{value:,}원" if value is not None else ""


def _sync_business_types() -> None:
    current = list(st.session_state.get("bid_result_search_business_types") or [])
    previous = list(st.session_state.get("bid_result_search_business_types_previous") or [])
    all_options = set(business_type_options)
    if "전체" in current and "전체" not in previous:
        current = business_type_options.copy()
    elif "전체" not in current and "전체" in previous:
        current = []
    elif "전체" in current and set(current) != all_options:
        current = [item for item in current if item != "전체"]
    st.session_state.bid_result_search_business_types = current
    st.session_state.bid_result_search_business_types_previous = current.copy()


st.markdown(
    """
    <style>
    div[data-testid="stVerticalBlockBorderWrapper"] {
      background: rgba(255,255,255,0.52);
      border-color: #a9aaa3;
      border-radius: 0;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

with st.container(border=True):
    name_cols = st.columns(4, gap="large")
    with name_cols[0]:
        notice_name = st.text_input("공고명", placeholder="공고명을 입력하세요", key="bid_result_search_notice_name")
    with name_cols[1]:
        bid_notice_no = st.text_input("공고번호", placeholder="공고번호를 입력하세요", key="bid_result_search_notice_no")
    with name_cols[2]:
        demand_org_name = st.text_input("수요기관", placeholder="수요기관명을 입력하세요", key="bid_result_search_demand_org")
    with name_cols[3]:
        company_name = st.text_input("업체명", placeholder="개찰결과 업체명을 입력하세요", key="bid_result_search_company_name")

    filter_cols = st.columns(2, gap="large")
    with filter_cols[0]:
        date_cols = st.columns([1, 1, 0.72, 0.72], gap="small")
        with date_cols[0]:
            start_date = korean_date_picker("공고시작일", _months_ago(1), "bid_result_search_start_date")
        with date_cols[1]:
            end_date = korean_date_picker("공고종료일", date.today(), "bid_result_search_end_date")
        with date_cols[2]:
            st.write("")
            st.button("최근1개월", on_click=_set_period, args=(1,), use_container_width=True, key="bid_result_recent_1m")
        with date_cols[3]:
            st.write("")
            st.button("최근3개월", on_click=_set_period, args=(3,), use_container_width=True, key="bid_result_recent_3m")
    with filter_cols[1]:
        price_cols = st.columns(2, gap="large")
        with price_cols[0]:
            st.text_input(
                "추정가격 최소", placeholder="최소 금액", key="bid_result_search_min_price",
                on_change=_format_price_input, args=("bid_result_search_min_price",),
            )
        with price_cols[1]:
            st.text_input(
                "추정가격 최대", placeholder="최대 금액", key="bid_result_search_max_price",
                on_change=_format_price_input, args=("bid_result_search_max_price",),
            )

    action_cols = st.columns(2, gap="large")
    with action_cols[0]:
        selected_business_types = st.pills(
            "업무구분", business_type_options, selection_mode="multi",
            key="bid_result_search_business_types", on_change=_sync_business_types,
        ) or []
    with action_cols[1]:
        page_action_cols = st.columns([1.15, 0.8, 0.9, 0.9], gap="small")
        with page_action_cols[0]:
            num_of_rows = st.selectbox("페이지당 건수", page_size_options, key="bid_result_search_page_size")
        with page_action_cols[1]:
            st.write("")
            apply_page_size = st.button("적용", use_container_width=True, key="bid_result_apply_page_size")
        with page_action_cols[2]:
            st.write("")
            st.button("초기화", on_click=_reset_search, use_container_width=True, key="bid_result_reset")
        with page_action_cols[3]:
            st.write("")
            submitted = st.button("검색", type="primary", use_container_width=True, key="bid_result_submit")

try:
    min_estimated_price = _parse_price(st.session_state.get("bid_result_search_min_price"))
    max_estimated_price = _parse_price(st.session_state.get("bid_result_search_max_price"))
    price_input_error = None
except ValueError as exc:
    min_estimated_price = None
    max_estimated_price = None
    price_input_error = str(exc)


def run_bid_result_search(target_page_no: int, *, reuse_search: bool = False) -> None:
    if price_input_error:
        st.error(price_input_error)
        return
    if start_date > end_date:
        st.error("공고시작일은 공고종료일보다 늦을 수 없습니다.")
        return
    if min_estimated_price is not None and max_estimated_price is not None and min_estimated_price > max_estimated_price:
        st.error("추정가격 최소 금액은 최대 금액보다 클 수 없습니다.")
        return
    chosen_types = [item for item in selected_business_types if item != "전체"]
    if not chosen_types:
        st.error("업무구분을 하나 이상 선택하세요.")
        return

    started_at = time.perf_counter()
    status_box = st.empty()
    status_box.info("조회중 · 경과 0초")
    try:
        request_params = {
            "notice_name": notice_name.strip(),
            "bid_notice_no": bid_notice_no.strip(),
            "demand_org_name": demand_org_name.strip(),
            "company_name": company_name.strip(),
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "business_types": ",".join(chosen_types),
            "min_estimated_price": min_estimated_price,
            "max_estimated_price": max_estimated_price,
            "page_no": int(target_page_no),
            "num_of_rows": int(num_of_rows),
        }
        if reuse_search:
            previous_result = st.session_state.get("bid_result_search_result") or {}
            if previous_result.get("search_id"):
                request_params["search_id"] = previous_result["search_id"]
        clean_params = {key: value for key, value in request_params.items() if value not in (None, "")}
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                api._request,
                "GET",
                "/bids/results",
                params=clean_params,
                headers=api._headers(),
                timeout=300,
            )
            displayed_elapsed = -1
            while not future.done():
                elapsed = int(time.perf_counter() - started_at)
                if elapsed != displayed_elapsed:
                    status_box.info(f"조회중 · 경과 {elapsed}초")
                    displayed_elapsed = elapsed
                time.sleep(0.2)
            st.session_state.bid_result_search_result = future.result()
        st.session_state.bid_result_search_page_no = int(target_page_no)
        st.session_state.selected_bid_result_id = None
        elapsed = int(time.perf_counter() - started_at)
        st.session_state.bid_result_search_status = {"status": "COMPLETED", "elapsed_seconds": elapsed}
        status_box.success(f"조회완료 · 경과 {elapsed}초")
    except Exception as exc:
        elapsed = int(time.perf_counter() - started_at)
        st.session_state.bid_result_search_status = {"status": "FAILED", "elapsed_seconds": elapsed}
        status_box.error(f"조회실패 · 경과 {elapsed}초")
        show_api_error(exc)


if submitted:
    run_bid_result_search(1)
elif apply_page_size and st.session_state.get("bid_result_search_result"):
    run_bid_result_search(1, reuse_search=True)

result = st.session_state.get("bid_result_search_result")
if not result:
    st.info("검색 조건을 입력한 뒤 나라장터 입찰결과를 조회하세요.")
    st.stop()

items = result.get("items") or []
st.caption(
    f"API 전체 {result.get('api_total_count', 0):,}건 중 현재 조회 범위에서 {result.get('filtered_count', 0):,}건이 검색되었습니다."
)

if not items:
    if result.get("errors"):
        for message in result["errors"]:
            st.warning(message)
    st.warning("조회 결과가 없습니다. 기간, 업무구분, 키워드를 조정하세요.")
    st.stop()

if result.get("errors"):
    with st.expander("일부 API 조회 경고", expanded=False):
        st.caption("조회 결과는 표시했습니다. 아래 메시지는 일부 기간/업무구분 API가 일시적으로 응답하지 않은 내역입니다.")
        for message in result["errors"]:
            st.warning(message)

filtered_count = int(result.get("filtered_count") or 0)
current_page = int(result.get("page_no") or st.session_state.get("bid_result_search_page_no") or 1)
page_size = int(result.get("num_of_rows") or num_of_rows or 100)
total_pages = max(1, math.ceil(filtered_count / page_size)) if filtered_count else 1
start_index = ((current_page - 1) * page_size) + 1 if filtered_count else 0
end_index = min(current_page * page_size, filtered_count)

pager_cols = st.columns([1, 2, 1])
if pager_cols[0].button("← 이전 페이지", disabled=current_page <= 1, use_container_width=True, key="bid_result_prev_page"):
    run_bid_result_search(current_page - 1, reuse_search=True)
    st.rerun()
pager_cols[1].markdown(
                f"<div style='text-align:center;padding-top:0.45rem;color:#68736d'>"
    f"{start_index:,}–{end_index:,} / {filtered_count:,}건 · {current_page:,} / {total_pages:,} 페이지"
    f"</div>",
    unsafe_allow_html=True,
)
if pager_cols[2].button("다음 페이지 →", disabled=current_page >= total_pages, use_container_width=True, key="bid_result_next_page"):
    run_bid_result_search(current_page + 1, reuse_search=True)
    st.rerun()

rows = []
for row_offset, item in enumerate(items):
    rows.append(
        {
            "No": start_index + row_offset,
            "업무구분": _safe(item.get("business_type")) or "-",
            "구분": _safe(item.get("notice_status")) or "-",
            "입찰공고번호": _notice_number(item),
            "공고명": _safe(item.get("notice_name")) or "-",
            "수요기관": _safe(item.get("demand_org_name")) or "-",
            "개찰일시": _safe(item.get("open_date")) or "-",
            "참가수": _safe(item.get("participant_count")) or "-",
            "낙찰예정자": _safe(item.get("prospective_winner_name") or item.get("winner_name")) or "-",
            "투찰금액": _amount(item.get("bid_amount") or item.get("award_amount")) or "-",
            "투찰률(%)": _safe(item.get("bid_rate") or item.get("award_rate")) or "-",
            "진행상황": _safe(item.get("progress_status") or item.get("result_status")) or "-",
            "_result_id": item.get("result_id"),
            "_detail_url": _safe(item.get("detail_url")),
            "_opening_url": _safe(item.get("opening_result_url") or item.get("detail_url")),
            "_summary": _result_summary(item),
        }
    )

st.caption(
    "공고명에 마우스를 올리면 결과 요약이 표시되고, 클릭하면 나라장터 공고 원문이 열립니다. "
    "진행상황을 클릭하면 나라장터 개찰결과 페이지가 열리며, 왼쪽 체크박스를 선택하면 아래 상세조회가 표시됩니다."
)
result_frame = pd.DataFrame(rows)
grid_builder = GridOptionsBuilder.from_dataframe(result_frame)
grid_builder.configure_default_column(sortable=True, filter=True, resizable=True, suppressMovable=True)
column_widths = {
    "No": 58,
    "업무구분": 92,
    "구분": 92,
    "입찰공고번호": 178,
    "공고명": 310,
    "수요기관": 165,
    "개찰일시": 165,
    "참가수": 80,
    "낙찰예정자": 170,
    "투찰금액": 135,
    "투찰률(%)": 100,
    "진행상황": 105,
}
for column_name, width in column_widths.items():
    grid_builder.configure_column(column_name, width=width, minWidth=width)
for hidden_column in ("_result_id", "_detail_url", "_opening_url", "_summary"):
    grid_builder.configure_column(hidden_column, hide=True)
grid_builder.configure_column(
    "공고명",
    cellStyle={"color": "#2563eb", "cursor": "pointer"},
    tooltipField="_summary",
)
grid_builder.configure_column(
    "진행상황",
    cellStyle={"color": "#2563eb", "cursor": "pointer"},
)
for numeric_column in ("참가수", "투찰금액", "투찰률(%)"):
    grid_builder.configure_column(numeric_column, cellStyle={"textAlign": "right"})
grid_builder.configure_selection(selection_mode="single", use_checkbox=True, pre_selected_rows=[])
grid_options = grid_builder.build()
grid_options["tooltipShowDelay"] = 100
grid_options["tooltipHideDelay"] = 10000
grid_options["enableBrowserTooltips"] = False
grid_options["suppressRowClickSelection"] = True
grid_options["onCellClicked"] = JsCode(
    """
    function(event) {
      if (!event.colDef || !event.data) return;
      let url = '';
      if (event.colDef.field === '공고명') url = event.data._detail_url;
      if (event.colDef.field === '진행상황') url = event.data._opening_url;
      if (typeof url === 'string' && url.trim()) {
        window.open(url.trim(), '_blank', 'noopener,noreferrer');
      }
    }
    """
)

grid_response = AgGrid(
    result_frame,
    gridOptions=grid_options,
    theme="streamlit",
    height=min(620, 48 + (len(rows) * 38)),
    custom_css={
        ".ag-tooltip": {
            "white-space": "pre-line !important",
            "max-width": "460px !important",
            "line-height": "1.55 !important",
            "padding": "10px 12px !important",
        }
    },
    allow_unsafe_jscode=True,
    update_mode=GridUpdateMode.SELECTION_CHANGED,
    key="bid_result_search_table",
)

selected_records: list[dict] = []
selected_grid_rows = grid_response.get("selected_rows")
if isinstance(selected_grid_rows, pd.DataFrame):
    selected_records = selected_grid_rows.to_dict("records")
elif isinstance(selected_grid_rows, list):
    selected_records = selected_grid_rows

current_result_ids = {item.get("result_id") for item in items}
if selected_records:
    st.session_state.selected_bid_result_id = selected_records[0].get("_result_id")
else:
    st.session_state.selected_bid_result_id = None
if st.session_state.get("selected_bid_result_id") not in current_result_ids:
    st.session_state.selected_bid_result_id = None

selected_id = st.session_state.selected_bid_result_id
st.divider()
st.subheader("상세 조회")
if selected_id is None:
    st.info("검색 결과 왼쪽의 체크박스를 선택하면 해당 개찰결과의 상세 내용이 표시됩니다.")
    st.stop()

selected_item = next(item for item in items if item.get("result_id") == selected_id)
st.caption(f"{_notice_number(selected_item)} · {selected_item.get('notice_name') or '-'}")

info_cols = st.columns(4)
info_cols[0].metric("업무구분", selected_item.get("business_type") or "-")
info_cols[1].metric("낙찰예정자", selected_item.get("prospective_winner_name") or selected_item.get("winner_name") or "-")
info_cols[2].metric("투찰금액", _amount(selected_item.get("bid_amount") or selected_item.get("award_amount")) or "-")
info_cols[3].metric("투찰률", selected_item.get("bid_rate") or selected_item.get("award_rate") or "-")

detail_rows = [
    {"항목": "공고명", "내용": selected_item.get("notice_name")},
    {"항목": "공고번호", "내용": _notice_number(selected_item)},
    {"항목": "구분", "내용": selected_item.get("notice_status")},
    {"항목": "재입찰번호", "내용": selected_item.get("rebid_no")},
    {"항목": "수요기관", "내용": selected_item.get("demand_org_name")},
    {"항목": "공고기관", "내용": selected_item.get("notice_org_name")},
    {"항목": "계약방법", "내용": selected_item.get("contract_method")},
    {"항목": "낙찰자결정방법", "내용": selected_item.get("award_method")},
    {"항목": "입찰방식", "내용": selected_item.get("bid_method")},
    {"항목": "개찰일시", "내용": selected_item.get("open_date")},
    {"항목": "낙찰일자", "내용": selected_item.get("award_date")},
    {"항목": "진행상황", "내용": selected_item.get("progress_status") or selected_item.get("result_status")},
    {"항목": "참가수", "내용": selected_item.get("participant_count")},
    {"항목": "예정가격", "내용": _amount(selected_item.get("estimated_price"))},
    {"항목": "예산금액", "내용": _amount(selected_item.get("budget_amount"))},
    {"항목": "낙찰금액", "내용": _amount(selected_item.get("award_amount"))},
    {"항목": "낙찰률", "내용": selected_item.get("award_rate")},
    {"항목": "낙찰업체", "내용": selected_item.get("winner_name")},
    {"항목": "대표자", "내용": selected_item.get("winner_ceo_name")},
    {"항목": "사업자번호", "내용": selected_item.get("winner_business_no")},
]
if selected_item.get("matched_company_name"):
    detail_rows.extend(
        [
            {"항목": "검색매칭업체", "내용": selected_item.get("matched_company_name")},
            {"항목": "매칭업체 사업자번호", "내용": selected_item.get("matched_company_business_no")},
            {"항목": "매칭업체 순위", "내용": selected_item.get("matched_company_rank")},
            {"항목": "매칭업체 투찰금액", "내용": _amount(selected_item.get("matched_company_bid_amount"))},
            {"항목": "매칭업체 투찰률", "내용": selected_item.get("matched_company_bid_rate")},
            {"항목": "매칭업체 상태", "내용": selected_item.get("matched_company_status")},
            {"항목": "매칭업체 비고", "내용": selected_item.get("matched_company_note")},
        ]
    )
detail_rows = [{"항목": row["항목"], "내용": _safe(row.get("내용")) or "-"} for row in detail_rows]
st.dataframe(detail_rows, use_container_width=True, hide_index=True)

link_cols = st.columns(2)
if selected_item.get("detail_url"):
    link_cols[0].link_button("나라장터 공고 원문 열기", selected_item["detail_url"], use_container_width=True)
if selected_item.get("opening_result_url"):
    link_cols[1].link_button("나라장터 개찰결과 열기", selected_item["opening_result_url"], use_container_width=True)

st.divider()
st.subheader("참여업체 및 개찰 상세")
st.caption(
    "나라장터 낙찰정보서비스의 개찰완료/유찰/재입찰 응답을 기준으로 표시합니다. "
    "탈락 사유는 공식 비고·유찰사유가 있으면 그대로 표시하고, 없으면 순위/낙찰업체 비교 기준으로 추정합니다."
)

opening_cache_key = f"bid_opening_detail:{selected_item.get('result_id')}"
if opening_cache_key not in st.session_state:
    with st.spinner("참여업체와 개찰 상세를 조회하는 중입니다..."):
        try:
            st.session_state[opening_cache_key] = api.get_bid_result_opening(
                selected_item.get("bid_notice_no") or "",
                bid_notice_ord=selected_item.get("bid_notice_ord"),
                bid_clsfc_no=selected_item.get("bid_clsfc_no"),
                rebid_no=selected_item.get("rebid_no"),
                business_type=selected_item.get("business_type"),
                winner_name=selected_item.get("winner_name"),
            )
        except Exception as exc:
            st.session_state[opening_cache_key] = {
                "participants": [],
                "failure_reasons": [],
                "rebid_reasons": [],
                "errors": [str(exc)],
            }

opening_detail = st.session_state.get(opening_cache_key) or {}
for message in opening_detail.get("errors") or []:
    st.warning(message)

participants = opening_detail.get("participants") or []
detail_cols = st.columns(3)
detail_cols[0].metric("조회된 참여업체", f"{opening_detail.get('participant_count') or len(participants):,}")
detail_cols[1].metric("유찰 사유", f"{len(opening_detail.get('failure_reasons') or []):,}")
detail_cols[2].metric("재입찰 사유", f"{len(opening_detail.get('rebid_reasons') or []):,}")

if participants:
    participant_rows = []
    for participant in participants:
        participant_rows.append(
            {
                "순위": participant.get("rank") or "-",
                "업체명": participant.get("company_name") or "-",
                "사업자번호": participant.get("business_no") or "-",
                "대표자": participant.get("ceo_name") or "-",
                "투찰금액": _amount(participant.get("bid_amount")) or "-",
                "투찰률": participant.get("bid_rate") or "-",
                "투찰일시": participant.get("bid_datetime") or "-",
                "상태/추정사유": participant.get("loss_reason") or "-",
                "비고": participant.get("note") or "-",
            }
        )
    st.dataframe(participant_rows, use_container_width=True, hide_index=True)
else:
    st.info("이 공고의 업체별 개찰완료 정보가 응답에 포함되지 않았습니다. 공고번호/업무구분 또는 API 제공 범위를 확인하세요.")

reason_rows = []
for reason in opening_detail.get("failure_reasons") or []:
    reason_rows.append({"구분": "유찰", "사유": reason})
for reason in opening_detail.get("rebid_reasons") or []:
    reason_rows.append({"구분": "재입찰", "사유": reason})
if reason_rows:
    st.markdown("##### 유찰/재입찰 사유")
    st.dataframe(reason_rows, use_container_width=True, hide_index=True)
