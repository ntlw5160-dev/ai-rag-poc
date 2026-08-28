import calendar
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import math
import re
import time

import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P
from ui import hero
from utils import init_session, korean_date_picker, require_login, show_api_error

init_session()
require_login()

hero("입찰공고 검색", "나라장터 입찰공고를 검색하고 RFP 분석 후보를 확인합니다.")

public_business_types = ["물품", "일반용역", "기술용역", "공사", "기타"]
business_type_options = ["전체", *public_business_types]
page_size_options = [10, 30, 50, 100]

if "bid_search_page_no" not in st.session_state:
    st.session_state.bid_search_page_no = 1


def _months_ago(months: int) -> date:
    today = date.today()
    month_index = today.year * 12 + today.month - 1 - months
    year, zero_based_month = divmod(month_index, 12)
    month = zero_based_month + 1
    day = min(today.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _set_period(months: int) -> None:
    st.session_state.bid_search_start_date = _months_ago(months)
    st.session_state.bid_search_end_date = date.today()
    st.session_state.bid_search_page_no = 1


def _reset_search() -> None:
    st.session_state.bid_search_keyword = ""
    st.session_state.bid_search_demand_org = ""
    st.session_state.bid_search_start_date = _months_ago(1)
    st.session_state.bid_search_end_date = date.today()
    st.session_state.bid_search_min_price = ""
    st.session_state.bid_search_max_price = ""
    st.session_state.bid_search_business_types = business_type_options.copy()
    st.session_state.bid_search_business_types_previous = business_type_options.copy()
    st.session_state.bid_search_exclude_closed_active = False
    st.session_state.bid_search_page_size = 100
    st.session_state.bid_search_page_no = 1
    st.session_state.bid_search_result = None
    st.session_state.selected_bid_notice_id = None


search_defaults = {
    "bid_search_keyword": "",
    "bid_search_demand_org": "",
    "bid_search_min_price": "",
    "bid_search_max_price": "",
    "bid_search_business_types": business_type_options.copy(),
    "bid_search_business_types_previous": business_type_options.copy(),
    "bid_search_exclude_closed_active": False,
    "bid_search_page_size": 100,
}
for state_key, default_value in search_defaults.items():
    if state_key not in st.session_state:
        st.session_state[state_key] = default_value

# 이전 화면에서 저장된 숫자/민간 선택 상태를 새 입력 형식으로 안전하게 전환한다.
for price_state_key in ("bid_search_min_price", "bid_search_max_price"):
    previous_price = st.session_state.get(price_state_key)
    if previous_price is None:
        st.session_state[price_state_key] = ""
    elif isinstance(previous_price, (int, float)):
        st.session_state[price_state_key] = f"{int(previous_price):,}원"

saved_types = list(st.session_state.get("bid_search_business_types") or [])
if "전체" in saved_types:
    saved_types = business_type_options.copy()
else:
    saved_types = [item for item in saved_types if item in public_business_types]
st.session_state.bid_search_business_types = saved_types
st.session_state.bid_search_business_types_previous = saved_types.copy()


def _amount(value: str | None) -> str:
    if not value:
        return ""
    try:
        return f"{int(float(value)):,}"
    except Exception:
        return str(value)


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
    current = list(st.session_state.get("bid_search_business_types") or [])
    previous = list(st.session_state.get("bid_search_business_types_previous") or [])
    all_options = set(business_type_options)

    if "전체" in current and "전체" not in previous:
        current = business_type_options.copy()
    elif "전체" not in current and "전체" in previous:
        current = []
    elif "전체" in current and set(current) != all_options:
        current = [item for item in current if item != "전체"]

    st.session_state.bid_search_business_types = current
    st.session_state.bid_search_business_types_previous = current.copy()


def _toggle_exclude_closed() -> None:
    st.session_state.bid_search_exclude_closed_active = not bool(
        st.session_state.get("bid_search_exclude_closed_active", False)
    )
    st.session_state.bid_search_page_no = 1


def _safe(value: str | None) -> str:
    return str(value or "").strip()


def _notice_number(item: dict) -> str:
    number = _safe(item.get("bid_notice_no"))
    order = _safe(item.get("bid_notice_ord"))
    return f"{number}-{order}" if number and order else number


def _raw_value(item: dict, *keys: str) -> str:
    raw = item.get("raw") or {}
    for key in keys:
        value = _safe(raw.get(key))
        if value:
            return value
    return ""


def _notice_name_link(item: dict) -> str:
    url = _safe(item.get("detail_url") or item.get("original_url"))
    title = _safe(item.get("notice_name")).replace("\n", " ").replace("\r", " ")
    return f"{url}#notice-title={title}" if url else ""


def _posted_and_closed(item: dict) -> str:
    posted_at = _safe(item.get("notice_date")) or "-"
    closed_at = _safe(item.get("bid_close_datetime")) or "-"
    return f"{posted_at}\n({closed_at})"


def _notice_summary(item: dict) -> str:
    summary_items = [
        ("공고명", _safe(item.get("notice_name"))),
        ("용역구분", _raw_value(item, "srvceDivNm") or _safe(item.get("business_type"))),
        ("낙찰방법", _safe(item.get("award_method"))),
        ("재입찰", _raw_value(item, "rbidPermsnYn")),
        ("국내/국제입찰", _raw_value(item, "intrntnlBidYn", "intrntnlBidYnNm")),
        ("예가방법", _raw_value(item, "prearngPrceDcsnMthdNm")),
        ("수첩번호등록여부", _raw_value(item, "indstrytyLmtYn", "bidPrtcptLmtYn")),
        ("배정예산", _amount(item.get("budget_amount"))),
        ("추정가격", _amount(item.get("estimated_price"))),
    ]
    return "\n".join(f"{label}: {value or '-'}" for label, value in summary_items)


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
    name_cols = st.columns([1, 1], gap="large")
    with name_cols[0]:
        keyword = st.text_input("공고명", placeholder="공고명을 입력하세요", key="bid_search_keyword")
    with name_cols[1]:
        demand_org_name = st.text_input("수요기관", placeholder="수요기관명을 입력하세요", key="bid_search_demand_org")

    filter_cols = st.columns([1, 1], gap="large")
    with filter_cols[0]:
        date_cols = st.columns([1, 1, 0.72, 0.72, 0.95], gap="small")
        with date_cols[0]:
            start_date = korean_date_picker("공고시작일", _months_ago(1), "bid_search_start_date")
        with date_cols[1]:
            end_date = korean_date_picker("공고종료일", date.today(), "bid_search_end_date")
        with date_cols[2]:
            st.write("")
            st.button("최근1개월", on_click=_set_period, args=(1,), use_container_width=True)
        with date_cols[3]:
            st.write("")
            st.button("최근3개월", on_click=_set_period, args=(3,), use_container_width=True)
        with date_cols[4]:
            st.write("")
            st.button(
                "입찰마감제외",
                type=(
                    "primary"
                    if st.session_state.get("bid_search_exclude_closed_active", False)
                    else "secondary"
                ),
                on_click=_toggle_exclude_closed,
                use_container_width=True,
                help="나라장터의 입찰마감제외 조건을 적용합니다.",
            )
    with filter_cols[1]:
        price_cols = st.columns([1, 1], gap="large")
        with price_cols[0]:
            st.text_input(
                "추정가격 최소",
                placeholder="최소 금액",
                key="bid_search_min_price",
                on_change=_format_price_input,
                args=("bid_search_min_price",),
            )
        with price_cols[1]:
            st.text_input(
                "추정가격 최대",
                placeholder="최대 금액",
                key="bid_search_max_price",
                on_change=_format_price_input,
                args=("bid_search_max_price",),
            )

    action_cols = st.columns([1, 1], gap="large")
    with action_cols[0]:
        selected_business_types = st.pills(
            "업무구분",
            business_type_options,
            selection_mode="multi",
            key="bid_search_business_types",
            on_change=_sync_business_types,
        ) or []
    with action_cols[1]:
        page_action_cols = st.columns([1.15, 0.8, 0.9, 0.9], gap="small")
        with page_action_cols[0]:
            num_of_rows = st.selectbox(
                "페이지당 건수", page_size_options, key="bid_search_page_size"
            )
        with page_action_cols[1]:
            st.write("")
            apply_page_size = st.button("적용", use_container_width=True)
        with page_action_cols[2]:
            st.write("")
            st.button("초기화", on_click=_reset_search, use_container_width=True)
        with page_action_cols[3]:
            st.write("")
            submitted = st.button("검색", type="primary", use_container_width=True)

exclude_closed = bool(st.session_state.get("bid_search_exclude_closed_active", False))

try:
    min_estimated_price = _parse_price(st.session_state.get("bid_search_min_price"))
    max_estimated_price = _parse_price(st.session_state.get("bid_search_max_price"))
    price_input_error = None
except ValueError as exc:
    min_estimated_price = None
    max_estimated_price = None
    price_input_error = str(exc)


def run_bid_search(target_page_no: int) -> None:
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
    status_box.info("검색중 · 경과 0초")
    try:
        request_params = {
            "keyword": keyword.strip(),
            "demand_org_name": demand_org_name.strip(),
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "business_types": ",".join(chosen_types),
            "min_estimated_price": min_estimated_price,
            "max_estimated_price": max_estimated_price,
            "exclude_closed": exclude_closed,
            "latest_only": True,
            "page_no": int(target_page_no),
            "num_of_rows": int(num_of_rows),
        }
        clean_params = {key: value for key, value in request_params.items() if value not in (None, "")}
        request_headers = api._headers()
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(
                api._request,
                "GET",
                "/bids/search",
                params=clean_params,
                headers=request_headers,
                timeout=120,
            )
            displayed_elapsed = -1
            while not future.done():
                elapsed = int(time.perf_counter() - started_at)
                if elapsed != displayed_elapsed:
                    status_box.info(f"검색중 · 경과 {elapsed}초")
                    displayed_elapsed = elapsed
                time.sleep(0.2)
            st.session_state.bid_search_result = future.result()
        st.session_state.bid_search_page_no = int(target_page_no)
        st.session_state.selected_bid_notice_id = None
        elapsed = int(time.perf_counter() - started_at)
        status_box.success(f"검색완료 · 경과 {elapsed}초")
    except Exception as exc:
        elapsed = int(time.perf_counter() - started_at)
        status_box.error(f"검색실패 · 경과 {elapsed}초")
        show_api_error(exc)


if submitted:
    run_bid_search(1)
elif apply_page_size and st.session_state.get("bid_search_result"):
    run_bid_search(1)

result = st.session_state.get("bid_search_result")
if not result:
    st.info("검색 조건을 입력한 뒤 나라장터 입찰공고를 조회하세요.")
    st.stop()

if result.get("errors"):
    for message in result["errors"]:
        st.warning(message)

items = result.get("items") or []
st.caption(
    f"API 전체 {result.get('api_total_count', 0):,}건 중 현재 조회 범위에서 {result.get('filtered_count', 0):,}건이 검색되었습니다."
)

if not items:
    st.warning("검색 결과가 없습니다. 기간, 업무구분, 키워드를 조정하세요.")
    st.stop()

filtered_count = int(result.get("filtered_count") or 0)
current_page = int(result.get("page_no") or st.session_state.get("bid_search_page_no") or 1)
page_size = int(result.get("num_of_rows") or num_of_rows or 100)
total_pages = max(1, math.ceil(filtered_count / page_size)) if filtered_count else 1
start_index = ((current_page - 1) * page_size) + 1 if filtered_count else 0
end_index = min(current_page * page_size, filtered_count)

pager_cols = st.columns([1, 2, 1])
if pager_cols[0].button("← 이전 페이지", disabled=current_page <= 1, use_container_width=True, key="bid_search_prev_page"):
    run_bid_search(current_page - 1)
    st.rerun()
pager_cols[1].markdown(
                f"<div style='text-align:center;padding-top:0.45rem;color:#68736d'>"
    f"{start_index:,}–{end_index:,} / {filtered_count:,}건 · {current_page:,} / {total_pages:,} 페이지"
    f"</div>",
    unsafe_allow_html=True,
)
if pager_cols[2].button("다음 페이지 →", disabled=current_page >= total_pages, use_container_width=True, key="bid_search_next_page"):
    run_bid_search(current_page + 1)
    st.rerun()

rows = []
for row_offset, item in enumerate(items):
    rows.append(
        {
            "No": start_index + row_offset,
            "업무구분": item.get("business_type"),
            "구분": item.get("notice_status"),
            "입찰공고번호": _notice_number(item),
            "공고명": _notice_name_link(item),
            "수요기관": item.get("demand_org_name"),
            "게시일시\n(입찰마감일시)": _posted_and_closed(item),
            "단계": "입찰공고",
            "요약": _notice_summary(item),
        }
    )

st.caption(
    "공고명을 클릭하면 나라장터 원문이 열립니다. 요약 셀에 마우스를 올리면 전체 요약을 확인할 수 있으며, "
    "왼쪽 체크박스를 선택하면 아래에 해당 공고의 상세조회가 표시됩니다."
)
table_event = st.dataframe(
    rows,
    use_container_width=True,
    hide_index=True,
    row_height=38,
    column_config={
        "No": st.column_config.NumberColumn("No", width="small", format="%d"),
        "업무구분": st.column_config.TextColumn("업무구분", width="small"),
        "구분": st.column_config.TextColumn("구분", width="small"),
        "입찰공고번호": st.column_config.TextColumn("입찰공고번호", width="medium"),
        "공고명": st.column_config.LinkColumn(
            "공고명",
            width="large",
            display_text=r".*#notice-title=(.*)$",
            help="클릭하면 나라장터의 해당 공고 페이지가 열립니다.",
        ),
        "수요기관": st.column_config.TextColumn("수요기관", width="medium"),
        "게시일시\n(입찰마감일시)": st.column_config.TextColumn(
            "게시일시\n(입찰마감일시)", width="medium"
        ),
        "단계": st.column_config.TextColumn("단계", width="small"),
        "요약": st.column_config.TextColumn(
            "요약",
            width="small",
            help="셀에 마우스를 올리면 공고 요약 전체가 표시됩니다.",
        ),
    },
    on_select="rerun",
    selection_mode="single-row",
    key="bid_search_result_table",
)

selected_rows: list[int] = []
try:
    selected_rows = list(table_event.selection.rows)
except Exception:
    try:
        selected_rows = list((table_event.get("selection") or {}).get("rows") or [])
    except Exception:
        selected_rows = []

current_notice_ids = {item.get("notice_id") for item in items}
if selected_rows:
    selected_index = selected_rows[0]
    if 0 <= selected_index < len(items):
        st.session_state.selected_bid_notice_id = items[selected_index].get("notice_id")
    else:
        st.session_state.selected_bid_notice_id = None
else:
    st.session_state.selected_bid_notice_id = None

if st.session_state.get("selected_bid_notice_id") not in current_notice_ids:
    st.session_state.selected_bid_notice_id = None

selected_id = st.session_state.selected_bid_notice_id
st.divider()
st.subheader("상세 조회")
if selected_id is None:
    st.info("검색 결과 왼쪽의 체크박스를 선택하면 해당 공고의 상세 내용이 표시됩니다.")
    st.stop()

selected_item = next(item for item in items if item.get("notice_id") == selected_id)
st.caption(f"{_notice_number(selected_item)} · {selected_item.get('notice_name')}")
info_cols = st.columns(3)
info_cols[0].metric("업무구분", selected_item.get("business_type") or "-")
info_cols[1].metric("공고상태", selected_item.get("notice_status") or "-")
info_cols[2].metric("추정가격", _amount(selected_item.get("estimated_price")) or "-")

detail_rows = [
    {"항목": "공고명", "내용": selected_item.get("notice_name")},
    {"항목": "공고번호", "내용": _notice_number(selected_item)},
    {"항목": "수요기관", "내용": selected_item.get("demand_org_name")},
    {"항목": "공고기관", "내용": selected_item.get("notice_org_name")},
    {"항목": "계약방법", "내용": selected_item.get("contract_method")},
    {"항목": "낙찰자결정방법", "내용": selected_item.get("award_method")},
    {"항목": "입찰방식", "내용": selected_item.get("bid_method")},
    {"항목": "공고일자", "내용": selected_item.get("notice_date")},
    {"항목": "마감일자", "내용": selected_item.get("bid_close_datetime")},
]
st.dataframe(detail_rows, use_container_width=True, hide_index=True)

link_cols = st.columns(2)
if selected_item.get("detail_url"):
    link_cols[0].link_button("원문 공고 열기", selected_item["detail_url"], use_container_width=True)
if selected_item.get("original_url"):
    link_cols[1].link_button("상세 링크 열기", selected_item["original_url"], use_container_width=True)

attachments = selected_item.get("attachments") or []
st.subheader("첨부파일/RFP 링크")
if attachments:
    for attachment in attachments:
        file_name = attachment.get("file_name") or "첨부파일"
        file_url = attachment.get("file_url")
        if file_url:
            st.markdown(f"- [{file_name}]({file_url})")
        else:
            st.markdown(f"- {file_name}")
else:
    st.info("첨부파일 링크가 응답에 포함되지 않았습니다. 원문 공고에서 확인하세요.")

st.divider()
st.subheader("RFP 분석 대상으로 등록")
pdf_attachments = [
    attachment
    for attachment in attachments
    if _safe(attachment.get("file_name")).lower().endswith(".pdf") and attachment.get("file_url")
]
if not pdf_attachments:
    st.warning("등록 가능한 PDF 첨부파일이 없습니다. HWP/HWPX 파일은 현재 자동 등록 대상에서 제외합니다.")
else:
    pdf_labels = {attachment.get("file_name") or "첨부파일.pdf": attachment for attachment in pdf_attachments}
    default_project_name = selected_item.get("notice_name") or "나라장터 RFP"
    register_col, guide_col = st.columns([1.2, 0.8], gap="large")
    with register_col:
        selected_pdf_label = st.selectbox("등록할 PDF 첨부파일", list(pdf_labels.keys()))
        new_project_name = st.text_input("새 프로젝트명", value=default_project_name[:120])
        project_description = st.text_area(
            "프로젝트 설명",
            value=(
                f"나라장터 공고번호: {selected_item.get('bid_notice_no') or '-'}\n"
                f"수요기관: {selected_item.get('demand_org_name') or '-'}\n"
                f"공고기관: {selected_item.get('notice_org_name') or '-'}"
            ),
            height=110,
        )
        if st.button("새 프로젝트 생성 후 RFP 등록", type="primary", use_container_width=True):
            selected_attachment = pdf_labels[selected_pdf_label]
            try:
                registered = api.register_bid_rfp(
                    {
                        "project_name": new_project_name.strip(),
                        "project_description": project_description.strip() or None,
                        "notice_name": selected_item.get("notice_name") or selected_pdf_label,
                        "bid_notice_no": selected_item.get("bid_notice_no"),
                        "demand_org_name": selected_item.get("demand_org_name"),
                        "notice_org_name": selected_item.get("notice_org_name"),
                        "detail_url": selected_item.get("detail_url") or selected_item.get("original_url"),
                        "attachment_file_name": selected_attachment.get("file_name"),
                        "attachment_file_url": selected_attachment.get("file_url"),
                    }
                )
                st.session_state.selected_project_id = registered["project_id"]
                st.session_state.selected_document_id = registered["document_id"]
                st.session_state.projects = None
                st.session_state.analysis_status = None
                st.session_state.selected_analysis_id = None
                st.session_state.selected_analysis_version_id = None
                st.session_state.dashboard_notice = registered["message"]
                st.switch_page(P.SCR005_MAIN)
            except Exception as exc:
                show_api_error(exc)
    with guide_col:
        st.info("PDF 첨부파일을 다운로드해 새 프로젝트의 RFP 문서로 등록합니다. 등록 후 대시보드에서 qwen3 분석을 실행하세요.")
