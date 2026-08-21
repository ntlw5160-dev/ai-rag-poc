from datetime import date, timedelta
import math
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

business_types = ["전체", "서비스", "물품", "공사", "외자"]
notice_types = ["전체", "등록공고", "정정공고", "재공고"]

if "bid_search_page_no" not in st.session_state:
    st.session_state.bid_search_page_no = 1


def _amount(value: str | None) -> str:
    if not value:
        return ""
    try:
        return f"{int(float(value)):,}"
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
    keyword = st.text_input("검색 키워드", placeholder="공고명을 입력하세요")
    start_date = korean_date_picker("공고 시작일", date.today() - timedelta(days=7), "bid_search_start_date")
    business_type = st.selectbox("업무구분", business_types, index=0)
    num_of_rows = st.number_input("페이지당 건수", min_value=1, max_value=100, value=100, step=10)
with col2:
    demand_org_name = st.text_input("수요기관명", placeholder="수요기관명을 입력하세요")
    end_date = korean_date_picker("공고 종료일", date.today(), "bid_search_end_date")
    notice_type = st.selectbox("공고유형", notice_types, index=0)
    st.write("")
submitted = st.button("검색", type="primary", use_container_width=True)


def run_bid_search(target_page_no: int) -> None:
    started_at = time.perf_counter()
    status_box = st.empty()
    status_box.info("검색중 · 경과 0초")
    try:
        st.session_state.bid_search_result = api.search_bids(
            keyword=keyword.strip(),
            demand_org_name=demand_org_name.strip(),
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            business_type=business_type,
            notice_type=None if notice_type == "전체" else notice_type,
            page_no=int(target_page_no),
            num_of_rows=int(num_of_rows),
        )
        st.session_state.bid_search_page_no = int(target_page_no)
        st.session_state.selected_bid_notice_id = None
        elapsed = int(time.perf_counter() - started_at)
        st.session_state.bid_search_status = {"status": "COMPLETED", "elapsed_seconds": elapsed}
        status_box.success(f"검색완료 · 경과 {elapsed}초")
    except Exception as exc:
        elapsed = int(time.perf_counter() - started_at)
        st.session_state.bid_search_status = {"status": "FAILED", "elapsed_seconds": elapsed}
        status_box.error(f"검색실패 · 경과 {elapsed}초")
        show_api_error(exc)


if submitted:
    run_bid_search(1)

search_status = st.session_state.get("bid_search_status")
if search_status:
    label = "검색완료" if search_status.get("status") == "COMPLETED" else "검색실패"
    st.caption(f"{label} · 경과 {search_status.get('elapsed_seconds') or 0}초")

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
for item in items:
    rows.append(
        {
            "입찰공고번호": item.get("bid_notice_no"),
            "공고명": item.get("notice_name"),
            "수요기관": item.get("demand_org_name"),
            "공고기관": item.get("notice_org_name"),
            "공고일자": item.get("notice_date"),
            "입찰마감일시": item.get("bid_close_datetime"),
            "공고상태": item.get("notice_status"),
            "업무구분": item.get("business_type"),
            "예산/추정가격": _amount(item.get("budget_amount") or item.get("estimated_price")),
            "상세 링크": item.get("detail_url"),
        }
    )

st.caption("표에서 공고번호, 공고명, 수요기관 등 어느 셀이든 클릭하면 해당 공고의 상세조회가 아래에 표시됩니다.")
table_event = st.dataframe(
    rows,
    use_container_width=True,
    hide_index=True,
    column_config={"상세 링크": st.column_config.LinkColumn("상세 링크", display_text="나라장터")},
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

if st.session_state.get("selected_bid_notice_id") not in current_notice_ids:
    st.session_state.selected_bid_notice_id = items[0].get("notice_id")

selected_id = st.session_state.selected_bid_notice_id
selected_item = next((item for item in items if item.get("notice_id") == selected_id), items[0])

st.divider()
st.subheader("상세 조회")
st.caption(f"{selected_item.get('bid_notice_no')} · {selected_item.get('notice_name')}")
info_cols = st.columns(3)
info_cols[0].metric("업무구분", selected_item.get("business_type") or "-")
info_cols[1].metric("공고상태", selected_item.get("notice_status") or "-")
info_cols[2].metric("예산/추정가격", _amount(selected_item.get("budget_amount") or selected_item.get("estimated_price")) or "-")

detail_rows = [
    {"항목": "공고명", "내용": selected_item.get("notice_name")},
    {"항목": "공고번호", "내용": f"{selected_item.get('bid_notice_no')} - {selected_item.get('bid_notice_ord')}"},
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
