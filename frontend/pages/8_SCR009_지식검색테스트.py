import streamlit as st

from api_client import api
from utils import init_session, require_login, show_api_error

st.set_page_config(page_title="SCR-009 지식 검색 테스트", layout="wide")
init_session()
require_login()

st.title("SCR-009 지식 검색 테스트")
st.caption("API-KNW-004 POST /knowledge/search-test")

query = st.text_input("query_text", value="요구사항")
document_id = st.number_input("filters.document_id (선택)", min_value=0, step=1, value=0)

if st.button("검색 테스트", type="primary"):
    filters = {}
    if document_id:
        filters["document_id"] = int(document_id)
    try:
        hits = api.search_knowledge_test(query, filters)
        if hits:
            st.dataframe(hits, use_container_width=True)
        else:
            st.info("검색 결과가 없습니다.")
    except Exception as exc:
        show_api_error(exc)
