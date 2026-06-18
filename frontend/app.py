import streamlit as st

from utils import clear_user_session, init_session, is_logged_in

st.set_page_config(page_title="RFP Analysis PoC", page_icon="📄", layout="wide")
init_session()

st.title("AI 기반 RFP 분석 시스템 PoC")
st.caption("API 정의서 기준 화면 매핑 (SCR-001 ~ SCR-015)")

if is_logged_in():
    st.success(f"로그인: {st.session_state.username} ({st.session_state.role})")
    if st.button("로그아웃"):
        clear_user_session()
        st.rerun()
else:
    st.info("좌측 메뉴에서 SCR-001 로그인 또는 SCR-002 사용자 등록을 진행하세요.")

st.markdown(
    """
### 화면 안내 (API 정의서 기준)
| 화면ID | 메뉴 | 설명 |
|--------|------|------|
| SCR-001 | 로그인 | POST /auth/login |
| SCR-002 | 사용자 등록 | POST /users/register |
| SCR-004 | 사용자 관리 | GET/PATCH /users |
| SCR-005 | 사업 관리 | /projects |
| SCR-006 | 문서 등록 | POST /documents/upload |
| SCR-007 | 문서 목록/상세 | GET/DELETE /documents |
| SCR-008 | 참고지식 관리 | /knowledge/* |
| SCR-009 | 지식 검색 테스트 | POST /knowledge/search-test |
| SCR-010 | RFP 분석 실행 | POST /analyses/run |
| SCR-011 | 분석 진행 상태 | GET/POST /analyses/{id}/* |
| SCR-012 | 분석 결과 조회 | GET /analysis-results |
| SCR-013 | 분석 결과 수정 | POST /analysis-results/manual-edit |
| SCR-014 | 재분석 요청 | /reanalysis-requests |
| SCR-015 | 분석 버전 이력 | /analysis-versions |
"""
)
