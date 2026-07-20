import time

import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from constants import RESULT_TYPE_LABELS
from navigation import P
from ui import hero
from utils import (
    build_document_options,
    init_session,
    load_projects,
    load_rfp_documents,
    require_login,
    show_api_error,
    sync_analysis_results,
    strip_legacy_analysis_html,
)

init_session()
require_login()

hero("RFP 분석 결과", "분석 결과, 요구사항 대응, 실제 지식 근거를 한 화면에서 검토합니다.")

projects = st.session_state.get("projects")
if projects is None:
    try:
        projects = load_projects()
    except Exception as exc:
        show_api_error(exc)
        projects = []

if not projects:
    st.warning("프로젝트가 없습니다. 대시보드에서 프로젝트를 먼저 생성하세요.")
    st.page_link(P.SCR005_MAIN, label="대시보드로 이동", icon=":material/dashboard:")
    st.stop()

project_labels = {p["project_name"]: p["project_id"] for p in projects}
default_project_name = next(
    (p["project_name"] for p in projects if p["project_id"] == st.session_state.get("selected_project_id")),
    list(project_labels.keys())[0],
)

select_col, load_col = st.columns([1, 1], gap="large")
with select_col:
    selected_project_name = st.selectbox(
        "프로젝트",
        list(project_labels.keys()),
        index=list(project_labels.keys()).index(default_project_name),
    )
    project_id = project_labels[selected_project_name]
    if st.session_state.get("selected_project_id") != project_id:
        st.session_state.selected_analysis_id = None
        st.session_state.selected_analysis_version_id = None
        st.session_state.selected_analysis_document_id = None
        st.session_state.selected_analysis_project_id = None
        st.session_state.analysis_results = None
        st.session_state.results_context_key = None
    st.session_state.selected_project_id = project_id

    try:
        rfp_docs = load_rfp_documents(project_id)
    except Exception as exc:
        show_api_error(exc)
        st.stop()
    if not rfp_docs:
        st.info("선택한 프로젝트에 업로드된 RFP PDF가 없습니다.")
        st.stop()

    doc_options = build_document_options(rfp_docs)
    doc_labels = {label: doc_id for label, doc_id in doc_options}
    default_doc_label = next(
        (label for label, did in doc_options if did == st.session_state.get("selected_document_id")),
        doc_options[0][0],
    )
    selected_doc_label = st.selectbox(
        "RFP PDF 파일",
        list(doc_labels.keys()),
        index=list(doc_labels.keys()).index(default_doc_label),
    )
    document_id = doc_labels[selected_doc_label]
    selected_doc_name = selected_doc_label
    if st.session_state.get("selected_document_id") != document_id:
        st.session_state.selected_analysis_id = None
        st.session_state.selected_analysis_version_id = None
        st.session_state.selected_analysis_document_id = None
        st.session_state.selected_analysis_project_id = None
        st.session_state.analysis_results = None
        st.session_state.results_context_key = None
    st.session_state.selected_document_id = document_id

with load_col:
    st.caption("프로젝트 또는 RFP 파일을 바꾸면 해당 파일의 최신 분석 결과를 자동으로 불러옵니다.")
    if st.button("결과 새로고침", type="primary", use_container_width=True):
        st.session_state.results_context_key = None
        st.rerun()

loaded = False
direct_version_id = st.session_state.get("selected_analysis_version_id")
direct_analysis_id = st.session_state.get("selected_analysis_id")
direct_document_id = st.session_state.get("selected_analysis_document_id")
direct_project_id = st.session_state.get("selected_analysis_project_id")
if direct_version_id and direct_analysis_id and direct_document_id == document_id and direct_project_id == project_id:
    version_context_key = f"{project_id}:{document_id}:version:{direct_version_id}"
    try:
        if st.session_state.get("results_context_key") != version_context_key or not st.session_state.get("analysis_results"):
            version_detail = api.get_analysis_version(int(direct_version_id))
            st.session_state.analysis_results = api.get_analysis_results(int(direct_version_id))
            st.session_state.selected_version_no = version_detail.get("version_no")
            st.session_state.results_context_key = version_context_key
        loaded = True
    except Exception as exc:
        show_api_error(exc)
        loaded = False
else:
    try:
        loaded = sync_analysis_results(project_id, document_id)
    except Exception as exc:
        show_api_error(exc)
        loaded = False

analysis_id = st.session_state.get("selected_analysis_id")
version_id = st.session_state.get("selected_analysis_version_id")
version_no = st.session_state.get("selected_version_no")
if loaded and version_id:
    st.caption(
        f"프로젝트: {selected_project_name} · 파일: {selected_doc_name} · "
        f"버전 {version_no} (ID: {version_id})"
    )
elif not loaded:
    st.warning("선택한 파일에 대한 완료된 분석 결과가 없습니다. 대시보드에서 분석을 먼저 실행하세요.")

data = st.session_state.get("analysis_results")
if not data:
    st.stop()

ordered_codes = ["REPORT", "BIZ", "ELIG", "REQ", "GUIDE", "EVAL", "DOC", "RISK", "ETC"]
results_by_code = {item["result_type_code"]: item for item in data["results"]}
display_codes = [code for code in ordered_codes if code in results_by_code and not (code == "ETC" and "RISK" in results_by_code)]

try:
    experience = api.get_project_experience(int(project_id))
except Exception as exc:
    show_api_error(exc)
    experience = {}

knowledge_evidence = data.get("knowledge_evidence") or []
cards = experience.get("knowledge_cards") or []
responses = experience.get("proposal_responses") or []
strategies = experience.get("strategy_patterns") or []
differentiations = experience.get("differentiation_patterns") or []
risks = experience.get("risk_patterns") or []
requirements_for_stats = []
if version_id:
    try:
        _workbench_for_stats = api.get_rfp_workbench(int(version_id))
        requirements_for_stats = _workbench_for_stats.get("requirements", [])
    except Exception:
        requirements_for_stats = []
false_requirement_prefixes = {"AES", "ARIA", "DES", "RSA", "SHA", "SSL", "TLS"}
requirements_for_stats = [
    item
    for item in requirements_for_stats
    if (item.get("requirement_category") or "").upper() not in false_requirement_prefixes
    and str(item.get("requirement_code") or "").upper().split("-", 1)[0] not in false_requirement_prefixes
]

st.markdown(
    f"""
<div class="result-titlebar">
  <div>
    <div class="breadcrumb">홈 &gt; 분석 관리 &gt; 분석 결과</div>
    <h2>RFP 분석 결과 (v{version_no or 1}.0)</h2>
  </div>
  <div class="title-actions">
    <span class="status-pill">분석완료</span>
    <span class="model-pill">qwen3 / bge-m3</span>
  </div>
</div>
""",
    unsafe_allow_html=True,
)

category_labels = {
    "ECR": "ECR(장비)",
    "FUN": "FUN(기능)",
    "INT": "INT(인터페이스)",
    "DAR": "DAR(데이터)",
    "TER": "TER(테스트)",
    "SFR": "SFR(기능)",
    "PER": "PER(성능)",
    "SIR": "SIR(인터페이스)",
    "SRR": "SRR(신뢰성)",
    "SER": "SER(보안)",
    "QUR": "QUR(품질)",
    "PSR": "PSR(프로젝트지원)",
    "PMR": "PMR(프로젝트관리)",
    "MPR": "MPR(유지관리수행)",
    "MHR": "MHR(유지관리인력)",
    "COR": "COR(제약)",
    "GEN": "GEN(일반)",
}
category_descriptions = {
    "ECR": "목표사업 수행에 필요한 하드웨어·소프트웨어 등 시스템/장비 도입 요구사항",
    "FUN": "목표시스템이 반드시 수행해야 하는 기능 요구사항",
    "INT": "목표시스템과 외부 시스템, 사용자 인터페이스 연계 요구사항",
    "DAR": "데이터 구축, 이관, 변환, 보안 등 데이터 관련 요구사항",
    "TER": "성능 테스트, 통합/검증 테스트 등 시험 요구사항",
    "SFR": "기능 요구사항",
    "PER": "성능 요구사항",
    "SIR": "인터페이스 요구사항",
    "SRR": "신뢰성 요구사항",
    "SER": "보안 요구사항",
    "QUR": "품질 요구사항",
    "PSR": "프로젝트의 원활한 수행을 위한 시스템/서비스 안정화, 운영, 교육훈련, 기술지원 요구사항",
    "PMR": "프로젝트 수행을 위한 일반사항, 기술지원, 인력구성, 수행계획 등 프로젝트 관리 요구사항",
    "MPR": "운영 장비가 정상 기능과 성능을 유지하도록 하는 유지관리 수행 요구사항",
    "MHR": "과업수행 조직구성, 인력관리, 계약관리에 대한 유지관리 인력 요구사항",
    "COR": "기술, 표준, 업무, 법제도 등 제약조건 요구사항",
    "GEN": "일반 요구사항",
}
category_codes = list(
    dict.fromkeys(
        item.get("requirement_category")
        for item in requirements_for_stats
        if item.get("requirement_category")
    )
)
stat_cols = st.columns(len(category_codes) + 1)
stat_cols[0].metric("전체 요구사항", len(requirements_for_stats))
for idx, code_name in enumerate(category_codes, start=1):
    stat_cols[idx].metric(
        category_labels.get(code_name, code_name),
        sum(item.get("requirement_category") == code_name for item in requirements_for_stats),
    )

if requirements_for_stats:
    st.markdown("#### 요구사항 총괄표")
    st.table(
        [
            {
                "요구사항 분류": category_labels.get(code_name, code_name),
                "설명": category_descriptions.get(code_name, "원문 요구사항 분류"),
                "개수": sum(item.get("requirement_category") == code_name for item in requirements_for_stats),
            }
            for code_name in category_codes
        ]
        + [{"요구사항 분류": "합계", "설명": "", "개수": len(requirements_for_stats)}]
    )

with st.expander("이번 분석에 실제 반영된 지식 근거", expanded=True):
    st.caption("아래 목록은 이번 분석 버전 생성 시 RAG 검색 로그에 남은 실제 참조 청크입니다. 이 표가 비어 있으면 경험 카드가 분석에 반영됐다는 증적이 부족합니다.")
    if knowledge_evidence:
        evidence_rows = [
            {
                "순위": item.get("rank_no"),
                "유사도": round(float(item.get("similarity_score") or 0), 3),
                "출처 프로젝트": item.get("source_project_name") or "-",
                "출처 문서": item.get("source_document_name") or "-",
                "페이지": item.get("page_no") or "-",
                "청크": item.get("chunk_no") or "-",
                "반영 구간": item.get("used_in_section") or "전체 분석",
                "근거 미리보기": item.get("evidence_text") or "",
            }
            for item in knowledge_evidence
        ]
        st.dataframe(evidence_rows, use_container_width=True, hide_index=True)
    else:
        st.warning("이번 분석 버전에 저장된 지식 근거 로그가 없습니다. 최신 코드로 재분석하거나 지식화/Chroma 구성을 확인하세요.")

with st.expander("보유 경험 자산 후보", expanded=False):
    st.caption("아래 항목은 현재 프로젝트 또는 유사 프로젝트의 보유 자산입니다. 실제 반영 증적은 위의 '이번 분석에 실제 반영된 지식 근거' 표를 기준으로 판단합니다.")
    metric_cols = st.columns(5)
    metric_cols[0].metric("지식 카드", len(cards))
    metric_cols[1].metric("제안 대응", len(responses))
    metric_cols[2].metric("전략", len(strategies))
    metric_cols[3].metric("차별화", len(differentiations))
    metric_cols[4].metric("리스크", len(risks))

    if cards:
        st.markdown("#### 경험 카드")
        st.dataframe(
            [
                {
                    "사업유형": item.get("business_type"),
                    "구축환경": item.get("environment"),
                    "요구사항": len(item.get("requirements") or []),
                    "전략": len(item.get("strategies") or []),
                    "리스크": len(item.get("risks") or []),
                }
                for item in cards[:10]
            ],
            use_container_width=True,
            hide_index=True,
        )
    if strategies:
        st.markdown("#### 추천 전략 후보")
        for item in strategies[:5]:
            st.write(f"- **{item.get('pattern_name')}**: {item.get('pattern_text')}")
    if differentiations:
        st.markdown("#### 차별화 포인트 후보")
        for item in differentiations[:5]:
            st.write(f"- **{item.get('differentiation_name')}**: {item.get('differentiation_text')}")
    if risks:
        st.markdown("#### 리스크 확인 후보")
        for item in risks[:5]:
            st.write(f"- **{item.get('risk_name')}**: {item.get('risk_text')}")
    if not any([cards, responses, strategies, differentiations, risks]):
        st.info("아직 이 프로젝트에 지식화된 경험 자산이 없습니다. 지식관리에서 RFP와 제안서를 지식화하세요.")

st.caption("사업 판단 → 참여 조건 → 요구사항 → 제안 전략 → 평가 대응 → 제출 체크 → 리스크 순서로 검토하세요.")
edit_htmls: dict[str, str] = {}

for code in display_codes:
    item = results_by_code[code]
    display_html = strip_legacy_analysis_html(item["result_html"])
    section_title = RESULT_TYPE_LABELS.get(code, code)
    with st.container(border=True):
        st.markdown(f"### {section_title}")
        st.markdown(display_html, unsafe_allow_html=True)
    edit_htmls[code] = display_html

st.divider()
st.subheader("요구사항 대응 워크벤치")
st.caption("요구사항 ID, PDF 원문 근거, 제안 대응방안과 리스크를 한 항목씩 검토합니다.")

if version_id:
    try:
        workbench = api.get_rfp_workbench(int(version_id))
    except Exception as exc:
        st.info("요구사항 워크벤치 데이터가 없습니다. DB 마이그레이션 적용 후 이 RFP를 재분석하세요.")
        workbench = None

    if workbench:
        requirements = workbench.get("requirements", [])
        checklist_items = workbench.get("checklist_items", [])
        issues = workbench.get("issues", [])
        metric_columns = st.columns(3)
        metric_columns[0].metric("추출 요구사항", len(requirements))
        metric_columns[1].metric("미검토", sum(item["review_status"] == "UNREVIEWED" for item in requirements))
        metric_columns[2].metric("확인할 리스크", len(issues))

        if requirements:
            table_rows = [
                {
                    "ID": item["requirement_code"],
                    "분류": item["requirement_category"],
                    "요구사항": item["requirement_name"],
                    "원문": item.get("source_anchor") or "-",
                    "검토": item["review_status"],
                    "리스크": item["risk_level"],
                }
                for item in requirements
            ]
            st.dataframe(table_rows, use_container_width=True, hide_index=True)

            requirement_by_id = {item["rfp_requirement_id"]: item for item in requirements}
            selected_id = st.selectbox(
                "검토할 요구사항",
                list(requirement_by_id.keys()),
                format_func=lambda value: (
                    f"{requirement_by_id[value]['requirement_code']} · "
                    f"{requirement_by_id[value]['requirement_name']}"
                ),
                key=f"workbench_requirement_{version_id}",
            )
            selected_requirement = requirement_by_id[selected_id]
            st.markdown(f"**원문 위치:** {selected_requirement.get('source_anchor') or '확인 필요'}")
            st.markdown(selected_requirement["requirement_text"] or "-")
            conditions = selected_requirement.get("mandatory_conditions") or []
            if conditions:
                with st.expander("추출된 필수 조건", expanded=False):
                    for condition in conditions:
                        st.write(f"- {condition}")
            with st.expander("PDF 원문 근거", expanded=False):
                for evidence in selected_requirement.get("evidences", []):
                    st.caption(evidence.get("source_anchor") or "원문")
                    st.text(evidence["excerpt"])

            review_statuses = ["UNREVIEWED", "REVIEWING", "RESPONDED", "CONFIRMED", "EXCLUDED"]
            risk_levels = ["NONE", "LOW", "MEDIUM", "HIGH", "CRITICAL"]
            with st.form(f"requirement_assessment_{selected_id}"):
                left, right = st.columns(2)
                with left:
                    review_status = st.selectbox(
                        "검토 상태",
                        review_statuses,
                        index=review_statuses.index(selected_requirement["review_status"]),
                    )
                with right:
                    risk_level = st.selectbox(
                        "리스크 수준",
                        risk_levels,
                        index=risk_levels.index(selected_requirement["risk_level"]),
                    )
                response_strategy = st.text_area(
                    "제안 대응방안",
                    value=selected_requirement.get("response_strategy") or "",
                    placeholder="제안서의 구현방안, 제품 기능, 시연 항목을 작성하세요.",
                )
                risk_note = st.text_area("리스크·질의 사항", value=selected_requirement.get("risk_note") or "")
                review_note = st.text_area("검토 메모", value=selected_requirement.get("review_note") or "")
                if st.form_submit_button("요구사항 검토 저장", type="primary"):
                    try:
                        api.update_requirement_assessment(
                            int(selected_id),
                            {
                                "review_status": review_status,
                                "risk_level": risk_level,
                                "response_strategy": response_strategy,
                                "risk_note": risk_note,
                                "review_note": review_note,
                            },
                        )
                        st.success("요구사항 검토 내용을 저장했습니다.")
                        st.rerun()
                    except Exception as exc:
                        show_api_error(exc)
        else:
            st.info("이 버전에는 요구사항 데이터가 없습니다. DB 마이그레이션 적용 후 재분석하세요.")

        if issues:
            st.markdown("#### 자동 점검 리스크")
            st.dataframe(
                [
                    {
                        "수준": item["severity"],
                        "항목": item["title"],
                        "내용": item["description"],
                        "근거": item.get("source_anchor") or "-",
                    }
                    for item in issues
                ],
                use_container_width=True,
                hide_index=True,
            )
        if checklist_items:
            with st.expander("제출·평가·보안 체크리스트", expanded=False):
                st.dataframe(
                    [
                        {
                            "유형": item["item_type"],
                            "확인 항목": item["item_name"],
                            "원문": item.get("source_anchor") or "-",
                            "상태": item["completion_status"],
                        }
                        for item in checklist_items
                    ],
                    use_container_width=True,
                    hide_index=True,
                )

st.divider()
st.subheader("저장 및 재분석")
version_memo = st.text_input("버전 메모", value="사용자 수정")
change_reason = st.text_input("변경 사유", value="내용 보완")

if not analysis_id:
    st.warning("분석 ID를 찾을 수 없습니다. 결과를 다시 불러오세요.")
    st.stop()

c1, c2, c3 = st.columns(3)
with c1:
    if st.button("수정본 저장", type="primary", use_container_width=True):
        try:
            result = api.manual_edit(
                {
                    "analysis_id": int(analysis_id),
                    "version_memo": version_memo,
                    "change_reason": change_reason,
                    "result_htmls": edit_htmls,
                    "created_by": st.session_state.user_id,
                }
            )
            st.session_state.results_context_key = None
            st.session_state.selected_analysis_version_id = result["analysis_version_id"]
            st.session_state.analysis_results = api.get_analysis_results(result["analysis_version_id"])
            st.success(result["message"])
            st.rerun()
        except Exception as exc:
            show_api_error(exc)

with c2:
    reanalysis_reason = st.text_area(
        "재분석 의견 / 추가 프롬프트",
        key="reanalysis_reason",
        height=120,
        placeholder="예: 기존 분석 결과는 유지하되, 제안사 관점의 대응 전략과 리스크 보완 항목을 추가해줘.",
    )
    if st.button("재분석 실행", type="primary", use_container_width=True):
        try:
            req = api.create_reanalysis_request(
                {
                    "analysis_id": int(analysis_id),
                    "requested_by": st.session_state.user_id,
                    "reason": reanalysis_reason or "재분석 요청",
                }
            )
            st.session_state.selected_reanalysis_request_id = req["request_id"]
            st.session_state.reanalysis_status = {"status": req.get("status", "PENDING"), "elapsed_seconds": 0}
            st.success("재분석을 시작했습니다. 진행 상황을 조회할 수 있습니다.")
            st.rerun()
        except Exception as exc:
            show_api_error(exc)

with c3:
    request_id = st.session_state.get("selected_reanalysis_request_id")
    stored_progress = st.session_state.get("reanalysis_status")
    if request_id and (not stored_progress or stored_progress.get("status") in {"PENDING", "IN_PROGRESS"}):
        try:
            progress = api.get_reanalysis_status(int(request_id))
            st.session_state.reanalysis_status = progress
            if progress.get("status") == "COMPLETED" and progress.get("analysis_version_id"):
                version_id = progress["analysis_version_id"]
                st.session_state.results_context_key = None
                st.session_state.selected_analysis_version_id = version_id
                st.session_state.analysis_results = api.get_analysis_results(version_id)
                st.rerun()
        except Exception:
            pass
    if request_id and st.button("진행 상황 조회", use_container_width=True):
        try:
            progress = api.get_reanalysis_status(int(request_id))
            st.session_state.reanalysis_status = progress
            if progress["status"] == "COMPLETED" and progress.get("analysis_version_id"):
                st.session_state.results_context_key = None
                st.session_state.selected_analysis_version_id = progress["analysis_version_id"]
                st.session_state.analysis_results = api.get_analysis_results(progress["analysis_version_id"])
        except Exception as exc:
            show_api_error(exc)

    progress = st.session_state.get("reanalysis_status")
    if not request_id:
        st.caption("기존 분석 결과에 추가로 반영할 프롬프트를 입력한 뒤 실행하세요.")
    elif progress:
        labels = {
            "PENDING": "재분석 대기 중",
            "IN_PROGRESS": "재분석 진행 중",
            "COMPLETED": "재분석 완료",
            "FAILED": "재분석 실패",
            "CANCELLED": "재분석 중단",
        }
        message = f"{labels.get(progress['status'], progress['status'])} · 경과 {progress.get('elapsed_seconds') or 0}초"
        if progress["status"] == "COMPLETED":
            st.success(message)
        elif progress["status"] == "FAILED":
            st.error(progress.get("error_message") or message)
        else:
            st.info(message)

        if progress["status"] in {"PENDING", "IN_PROGRESS"}:
            time.sleep(3)
            st.rerun()

st.divider()
n1, n2 = st.columns(2)
n1.page_link(P.SCR005_MAIN, label="대시보드", icon=":material/dashboard:")
n2.page_link(P.SCR007_ANALYSIS_HISTORY, label="분석 이력", icon=":material/history:")
