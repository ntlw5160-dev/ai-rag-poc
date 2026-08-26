import base64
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
        "selected_procurement_analysis_run_id": None,
        "procurement_analysis_elapsed_seconds": None,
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
    """Use Streamlit's native date picker UI with a Korean-friendly date format.

    Streamlit does not expose a public locale option for the popup calendar
    labels, so this keeps the original compact date-input UI instead of drawing
    a separate always-open calendar.
    """
    picked = st.date_input(label, value=value, format="YYYY/MM/DD", key=key)
    if isinstance(picked, date):
        return picked
    return value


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
