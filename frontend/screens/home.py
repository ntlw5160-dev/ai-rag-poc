import site_setup  # noqa: F401

import streamlit as st

from utils import init_session, is_logged_in

init_session()

st.title("AI 기반 RFP 분석 시스템 PoC")
st.caption("화면정의서 v0.1 · 메뉴는 한글, 소스 경로는 screens/ 영문 폴더")

if is_logged_in():
    st.success(f"로그인: {st.session_state.name} ({st.session_state.role})")
else:
    st.info("좌측 **SCR-001 로그인** 또는 **SCR-002 사용자 등록**부터 시작하세요.")

st.markdown(
    """
| 화면ID | 화면명 | API |
|--------|--------|-----|
| SCR-001 | 로그인 | POST /auth/login |
| SCR-002 | 사용자 등록 | POST /users/register |
| SCR-003 | 아이디/비밀번호 찾기 | (관리자 문의) |
| SCR-004 | 사용자 정보 수정 | GET/PATCH /users/{user_id} |
| SCR-005 | 메인 | POST /documents/upload, /analyses/run |
| SCR-006 | 분석결과 | GET /analysis-results, manual-edit, reanalysis |
| SCR-007 | 분석결과 조회 | GET /analysis-versions |
| SCR-008 | 관리자 | 집계 API |
| SCR-009 | 사용자 관리 | GET/PATCH /users |
| SCR-010 | 사용자 수정(관리자) | GET/PATCH /users/{user_id} |
| SCR-011 | 지식관리 | /knowledge/build |
| SCR-012 | 지식화 상세 | GET /knowledge/jobs/{id}/chunks |
| SCR-013 | 시스템 관리 | GET/PATCH /prompts |
"""
)
