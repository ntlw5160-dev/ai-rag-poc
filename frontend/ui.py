from __future__ import annotations

import html

import streamlit as st


def apply_global_style() -> None:
    st.markdown(
        """
<style>
:root {
  --app-bg: #f7f6f0;
  --surface: #ffffff;
  --surface-soft: #fbfaf5;
  --border: #ddd8c8;
  --text: #17211d;
  --muted: #68736d;
  --primary: #0b5d4b;
  --primary-dark: #073b32;
  --accent: #a9823b;
  --gold: #c6a15b;
  --gold-light: #e2c77d;
  --warning: #b45309;
  --danger: #dc2626;
  --shadow: 0 18px 45px rgba(7, 59, 50, 0.09);
}

.stApp {
  background:
    radial-gradient(circle at top left, rgba(198, 161, 91, 0.13), transparent 30rem),
    linear-gradient(180deg, #fbfaf5 0%, var(--app-bg) 38%, #f0eee5 100%);
  color: var(--text);
}

section[data-testid="stSidebar"] {
  background: #073b32;
  border-right: 1px solid rgba(198, 161, 91, 0.35);
}

section[data-testid="stSidebar"] * {
  color: #f5f1e6;
}

section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
  color: #d9cfb5;
}

section[data-testid="stSidebar"] button {
  border-color: rgba(198, 161, 91, 0.38);
  background: rgba(198, 161, 91, 0.12);
  color: #fffaf0;
}

.main .block-container {
  max-width: 1180px;
  padding-top: 2rem;
  padding-bottom: 4rem;
}

h1, h2, h3 {
  color: var(--text);
  letter-spacing: 0;
}

h1 {
  font-size: 2rem;
  line-height: 1.2;
  margin-bottom: 0.25rem;
}

h2 {
  font-size: 1.35rem;
}

h3 {
  font-size: 1.08rem;
}

div[data-testid="stMetric"],
div[data-testid="stForm"],
div[data-testid="stExpander"],
div[data-testid="stDataFrame"],
div[data-testid="stAlert"] {
  border-radius: 8px;
}

div[data-testid="stMetric"] {
  background: var(--surface);
  border: 1px solid var(--border);
  box-shadow: var(--shadow);
  padding: 1rem 1.05rem;
}

div[data-testid="stMetricLabel"] {
  color: var(--muted);
  font-size: 0.86rem;
}

div[data-testid="stMetricValue"] {
  color: var(--text);
  font-weight: 800;
}

button[kind="primary"],
div.stButton > button[kind="primary"] {
  background: linear-gradient(180deg, var(--primary), var(--primary-dark));
  border: 1px solid var(--primary-dark);
  color: white;
}

div.stButton > button {
  min-height: 2.55rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  box-shadow: 0 1px 2px rgba(7, 59, 50, 0.06);
}

div.stButton > button:hover {
  border-color: var(--primary);
  color: var(--primary-dark);
}

div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div,
textarea,
input {
  border-radius: 8px !important;
}

.app-hero {
  background: linear-gradient(135deg, #062f28 0%, #0b5d4b 62%, #c6a15b 100%);
  border-radius: 8px;
  padding: 1.35rem 1.5rem;
  margin-bottom: 1.25rem;
  color: white;
  box-shadow: var(--shadow);
}

.app-hero h1 {
  color: white;
  margin: 0 0 0.35rem 0;
}

.app-hero p {
  color: #f3ead5;
  margin: 0;
  max-width: 760px;
}

.app-panel {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 1rem 1.1rem;
  box-shadow: var(--shadow);
  margin: 0.75rem 0 1rem;
}

.app-section-label {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  color: var(--accent);
  font-size: 0.78rem;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  margin-bottom: 0.35rem;
}

.app-muted {
  color: var(--muted);
  font-size: 0.92rem;
}

.app-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 0.75rem;
  margin: 1rem 0;
}

.app-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 1rem;
  box-shadow: 0 8px 24px rgba(7, 59, 50, 0.07);
}

.app-card strong {
  display: block;
  color: var(--text);
  margin-bottom: 0.25rem;
}

.app-card span {
  color: var(--muted);
  font-size: 0.9rem;
}

.result-titlebar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
  background: #ffffff;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 1rem 1.1rem;
  margin: 0.75rem 0 1rem;
  box-shadow: 0 12px 28px rgba(7, 59, 50, 0.08);
}
.result-titlebar h2 {
  margin: 0.25rem 0 0;
  font-size: 1.55rem;
  color: var(--primary-dark);
}
.breadcrumb {
  color: var(--muted);
  font-size: 0.82rem;
  font-weight: 700;
}
.title-actions {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.status-pill,
.model-pill {
  display: inline-flex;
  align-items: center;
  min-height: 2rem;
  padding: 0.35rem 0.75rem;
  border-radius: 6px;
  font-size: 0.86rem;
  font-weight: 800;
}

.analysis-titlebar {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 1rem;
  padding: 0.2rem 0 1rem;
  border-bottom: 1px solid var(--border);
  margin-bottom: 1rem;
}
.analysis-titlebar h1 {
  margin: 0;
  color: var(--primary-dark);
  font-size: 2rem;
}
.analysis-titlebar p {
  margin: 0.35rem 0 0;
  color: var(--muted);
}
.analysis-statuses {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 0.45rem;
}
.analysis-status {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  min-height: 2rem;
  padding: 0.35rem 0.7rem;
  border: 1px solid #d8e2dd;
  border-radius: 999px;
  background: #fff;
  color: #345047;
  font-size: 0.78rem;
  font-weight: 800;
  white-space: nowrap;
}
.analysis-status::before {
  content: '';
  width: 0.5rem;
  height: 0.5rem;
  border-radius: 50%;
  background: #16a085;
  box-shadow: 0 0 0 3px rgba(22,160,133,.12);
}
.analysis-context-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr) minmax(0, 1.45fr);
  gap: 0.8rem;
  margin: 0.9rem 0 1rem;
}
.analysis-context-card {
  min-height: 132px;
  padding: 1rem;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: rgba(255,255,255,.96);
  box-shadow: 0 10px 28px rgba(7,59,50,.07);
}
.analysis-context-head {
  display: flex;
  align-items: center;
  gap: 0.55rem;
  margin-bottom: 0.75rem;
  color: var(--primary-dark);
  font-size: 0.94rem;
  font-weight: 900;
}
.analysis-step-number {
  display: inline-flex;
  width: 1.65rem;
  height: 1.65rem;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: #0b5d4b;
  color: white;
  font-size: 0.8rem;
}
.analysis-context-card:nth-child(2) .analysis-step-number { background: #159b9b; }
.analysis-context-card:nth-child(3) .analysis-step-number { background: #7654b5; }
.analysis-tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
}
.analysis-tag {
  display: inline-flex;
  padding: 0.34rem 0.58rem;
  border-radius: 7px;
  background: #edf7f4;
  color: #176b5a;
  font-size: 0.78rem;
  font-weight: 800;
}
.analysis-plan {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 0.38rem;
  color: #4f5e57;
  font-size: 0.8rem;
  font-weight: 800;
}
.analysis-plan span {
  padding: 0.36rem 0.52rem;
  border-radius: 7px;
  background: #f5f1fb;
  color: #65489c;
}
.analysis-plan i { color: #9aa7a1; font-style: normal; }
.analysis-preview-title {
  margin: 0 0 0.35rem;
  color: var(--primary-dark);
  font-size: 1rem;
  font-weight: 900;
}
.analysis-preview-caption {
  margin: 0 0 0.8rem;
  color: var(--muted);
  font-size: 0.8rem;
}

@media (max-width: 900px) {
  .analysis-titlebar { flex-direction: column; }
  .analysis-statuses { justify-content: flex-start; }
  .analysis-context-grid { grid-template-columns: 1fr; }
}
.status-pill {
  background: #dcfce7;
  color: #166534;
  border: 1px solid #bbf7d0;
}
.model-pill {
  background: #f8f0dd;
  color: #76591f;
  border: 1px solid #e2c77d;
}
div[data-testid="stTabs"] button {
  font-weight: 800;
}
div[data-testid="stTabs"] [aria-selected="true"] {
  color: var(--primary);
}

.quick-nav-header {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 1rem;
  margin: 0.4rem 0 0.9rem;
}
.quick-nav-header h3 {
  margin: 0;
  font-size: 1.35rem;
}
.quick-nav-header p {
  margin: 0.2rem 0 0;
  color: var(--muted);
}
.quick-nav-card {
  min-height: 142px;
  border-radius: 16px;
  border: 1px solid rgba(198, 161, 91, 0.34);
  background:
    radial-gradient(circle at top right, rgba(198, 161, 91, 0.18), transparent 10rem),
    linear-gradient(180deg, rgba(255,255,255,0.96), rgba(247,246,240,0.96));
  box-shadow: 0 18px 40px rgba(7, 59, 50, 0.1);
  padding: 1.1rem 1.15rem;
  margin-bottom: 0.65rem;
  transition: transform 140ms ease, box-shadow 140ms ease, border-color 140ms ease;
}
.quick-nav-card:hover {
  transform: translateY(-2px);
  border-color: rgba(198, 161, 91, 0.7);
  box-shadow: 0 24px 52px rgba(7, 59, 50, 0.15);
}
.quick-nav-icon {
  display: inline-flex;
  width: 2.45rem;
  height: 2.45rem;
  align-items: center;
  justify-content: center;
  border-radius: 14px;
  background: linear-gradient(135deg, #0b5d4b, #c6a15b);
  color: white;
  font-size: 1.2rem;
  box-shadow: 0 10px 22px rgba(11, 93, 75, 0.24);
}
.quick-nav-card strong {
  display: block;
  margin-top: 0.8rem;
  color: var(--primary-dark);
  font-size: 1.05rem;
}
.quick-nav-card span {
  display: block;
  margin-top: 0.35rem;
  color: var(--muted);
  font-size: 0.9rem;
  line-height: 1.45;
}
.quick-nav-action div.stButton > button {
  min-height: 3rem;
  border-radius: 14px;
  font-weight: 900;
  background: linear-gradient(180deg, #ffffff, #fbfaf5);
  border: 1px solid rgba(198, 161, 91, 0.48);
}
.quick-nav-action div.stButton > button:hover {
  background: linear-gradient(180deg, #fbf6e9, #f1e2bd);
  color: var(--primary-dark);
}
</style>
        """,
        unsafe_allow_html=True,
    )


def hero(title: str, description: str) -> None:
    st.markdown(
        f"""
<div class="app-hero">
  <h1>{html.escape(title)}</h1>
  <p>{html.escape(description)}</p>
</div>
        """,
        unsafe_allow_html=True,
    )


def panel_start(label: str | None = None, description: str | None = None) -> None:
    label_html = f'<div class="app-section-label">{html.escape(label)}</div>' if label else ""
    desc_html = f'<div class="app-muted">{html.escape(description)}</div>' if description else ""
    st.markdown(f'<div class="app-panel">{label_html}{desc_html}</div>', unsafe_allow_html=True)


def card_grid(items: list[tuple[str, str]]) -> None:
    cards = "\n".join(
        f'<div class="app-card"><strong>{html.escape(title)}</strong><span>{html.escape(body)}</span></div>'
        for title, body in items
    )
    st.markdown(f'<div class="app-grid">{cards}</div>', unsafe_allow_html=True)
