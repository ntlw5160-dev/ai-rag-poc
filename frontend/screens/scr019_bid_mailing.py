import site_setup  # noqa: F401

import streamlit as st
from streamlit.components.v1 import iframe

from utils import init_session, require_login

MAILING_URL = "https://bid-info.bid-info.workers.dev/"

init_session()
require_login()

st.link_button(
    "새 창에서 열기",
    MAILING_URL,
    icon=":material/open_in_new:",
    help="삽입된 페이지가 표시되지 않을 때 새 창에서 엽니다.",
)
iframe(MAILING_URL, height=900, scrolling=True)
