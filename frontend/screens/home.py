import site_setup  # noqa: F401

import streamlit as st

from navigation import P
from ui import card_grid, hero
from utils import init_session, is_logged_in

init_session()

hero(
    "RFP 분석 시스템",
    "RFP PDF를 업로드하고 qwen3 기반 분석 결과를 버전별로 관리하는 PoC입니다.",
)

card_grid(
    [
        ("문서 업로드", "노트북 3 화면 서버에서 RFP 및 참고문서를 프로젝트 단위로 등록합니다."),
        ("qwen3 분석", "노트북 2 FastAPI가 Ollama qwen3:8b를 호출해 항목별 분석을 수행합니다."),
        ("결과 관리", "분석 결과를 HTML로 확인하고 수정/재분석 이력을 버전으로 저장합니다."),
        ("3대 노트북 구성", "노트북 1 개발, 노트북 2 AI/RAG API, 노트북 3 DB/화면 서버로 분리합니다."),
    ]
)

if is_logged_in():
    st.success(f"{st.session_state.name}님, 로그인되어 있습니다. 왼쪽 메뉴에서 대시보드로 이동하세요.")
    st.page_link(P.SCR005_MAIN, label="대시보드 열기", icon=":material/dashboard:")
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
