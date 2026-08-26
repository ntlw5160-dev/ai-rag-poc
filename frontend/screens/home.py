import site_setup  # noqa: F401

import streamlit as st

from navigation import P
from ui import card_grid, hero
from utils import init_session, is_logged_in

init_session()

hero(
    "AI 기반 제안·공공조달 분석 시스템",
    "RFP 분석과 공공조달 관계분석을 하나의 화면에서 사용하는 통합 PoC입니다.",
)

card_grid(
    [
        ("RFP 분석", "RFP와 참고문서를 프로젝트 단위로 등록하고 분석 결과와 버전을 관리합니다."),
        ("공공조달 관계분석", "자유 질문으로 기관·업체·사업 관계와 경쟁구도를 분석합니다."),
        ("나라장터 조회", "입찰공고와 입찰결과를 검색하고 상세 데이터를 확인합니다."),
        ("통합 결과 관리", "분석 근거, 관계 그래프, 순위, 이력과 보고서를 한 화면에서 확인합니다."),
    ]
)

if is_logged_in():
    st.success(f"{st.session_state.name}님, 로그인되어 있습니다. 왼쪽 메뉴에서 분석 업무를 선택하세요.")
    c1, c2 = st.columns(2)
    with c1:
        st.page_link(P.SCR005_MAIN, label="RFP 분석 열기", icon=":material/description:")
    with c2:
        st.page_link(P.SCR018_PROCUREMENT_ANALYSIS, label="공공조달 관계분석 열기", icon=":material/hub:")
else:
    st.info("시작하려면 로그인하거나 사용자 등록을 진행하세요.")
    c1, c2 = st.columns(2)
    with c1:
        st.page_link(P.SCR001_LOGIN, label="로그인", icon=":material/login:")
    with c2:
        st.page_link(P.SCR002_REGISTER, label="사용자 등록", icon=":material/person_add:")

st.divider()
st.subheader("시스템 구성")
st.dataframe(
    [
        {"노트북": "Notebook 1", "IP": "10.11.11.11", "역할": "개발/통제 PC, Cursor, GitHub 관리"},
        {"노트북": "Notebook 2", "IP": "10.11.11.12", "역할": "FastAPI, Ollama qwen3:8b, PDF/RAG 분석"},
        {"노트북": "Notebook 3", "IP": "10.11.11.13", "역할": "Streamlit, PostgreSQL, 파일 저장, 결과 조회"},
    ],
    use_container_width=True,
    hide_index=True,
)
