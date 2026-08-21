from datetime import date, timedelta
import math
import time

import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from ui import hero
from utils import init_session, korean_date_picker, require_login, show_api_error

init_session()
require_login()

hero("입찰결과 조회", "나라장터 낙찰/개찰 결과를 검색하고 낙찰업체, 낙찰금액, 낙찰률을 확인합니다.")

business_types = ["전체", "서비스", "물품", "공사", "외자"]

if "bid_result_search_page_no" not in st.session_state:
    st.session_state.bid_result_search_page_no = 1


def _amount(value: str | None) -> str:
    if not value:
        return ""
    try:
        return f"{int(float(str(value).replace(',', ''))):,}"
    except Exception:
        return str(value)


def _safe(value: str | None) -> str:
    return str(value or "").strip()


def _date_text_input(label: str, value: date, key: str) -> date:
    raw = st.text_input(label, value=value.strftime("%Y/%m/%d"), placeholder="YYYY/MM/DD", key=key)
    normalized = raw.strip().replace(".", "/").replace("-", "/")
    try:
        year, month, day = [int(part) for part in normalized.split("/")]
        return date(year, month, day)
    except Exception:
        st.warning(f"{label}은 YYYY/MM/DD 형식으로 입력하세요. 예: 2026/07/21")
        return value


col1, col2 = st.columns(2)
with col1:
    keyword = st.text_input("검색 키워드", placeholder="공고명, 공고번호, 낙찰/참여업체명을 입력하세요")
    start_date = korean_date_picker("조회 시작일", date.today() - timedelta(days=30), "bid_result_search_start_date")
    business_type = st.selectbox("업무구분", business_types, index=0)
    num_of_rows = st.number_input("페이지당 건수", min_value=1, max_value=100, value=100, step=10)
with col2:
    demand_org_name = st.text_input("수요기관명", placeholder="수요기관명을 입력하세요")
    end_date = korean_date_picker("조회 종료일", date.today(), "bid_result_search_end_date")
    st.write("")
submitted = st.button("결과 조회", type="primary", use_container_width=True)


def run_bid_result_search(target_page_no: int) -> None:
    started_at = time.perf_counter()
    status_box = st.empty()
    status_box.info("조회중 · 경과 0초")
    try:
        st.session_state.bid_result_search_result = api.search_bid_results(
            keyword=keyword.strip(),
            demand_org_name=demand_org_name.strip(),
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            business_type=business_type,
            page_no=int(target_page_no),
            num_of_rows=int(num_of_rows),
        )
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

search_status = st.session_state.get("bid_result_search_status")
if search_status:
    label = "조회완료" if search_status.get("status") == "COMPLETED" else "조회실패"
    st.caption(f"{label} · 경과 {search_status.get('elapsed_seconds') or 0}초")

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
    run_bid_result_search(current_page - 1)
    st.rerun()
pager_cols[1].markdown(
                f"<div style='text-align:center;padding-top:0.45rem;color:#68736d'>"
    f"{start_index:,}–{end_index:,} / {filtered_count:,}건 · {current_page:,} / {total_pages:,} 페이지"
    f"</div>",
    unsafe_allow_html=True,
)
if pager_cols[2].button("다음 페이지 →", disabled=current_page >= total_pages, use_container_width=True, key="bid_result_next_page"):
    run_bid_result_search(current_page + 1)
    st.rerun()

rows = []
has_matched_company = any(item.get("matched_company_name") for item in items)
for item in items:
    row = {
        "입찰공고번호": item.get("bid_notice_no"),
        "공고명": item.get("notice_name"),
        "수요기관": item.get("demand_org_name"),
        "공고기관": item.get("notice_org_name"),
        "개찰일시": item.get("open_date"),
        "낙찰일자": item.get("award_date"),
        "진행상태": item.get("result_status"),
        "업무구분": item.get("business_type"),
        "낙찰업체": item.get("winner_name"),
        "낙찰금액": _amount(item.get("award_amount")),
        "낙찰률": item.get("award_rate"),
        "상세 링크": item.get("detail_url"),
    }
    if has_matched_company:
        row["검색매칭업체"] = item.get("matched_company_name") or ""
        row["매칭업체상태"] = item.get("matched_company_status") or ""
    rows.append(row)

st.caption("표에서 공고번호, 공고명, 수요기관 등 어느 셀이든 클릭하면 해당 결과의 상세조회가 아래에 표시됩니다.")
table_event = st.dataframe(
    rows,
    use_container_width=True,
    hide_index=True,
    column_config={"상세 링크": st.column_config.LinkColumn("상세 링크", display_text="나라장터")},
    on_select="rerun",
    selection_mode="single-row",
    key="bid_result_search_table",
)

selected_rows: list[int] = []
try:
    selected_rows = list(table_event.selection.rows)
except Exception:
    try:
        selected_rows = list((table_event.get("selection") or {}).get("rows") or [])
    except Exception:
        selected_rows = []

current_result_ids = {item.get("result_id") for item in items}
if selected_rows:
    selected_index = selected_rows[0]
    if 0 <= selected_index < len(items):
        st.session_state.selected_bid_result_id = items[selected_index].get("result_id")

if st.session_state.get("selected_bid_result_id") not in current_result_ids:
    st.session_state.selected_bid_result_id = items[0].get("result_id")

selected_id = st.session_state.selected_bid_result_id
selected_item = next((item for item in items if item.get("result_id") == selected_id), items[0])

st.divider()
st.subheader("상세 조회")
st.caption(f"{selected_item.get('bid_notice_no') or '-'} · {selected_item.get('notice_name') or '-'}")

info_cols = st.columns(4)
info_cols[0].metric("업무구분", selected_item.get("business_type") or "-")
info_cols[1].metric("낙찰업체", selected_item.get("winner_name") or "-")
info_cols[2].metric("낙찰금액", _amount(selected_item.get("award_amount")) or "-")
info_cols[3].metric("낙찰률", selected_item.get("award_rate") or "-")

detail_rows = [
    {"항목": "공고명", "내용": selected_item.get("notice_name")},
    {"항목": "공고번호", "내용": f"{selected_item.get('bid_notice_no') or '-'} - {selected_item.get('bid_notice_ord') or '-'}"},
    {"항목": "수요기관", "내용": selected_item.get("demand_org_name")},
    {"항목": "공고기관", "내용": selected_item.get("notice_org_name")},
    {"항목": "계약방법", "내용": selected_item.get("contract_method")},
    {"항목": "낙찰자결정방법", "내용": selected_item.get("award_method")},
    {"항목": "입찰방식", "내용": selected_item.get("bid_method")},
    {"항목": "개찰일시", "내용": selected_item.get("open_date")},
    {"항목": "낙찰일자", "내용": selected_item.get("award_date")},
    {"항목": "진행상태", "내용": selected_item.get("result_status")},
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

if selected_item.get("detail_url"):
    st.link_button("나라장터 상세 열기", selected_item["detail_url"], use_container_width=True)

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
