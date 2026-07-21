import base64
import calendar
from datetime import date
import json
import re

import streamlit as st
from streamlit.components.v1 import html

from api_client import APIError, api

AUTH_QUERY_PARAM = "auth_token"
AUTH_STORAGE_KEY = "rfp_analysis_auth_token"


def _query_param_value(key: str) -> str | None:
    try:
        value = st.query_params.get(key)
    except Exception:
        return None
    if isinstance(value, list):
        return value[0] if value else None
    return value


def _decode_token_payload(token: str) -> dict:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload.encode("utf-8")).decode("utf-8"))


def _restore_user_session_from_query_params() -> None:
    if st.session_state.get("access_token"):
        return
    token = _query_param_value(AUTH_QUERY_PARAM)
    if not token:
        return

    try:
        payload = _decode_token_payload(token)
        st.session_state.access_token = token
        st.session_state.user_id = int(payload["sub"])
        st.session_state.username = payload.get("username")
        st.session_state.role = payload.get("role")
        profile = api.get_user(st.session_state.user_id)
        st.session_state.name = profile.get("name")
        st.session_state.email = profile.get("email")
        st.session_state.phone = profile.get("phone")
        st.session_state.status = profile.get("status")
    except Exception:
        clear_user_session()


def sync_persistent_login_token() -> None:
    """Persist/restore login token across browser refreshes.

    Streamlit session_state is lost on a hard refresh.  We keep the JWT in the
    browser's localStorage and, when a fresh session starts, redirect once with
    the token as a query parameter so Python can restore the server-side state.
    """
    token = st.session_state.get("access_token")
    storage_key = json.dumps(AUTH_STORAGE_KEY)
    query_key = json.dumps(AUTH_QUERY_PARAM)
    if token:
        try:
            if _query_param_value(AUTH_QUERY_PARAM) != token:
                st.query_params[AUTH_QUERY_PARAM] = token
        except Exception:
            pass
        html(
            f"""
            <script>
            try {{
              window.parent.localStorage.setItem({storage_key}, {json.dumps(token)});
            }} catch (e) {{}}
            </script>
            """,
            height=0,
        )
        return

    if _query_param_value(AUTH_QUERY_PARAM):
        return

    html(
        f"""
        <script>
        try {{
          const token = window.parent.localStorage.getItem({storage_key});
          if (token) {{
            const url = new URL(window.parent.location.href);
            if (!url.searchParams.get({query_key})) {{
              url.searchParams.set({query_key}, token);
              window.parent.location.replace(url.toString());
            }}
          }}
        }} catch (e) {{}}
        </script>
        """,
        height=0,
    )


def clear_persistent_login_token() -> None:
    storage_key = json.dumps(AUTH_STORAGE_KEY)
    query_key = json.dumps(AUTH_QUERY_PARAM)
    html(
        f"""
        <script>
        try {{
          window.parent.localStorage.removeItem({storage_key});
          const url = new URL(window.parent.location.href);
          url.searchParams.delete({query_key});
          window.parent.location.replace(url.toString());
        }} catch (e) {{}}
        </script>
        """,
        height=0,
    )


def init_session():
    defaults = {
        "access_token": None,
        "user_id": None,
        "username": None,
        "name": None,
        "email": None,
        "phone": None,
        "role": None,
        "status": None,
        "selected_project_id": None,
        "selected_document_id": None,
        "selected_analysis_id": None,
        "selected_analysis_version_id": None,
        "selected_version_no": None,
        "results_context_key": None,
        "selected_knowledge_job_id": None,
        "selected_reanalysis_request_id": None,
        "analysis_results": None,
        "analysis_auto_open_pending": False,
        "dashboard_notice": None,
        "bid_search_status": None,
        "bid_result_search_status": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value
    _restore_user_session_from_query_params()
    sync_persistent_login_token()


def is_logged_in() -> bool:
    return bool(st.session_state.get("access_token"))


def require_login():
    init_session()
    if not is_logged_in():
        st.warning("로그인이 필요합니다. **SCR-001 로그인** 페이지로 이동하세요.")
        st.stop()


def require_admin():
    require_login()
    if st.session_state.get("role") != "ADMIN":
        st.error("관리자 권한이 필요합니다.")
        st.stop()


def set_user_session(data: dict):
    st.session_state.access_token = data["access_token"]
    st.session_state.user_id = data["user_id"]
    st.session_state.username = data["username"]
    st.session_state.name = data.get("name")
    st.session_state.email = data.get("email")
    st.session_state.phone = data.get("phone")
    st.session_state.role = data["role"]
    st.session_state.status = data.get("status")
    try:
        st.query_params[AUTH_QUERY_PARAM] = data["access_token"]
    except Exception:
        pass


def clear_user_session():
    for key in ["access_token", "user_id", "username", "name", "email", "phone", "role", "status"]:
        st.session_state[key] = None
    try:
        if AUTH_QUERY_PARAM in st.query_params:
            del st.query_params[AUTH_QUERY_PARAM]
    except Exception:
        pass


def show_api_error(exc: Exception):
    if isinstance(exc, APIError):
        st.error(exc.args[0])
    else:
        st.error(str(exc))


def korean_date_picker(label: str, value: date, key: str) -> date:
    """Month/year selectors plus a clickable Korean calendar grid."""
    value_key = f"{key}_value"
    month_key = f"{key}_visible_month"
    if value_key not in st.session_state:
        st.session_state[value_key] = value
    if month_key not in st.session_state:
        st.session_state[month_key] = date(value.year, value.month, 1)

    selected: date = st.session_state[value_key]
    visible_month: date = st.session_state[month_key]
    today = date.today()
    years = list(range(today.year - 10, today.year + 6))
    if visible_month.year not in years:
        years.append(visible_month.year)
        years.sort()

    st.caption(label)
    nav_left, month_col, year_col, nav_right = st.columns([0.35, 1, 1, 0.35])
    if nav_left.button("\u25c0", key=f"{key}_prev_month", use_container_width=True):
        prev_month = visible_month.month - 1
        prev_year = visible_month.year
        if prev_month == 0:
            prev_year -= 1
            prev_month = 12
        st.session_state[month_key] = date(prev_year, prev_month, 1)
        st.rerun()

    picked_month = month_col.selectbox(
        "\uc6d4",
        list(range(1, 13)),
        index=visible_month.month - 1,
        format_func=lambda month: f"{month}\uc6d4",
        key=f"{key}_month",
        label_visibility="collapsed",
    )

    picked_year = year_col.selectbox(
        "\ub144\ub3c4",
        years,
        index=years.index(visible_month.year),
        format_func=lambda year: f"{year}",
        key=f"{key}_year",
        label_visibility="collapsed",
    )

    if nav_right.button("\u25b6", key=f"{key}_next_month", use_container_width=True):
        next_month = visible_month.month + 1
        next_year = visible_month.year
        if next_month == 13:
            next_year += 1
            next_month = 1
        st.session_state[month_key] = date(next_year, next_month, 1)
        st.rerun()

    new_visible_month = date(picked_year, picked_month, 1)
    if new_visible_month != visible_month:
        st.session_state[month_key] = new_visible_month
        visible_month = new_visible_month

    for column, weekday in zip(st.columns(7), ["\uc77c", "\uc6d4", "\ud654", "\uc218", "\ubaa9", "\uae08", "\ud1a0"]):
        column.markdown(
            f"<div style='text-align:center;font-weight:700;color:#334155;font-size:0.86rem'>{weekday}</div>",
            unsafe_allow_html=True,
        )

    for week in calendar.Calendar(firstweekday=6).monthdatescalendar(visible_month.year, visible_month.month):
        day_cols = st.columns(7)
        for column, day in zip(day_cols, week):
            if day.month != visible_month.month:
                column.markdown("&nbsp;", unsafe_allow_html=True)
                continue
            is_selected = day == selected
            label_text = f"\u25cf {day.day}" if is_selected else str(day.day)
            if column.button(label_text, key=f"{key}_{day.isoformat()}", use_container_width=True):
                st.session_state[value_key] = day
                st.session_state[month_key] = date(day.year, day.month, 1)
                st.rerun()

    return st.session_state[value_key]


def strip_legacy_analysis_html(result_html: str) -> str:
    """Remove stored wrapper chrome from result HTML before page-level rendering."""
    cleaned = re.sub(r"<p>\s*<strong>분석 모델:</strong>.*?</p>", "", result_html, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"<header>\s*<h2>.*?</h2>\s*</header>", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    return cleaned


def strip_legacy_analysis_html(result_html: str) -> str:
    """Remove stored wrapper chrome from result HTML before page-level rendering."""
    cleaned = re.sub(r"<p>\s*<strong>.*?</strong>.*?</p>", "", result_html or "", flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"<header>\s*<h2>.*?</h2>\s*</header>", "", cleaned, flags=re.DOTALL | re.IGNORECASE)
    body_match = re.search(
        r"<div\s+class=[\"']analysis-body[\"']\s*>(?P<body>.*?)</div>\s*</section>\s*$",
        cleaned,
        flags=re.DOTALL | re.IGNORECASE,
    )
    if body_match:
        cleaned = body_match.group("body")
    cleaned = re.sub(r"^\s*<section\s+class=[\"']analysis-result[\"']\s*>\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*</section>\s*$", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip()


def document_display_name(doc: dict) -> str:
    return doc.get("original_file_name") or doc.get("title") or f"document_{doc.get('document_id')}"


def build_document_options(docs: list[dict]) -> list[tuple[str, int]]:
    """Return (label, document_id) pairs. Duplicate filenames get document_id suffix."""
    names = [document_display_name(doc) for doc in docs]
    duplicate_names = {name for name in names if names.count(name) > 1}
    options: list[tuple[str, int]] = []
    for doc in docs:
        name = document_display_name(doc)
        label = f"{name} (#{doc['document_id']})" if name in duplicate_names else name
        options.append((label, doc["document_id"]))
    return options


def load_projects() -> list[dict]:
    projects = api.list_projects()
    st.session_state.projects = projects
    return projects


def load_rfp_documents(project_id: int | None) -> list[dict]:
    if not project_id:
        return []
    return api.list_documents(project_id=project_id, document_type_code="RFP")


def resolve_latest_analysis(document_id: int) -> tuple[int, int, int] | None:
    """Return (analysis_id, analysis_version_id, version_no) for the latest completed analysis."""
    analyses = api.list_analyses(document_id=document_id)
    completed = [a for a in analyses if a.get("status") == "COMPLETED"]
    if not completed:
        return None
    latest = completed[0]
    versions = api.list_analysis_versions(latest["analysis_id"])
    if not versions:
        return None
    latest_version = max(versions, key=lambda v: v.get("version_no", 0))
    return latest["analysis_id"], latest_version["analysis_version_id"], latest_version.get("version_no", 1)


def sync_analysis_results(project_id: int, document_id: int) -> bool:
    """Load analysis results for the selected project/document. Returns True if results loaded."""
    context_key = f"{project_id}:{document_id}"
    if st.session_state.get("results_context_key") == context_key and st.session_state.get("analysis_results"):
        return True

    resolved = resolve_latest_analysis(document_id)
    st.session_state.results_context_key = context_key
    if not resolved:
        st.session_state.selected_analysis_id = None
        st.session_state.selected_analysis_version_id = None
        st.session_state.selected_version_no = None
        st.session_state.analysis_results = None
        return False

    analysis_id, version_id, version_no = resolved
    st.session_state.selected_analysis_id = analysis_id
    st.session_state.selected_analysis_version_id = version_id
    st.session_state.selected_version_no = version_no
    st.session_state.analysis_results = api.get_analysis_results(version_id)
    return True


def load_dashboard_summary() -> dict:
    docs = api.list_documents()
    analyses = api.list_analyses()
    ref_docs = [d for d in docs if d.get("document_type_code") in ("PROPOSAL", "COMPANY")]
    rfp_docs = [d for d in docs if d.get("document_type_code") == "RFP"]
    completed = [a for a in analyses if a.get("status") == "COMPLETED"]
    pending = [a for a in analyses if a.get("status") in ("PENDING", "IN_PROGRESS")]
    return {
        "rfp_count": len(rfp_docs),
        "ref_count": len(ref_docs),
        "completed_count": len(completed),
        "pending_count": len(pending),
    }
