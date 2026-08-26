import site_setup  # noqa: F401

import streamlit as st

from api_client import api
from ui import hero
from utils import init_session, require_admin, show_api_error

init_session()
require_admin()

hero("공공조달 분석 모니터링", "수집 작업, Neo4j, GDS와 Vector Index 상태를 확인합니다.")

if st.button("상태 새로고침", type="primary"):
    st.rerun()

try:
    data = api.get_procurement_admin_status()
except Exception as exc:
    show_api_error(exc)
    st.stop()

postgres = data.get("postgresql") or {}
neo4j = data.get("neo4j") or {}
chroma = data.get("chroma") or {}
reranker = data.get("reranker") or {}
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("PostgreSQL", postgres.get("status", "unknown"))
c2.metric("Neo4j", neo4j.get("status", "unknown"))
c3.metric("GDS", neo4j.get("gds_status", "unknown"))
c4.metric("Chroma", chroma.get("status", "unknown"))
c5.metric("Reranker", reranker.get("status", "unknown"))

for title, key in [("나라장터 원본 수집", "collection"), ("상세정보 보강", "enrichment")]:
    st.markdown(f"### {title}")
    section = data.get(key) or {}
    statuses = section.get("statuses") or {}
    if statuses:
        st.dataframe(
            [{"상태": name, "작업 수": value.get("jobs", 0), "수집 건수": value.get("items", 0)} for name, value in statuses.items()],
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("조회할 작업 상태가 없습니다.")

st.markdown("### Neo4j 데이터")
counts = neo4j.get("counts") or {}
if counts:
    columns = st.columns(6)
    columns[0].metric("노드", counts.get("nodes", 0))
    columns[1].metric("관계", counts.get("relationships", 0))
    columns[2].metric("입찰공고", counts.get("bid_notices", 0))
    columns[3].metric("임베딩 완료", counts.get("embedded", 0))
    columns[4].metric("IT 공고", counts.get("it_bid_notices", 0))
    columns[5].metric("IT 세부분야", counts.get("it_domains", 0))
if neo4j.get("error"):
    st.error(neo4j["error"])

st.markdown("### Vector·Fulltext Index")
indexes = neo4j.get("indexes") or []
if indexes:
    st.dataframe(indexes, use_container_width=True, hide_index=True)
else:
    st.warning("조회된 Vector/Fulltext Index가 없습니다.")

st.markdown("### AI 모델")
st.json({**(data.get("models") or {}), "reranker_service": reranker})
