import site_setup  # noqa: F401

import streamlit as st
from streamlit.components.v1 import html

from utils import init_session, require_login

MAILING_URL = "https://bid-info.bid-info.workers.dev/"

init_session()
require_login()

st.markdown(
    """
    <style>
    [data-testid="stMainBlockContainer"] {
      padding-top: 1rem;
      padding-bottom: 0;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.link_button(
    "새 창에서 열기",
    MAILING_URL,
    icon=":material/open_in_new:",
    help="삽입된 페이지가 표시되지 않을 때 새 창에서 엽니다.",
)

# 외부 페이지가 자체적으로 세로 스크롤바를 만들기 때문에 iframe을
# 컨테이너보다 조금 넓게 렌더링하고 오른쪽 스크롤 영역만 잘라낸다.
html(
    f"""
    <style>
      html, body {{ margin: 0; overflow: hidden; }}
      .mailing-frame {{
        width: 100%;
        height: 900px;
        overflow: hidden;
      }}
      .mailing-frame iframe {{
        width: calc(100% + 20px);
        height: 900px;
        border: 0;
        display: block;
      }}
    </style>
    <div class="mailing-frame">
      <iframe src="{MAILING_URL}" title="입찰공고 메일링" scrolling="yes"></iframe>
    </div>
    """,
    height=900,
    scrolling=False,
)
