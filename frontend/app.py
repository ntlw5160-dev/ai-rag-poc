import streamlit as st

from utils import clear_user_session, init_session, is_logged_in

st.set_page_config(page_title="RFP Analysis PoC", page_icon="📄", layout="wide")
init_session()

st.title("AI 기반 RFP 분석 시스템 PoC")
st.caption("화면정의서 v0.1 기준 (SCR-001 ~ SCR-013)")

if is_logged_in():
    st.success(f"{st.session_state.name} ({st.session_state.username}) · {st.session_state.role}")
    if st.button("로그아웃"):
        clear_user_session()
        st.rerun()
else:
    st.info("좌측 메뉴 **SCR-001 로그인** 또는 **SCR-002 사용자 등록**부터 시작하세요.")

st.markdown(
    """
| 화면ID | 화면명 | 주요 API (API 정의서) |
|--------|--------|----------------------|
| SCR-001 | 로그인 | POST /auth/login |
| SCR-002 | 사용자 등록 | POST /users/register |
| SCR-003 | 아이디/비밀번호 찾기 | (관리자 문의 안내) |
| SCR-004 | 사용자 정보 수정 | GET/PATCH /users/{user_id} |
| SCR-005 | 메인 | POST /documents/upload, /analyses/run |
| SCR-006 | 분석결과 | GET /analysis-results, POST manual-edit, /reanalysis-requests |
| SCR-007 | 분석결과 조회 | GET /analysis-versions |
| SCR-008 | 관리자 | (집계: /users, /knowledge/jobs, /analyses) |
| SCR-009 | 사용자 관리 | GET/PATCH /users |
| SCR-010 | 사용자 정보 수정(관리자) | GET/PATCH /users/{user_id} |
| SCR-011 | 지식관리 | POST /documents/upload, /knowledge/build |
| SCR-012 | 지식화 상세 | GET /knowledge/jobs/{id}/chunks |
| SCR-013 | 시스템 관리 | GET/PATCH /prompts |
"""
)
