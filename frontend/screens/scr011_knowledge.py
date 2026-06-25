import time

import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from navigation import P, page_link
from ui import hero
from utils import build_document_options, document_display_name, init_session, load_projects, require_admin, show_api_error

init_session()
require_admin()

hero("지식 관리", "참고문서를 등록하고 qwen3 분석 및 재분석에 활용할 프로젝트 지식 청크를 생성합니다.")

try:
    projects = st.session_state.get("projects") or load_projects()
except Exception as exc:
    show_api_error(exc)
    projects = []

if not projects:
    st.info("프로젝트가 없습니다. 아래에서 바로 생성할 수 있습니다.")
    with st.form("knowledge_new_project_empty"):
        project_name = st.text_input("프로젝트명", placeholder="예: 생성형 AI 플랫폼 구축")
        project_description = st.text_input("설명", placeholder="프로젝트 설명")
        create_project = st.form_submit_button("프로젝트 생성", type="primary", use_container_width=True)
    if create_project:
        if not project_name.strip():
            st.error("프로젝트명을 입력해 주세요.")
        else:
            try:
                project = api.create_project(
                    {
                        "project_name": project_name.strip(),
                        "description": project_description.strip() or None,
                        "created_by": st.session_state.user_id,
                    }
                )
                st.session_state.selected_project_id = project["project_id"]
                load_projects()
                st.success(f"프로젝트를 생성했습니다: {project['project_name']}")
                st.rerun()
            except Exception as exc:
                show_api_error(exc)
    st.stop()

project_labels = {
    f"{project['project_id']} - {project['project_name']}": project["project_id"]
    for project in projects
}
default_project_label = next(
    (
        label
        for label, selected_id in project_labels.items()
        if selected_id == st.session_state.get("selected_project_id")
    ),
    next(iter(project_labels)),
)
selected_project_label = st.selectbox(
    "프로젝트 선택",
    list(project_labels),
    index=list(project_labels).index(default_project_label),
)
project_id = project_labels[selected_project_label]
st.session_state.selected_project_id = project_id

with st.expander("새 프로젝트 생성"):
    with st.form("knowledge_new_project"):
        project_name = st.text_input("프로젝트명", placeholder="예: 생성형 AI 플랫폼 구축")
        project_description = st.text_input("설명", placeholder="프로젝트 설명")
        create_project = st.form_submit_button("프로젝트 생성", type="primary", use_container_width=True)
    if create_project:
        if not project_name.strip():
            st.error("프로젝트명을 입력해 주세요.")
        else:
            try:
                project = api.create_project(
                    {
                        "project_name": project_name.strip(),
                        "description": project_description.strip() or None,
                        "created_by": st.session_state.user_id,
                    }
                )
                st.session_state.selected_project_id = project["project_id"]
                load_projects()
                st.success(f"프로젝트를 생성했습니다: {project['project_name']}")
                st.rerun()
            except Exception as exc:
                show_api_error(exc)

try:
    project_documents = api.list_documents(project_id=project_id)
except Exception as exc:
    show_api_error(exc)
    project_documents = []

upload_col, job_col = st.columns(2, gap="large")

with upload_col:
    st.subheader("참고문서 등록")
    uploaded_files = st.file_uploader(
        "PDF 파일",
        type=["pdf"],
        accept_multiple_files=True,
        help="파일당 최대 200MB이며 여러 PDF를 한 번에 등록할 수 있습니다.",
    )
    document_type_labels = {
        "제안서": "PROPOSAL",
        "제안요청서": "RFP",
        "기타": "COMPANY",
    }
    selected_document_type = st.selectbox("문서 유형", list(document_type_labels))

    files = list(uploaded_files or [])
    single_file = files[0] if len(files) == 1 else None
    title = st.text_input(
        "문서명",
        value=single_file.name if single_file else "",
        disabled=len(files) != 1,
        help="파일을 여러 개 선택하면 각 파일명이 문서명으로 등록됩니다.",
    )
    existing_file_names = {
        (document.get("original_file_name") or document_display_name(document)).casefold()
        for document in project_documents
    }
    duplicate_names = sorted(
        {uploaded.name for uploaded in files if uploaded.name.casefold() in existing_file_names}
    )

    if len(files) > 1:
        st.caption(f"선택한 파일 {len(files)}개는 각 파일명으로 등록됩니다.")

    upload_confirmed = False
    if duplicate_names:
        st.warning(
            "이미 지식관리 문서로 등록된 동일한 파일명이 있습니다: "
            + ", ".join(duplicate_names)
            + ". 그래도 새 문서로 등록할까요?"
        )
        upload_confirmed = st.button("중복 파일도 등록", type="primary", use_container_width=True)
    else:
        upload_confirmed = st.button(
            "참고문서 등록",
            type="primary",
            use_container_width=True,
            disabled=not files,
        )

    if upload_confirmed:
        uploaded_document_ids: list[int] = []
        failed_files: list[str] = []
        for uploaded in files:
            file_title = (title.strip() or uploaded.name) if len(files) == 1 else uploaded.name
            try:
                result = api.upload_document(
                    {
                        "project_id": str(project_id),
                        "document_type_code": document_type_labels[selected_document_type],
                        "title": file_title,
                        "uploader_id": str(st.session_state.user_id),
                    },
                    uploaded.name,
                    uploaded.getvalue(),
                )
                uploaded_document_ids.append(result["document_id"])
            except Exception as exc:
                failed_files.append(uploaded.name)
                show_api_error(exc)

        if uploaded_document_ids:
            st.session_state.selected_document_id = uploaded_document_ids[-1]
            st.success(f"참고문서 {len(uploaded_document_ids)}개를 등록했습니다.")
            if failed_files:
                st.warning("등록하지 못한 파일: " + ", ".join(failed_files))
            st.rerun()

with job_col:
    st.subheader("지식화 작업")
    if not project_documents:
        st.info("선택한 프로젝트에 등록된 문서가 없습니다.")
        document_id = None
    else:
        document_options = build_document_options(project_documents)
        document_labels = {label: selected_id for label, selected_id in document_options}
        default_document_label = next(
            (
                label
                for label, selected_id in document_options
                if selected_id == st.session_state.get("selected_document_id")
            ),
            document_options[0][0],
        )
        selected_document_label = st.selectbox(
            "지식화 대상 문서",
            list(document_labels),
            index=list(document_labels).index(default_document_label),
        )
        document_id = document_labels[selected_document_label]
        st.session_state.selected_document_id = document_id

    st.caption("완료된 같은 프로젝트의 모든 지식화 문서는 qwen3 분석 및 재분석의 참고 근거로 활용됩니다.")
    c1, c2, c3 = st.columns(3)
    with c1:
        if st.button("지식화 실행", type="primary", use_container_width=True, disabled=not document_id):
            try:
                job = api.build_knowledge(int(document_id), st.session_state.user_id)
                st.session_state.selected_knowledge_job_id = job["knowledge_job_id"]
                st.session_state.knowledge_status = job
                st.rerun()
            except Exception as exc:
                show_api_error(exc)
    with c2:
        if st.button("진행 상황 조회", use_container_width=True):
            job_id = st.session_state.get("selected_knowledge_job_id")
            if not job_id:
                st.warning("먼저 지식화 작업을 실행해 주세요.")
            else:
                try:
                    st.session_state.knowledge_status = api.get_knowledge_job(int(job_id))
                except Exception as exc:
                    show_api_error(exc)
    with c3:
        if st.button("작업 목록", use_container_width=True, disabled=not document_id):
            try:
                st.session_state.knowledge_jobs = api.list_knowledge_jobs(document_id=int(document_id))
            except Exception as exc:
                show_api_error(exc)

    progress = st.session_state.get("knowledge_status")
    if progress:
        labels = {
            "QUEUED": "지식화 대기 중",
            "PENDING": "지식화 대기 중",
            "IN_PROGRESS": "지식화 진행 중",
            "COMPLETED": "지식화 완료",
            "FAILED": "지식화 실패",
        }
        message = (
            f"{labels.get(progress.get('status'), progress.get('status'))} · "
            f"청크 {progress.get('chunk_count') or 0}개 · "
            f"임베딩 {progress.get('embedding_count') or 0}개"
        )
        if progress.get("status") == "COMPLETED":
            st.success(message)
        elif progress.get("status") == "FAILED":
            st.error(progress.get("error_message") or message)
        else:
            st.info(message)

        if progress.get("status") in {"PENDING", "QUEUED", "IN_PROGRESS"}:
            time.sleep(3)
            try:
                st.session_state.knowledge_status = api.get_knowledge_job(
                    int(progress["knowledge_job_id"])
                )
            except Exception as exc:
                show_api_error(exc)
            st.rerun()

jobs = st.session_state.get("knowledge_jobs", [])
if jobs:
    st.divider()
    st.subheader("지식화 작업 목록")
    st.dataframe(jobs, use_container_width=True, hide_index=True)
    page_link(P.SCR012_KNOWLEDGE_DETAIL, label="지식화 상세 보기", icon=":material/search_insights:")

st.divider()
st.subheader("프로젝트 지식 카드")
try:
    cards = api.list_project_knowledge_cards(project_id=int(project_id), limit=20)
except Exception as exc:
    show_api_error(exc)
    cards = []

if cards:
    card_rows = [
        {
            "카드번호": card.get("knowledge_card_id"),
            "문서명": card.get("document_name"),
            "사업유형": card.get("business_type"),
            "구축환경": card.get("environment"),
            "요구사항 수": len(card.get("requirements") or []),
            "전략 수": len(card.get("strategies") or []),
            "리스크 수": len(card.get("risks") or []),
        }
        for card in cards
    ]
    st.dataframe(card_rows, use_container_width=True, hide_index=True)
    for card in cards[:5]:
        with st.expander(f"{card.get('document_name') or '문서'} · {card.get('business_type') or '지식 카드'}"):
            st.markdown(card.get("summary") or "요약 없음")
            if card.get("strategies"):
                st.markdown("**과거 제안 전략**")
                st.write(card.get("strategies"))
            if card.get("risks"):
                st.markdown("**리스크/주의사항**")
                st.write(card.get("risks"))
else:
    st.caption("아직 생성된 프로젝트 지식 카드가 없습니다. 지식화 완료 후 자동 생성됩니다.")

st.divider()
st.subheader("프로젝트 경험 자산")
st.caption("지식화된 문서에서 추출한 제안 대응, 전략, 차별화 포인트, 리스크를 검토합니다. 신규 RFP 분석과 재분석의 추천 근거로 사용됩니다.")

try:
    experience = api.get_project_experience(int(project_id))
except Exception as exc:
    show_api_error(exc)
    experience = {}

if st.button("경험 자산 재생성", type="primary", use_container_width=True):
    try:
        result = api.rebuild_project_experience(int(project_id))
        st.success(f"경험 자산을 재생성했습니다. 작업 {result.get('rebuilt_jobs', 0)}건, 문서 {result.get('rebuilt_documents', 0)}건")
        st.rerun()
    except Exception as exc:
        show_api_error(exc)

asset_tabs = st.tabs(["제안 대응", "전략 패턴", "차별화 포인트", "리스크 패턴"])
with asset_tabs[0]:
    rows = experience.get("proposal_responses") or []
    if rows:
        st.dataframe([
            {"문서ID": item.get("document_id"), "코드": item.get("response_code"), "분류": item.get("response_category"), "제안 대응": item.get("response_title"), "근거": item.get("source_anchor") or "-"}
            for item in rows
        ], use_container_width=True, hide_index=True)
        for item in rows[:5]:
            with st.expander(item.get("response_title") or "제안 대응"):
                st.write(item.get("response_text") or "내용 없음")
    else:
        st.info("아직 제안서에서 추출된 대응 자산이 없습니다. 문서 유형이 제안서인 파일을 지식화하세요.")

with asset_tabs[1]:
    rows = experience.get("strategy_patterns") or []
    if rows:
        st.dataframe([
            {"전략": item.get("pattern_name"), "분류": item.get("pattern_category"), "근거": item.get("source_anchor") or "-", "검수상태": item.get("quality_status")}
            for item in rows
        ], use_container_width=True, hide_index=True)
        strategy_map = {item["strategy_pattern_id"]: item for item in rows}
        selected_id = st.selectbox("검수할 전략 패턴", list(strategy_map), format_func=lambda value: strategy_map[value].get("pattern_name") or str(value), key="strategy_quality_target")
        selected_status = st.selectbox("전략 검수 상태", ["DRAFT", "REVIEWING", "APPROVED", "REJECTED", "ARCHIVED"], index=["DRAFT", "REVIEWING", "APPROVED", "REJECTED", "ARCHIVED"].index(strategy_map[selected_id].get("quality_status") or "DRAFT"), key="strategy_quality_status")
        if st.button("전략 검수 상태 저장", use_container_width=True):
            try:
                api.update_experience_asset("strategy", int(selected_id), selected_status)
                st.success("전략 패턴 검수 상태를 저장했습니다.")
                st.rerun()
            except Exception as exc:
                show_api_error(exc)
    else:
        st.info("아직 전략 패턴이 없습니다.")

with asset_tabs[2]:
    rows = experience.get("differentiation_patterns") or []
    if rows:
        st.dataframe([
            {"차별화 포인트": item.get("differentiation_name"), "분류": item.get("differentiation_category"), "근거": item.get("source_anchor") or "-", "검수상태": item.get("quality_status")}
            for item in rows
        ], use_container_width=True, hide_index=True)
        diff_map = {item["differentiation_pattern_id"]: item for item in rows}
        selected_id = st.selectbox("검수할 차별화 포인트", list(diff_map), format_func=lambda value: diff_map[value].get("differentiation_name") or str(value), key="diff_quality_target")
        selected_status = st.selectbox("차별화 검수 상태", ["DRAFT", "REVIEWING", "APPROVED", "REJECTED", "ARCHIVED"], index=["DRAFT", "REVIEWING", "APPROVED", "REJECTED", "ARCHIVED"].index(diff_map[selected_id].get("quality_status") or "DRAFT"), key="diff_quality_status")
        if st.button("차별화 검수 상태 저장", use_container_width=True):
            try:
                api.update_experience_asset("differentiation", int(selected_id), selected_status)
                st.success("차별화 포인트 검수 상태를 저장했습니다.")
                st.rerun()
            except Exception as exc:
                show_api_error(exc)
    else:
        st.info("아직 차별화 포인트가 없습니다.")

with asset_tabs[3]:
    rows = experience.get("risk_patterns") or []
    if rows:
        st.dataframe([
            {"리스크": item.get("risk_name"), "분류": item.get("risk_category"), "대응": item.get("mitigation_text") or "-", "근거": item.get("source_anchor") or "-", "검수상태": item.get("quality_status")}
            for item in rows
        ], use_container_width=True, hide_index=True)
        risk_map = {item["risk_pattern_id"]: item for item in rows}
        selected_id = st.selectbox("검수할 리스크 패턴", list(risk_map), format_func=lambda value: risk_map[value].get("risk_name") or str(value), key="risk_quality_target")
        selected_status = st.selectbox("리스크 검수 상태", ["DRAFT", "REVIEWING", "APPROVED", "REJECTED", "ARCHIVED"], index=["DRAFT", "REVIEWING", "APPROVED", "REJECTED", "ARCHIVED"].index(risk_map[selected_id].get("quality_status") or "DRAFT"), key="risk_quality_status")
        if st.button("리스크 검수 상태 저장", use_container_width=True):
            try:
                api.update_experience_asset("risk", int(selected_id), selected_status)
                st.success("리스크 패턴 검수 상태를 저장했습니다.")
                st.rerun()
            except Exception as exc:
                show_api_error(exc)
    else:
        st.info("아직 리스크 패턴이 없습니다.")
st.divider()
page_link(P.SCR008_ADMIN, label="관리자 홈", icon=":material/admin_panel_settings:")