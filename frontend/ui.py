from __future__ import annotations

import html

import streamlit as st


def apply_global_style() -> None:
    st.markdown(
        """
<style>
:root {
  --app-bg: #faf9f5;
  --surface: #faf9f5;
  --surface-soft: #f5f0e8;
  --surface-card: #efe9de;
  --surface-cream-strong: #e8e0d2;
  --surface-dark: #181715;
  --surface-dark-elevated: #252320;
  --surface-dark-soft: #1f1e1b;
  --border: #e6dfd8;
  --border-soft: #ebe6df;
  --text: #141413;
  --body: #3d3d3a;
  --body-strong: #252523;
  --muted: #6c6a64;
  --muted-soft: #8e8b82;
  --primary: #cc785c;
  --primary-dark: #a9583e;
  --primary-disabled: #e6dfd8;
  --accent: #e8a55a;
  --accent-teal: #5db8a6;
  --success: #5db872;
  --warning: #d4a017;
  --danger: #c64545;
  --on-dark: #faf9f5;
  --on-dark-soft: #a09d96;
  --shadow: 0 1px 3px rgba(20, 20, 19, 0.08);
}

.stApp {
  background: var(--app-bg);
  color: var(--text);
}

section[data-testid="stSidebar"] {
  background: var(--surface-dark);
  border-right: 1px solid var(--surface-dark-elevated);
}

section[data-testid="stSidebar"] * {
  color: var(--on-dark);
}

section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
  color: var(--on-dark-soft);
}

section[data-testid="stSidebar"] button {
  border-color: var(--surface-dark-elevated);
  background: var(--surface-dark-elevated);
  color: var(--on-dark);
}

.main .block-container {
  max-width: 1200px;
  padding-top: 1.25rem;
  padding-bottom: 5rem;
}

h1, h2, h3 {
  color: var(--text);
  letter-spacing: 0;
}

h1 {
  font-size: 2.4rem;
  line-height: 1.12;
  font-weight: 500;
  margin-bottom: 0.65rem;
}

h2 {
  font-size: 1.55rem;
  line-height: 1.25;
  font-weight: 600;
}

h3 {
  font-size: 1.12rem;
  line-height: 1.35;
  font-weight: 600;
}

p, li, label, .stMarkdown {
  color: var(--body);
}

div[data-testid="stMetric"],
div[data-testid="stForm"],
div[data-testid="stExpander"],
div[data-testid="stDataFrame"],
div[data-testid="stAlert"] {
  border-radius: 12px;
}

div[data-testid="stMetric"] {
  background: var(--surface-card);
  border: 1px solid var(--border);
  box-shadow: none;
  padding: 1.5rem;
}

div[data-testid="stMetricLabel"] {
  color: var(--muted);
  font-size: 0.86rem;
}

div[data-testid="stMetricValue"] {
  color: var(--text);
  font-weight: 700;
}

button[kind="primary"],
div.stButton > button[kind="primary"] {
  background: var(--primary);
  border: 1px solid var(--primary);
  color: white;
}

div.stButton > button {
  min-height: 2.75rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  box-shadow: none;
  color: var(--text);
  font-weight: 500;
}

div.stButton > button:hover {
  border-color: var(--primary);
  color: var(--text);
  box-shadow: var(--shadow);
}

button[kind="primary"]:hover,
div.stButton > button[kind="primary"]:hover {
  background: var(--primary-dark);
  border-color: var(--primary-dark);
  color: white;
}

button:disabled,
div.stButton > button:disabled {
  background: var(--primary-disabled) !important;
  border-color: var(--primary-disabled) !important;
  color: var(--muted) !important;
}

div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div,
textarea,
input {
  border-radius: 8px !important;
}

div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div,
textarea {
  min-height: 2.75rem;
  border-color: var(--border) !important;
  background: var(--surface) !important;
  color: var(--text) !important;
}

div[data-baseweb="input"] > div:focus-within,
div[data-baseweb="select"] > div:focus-within,
textarea:focus {
  border: 1px solid var(--primary) !important;
  box-shadow: 0 0 0 3px rgba(204, 120, 92, 0.16) !important;
}

[data-testid="stTabs"] [data-baseweb="tab-list"] {
  gap: 0.35rem;
  border-bottom: 1px solid var(--border);
}

[data-testid="stTabs"] [data-baseweb="tab"] {
  color: var(--muted);
  font-weight: 600;
  padding: 0.55rem 0.9rem;
  border-radius: 8px 8px 0 0;
}

[data-testid="stTabs"] [aria-selected="true"] {
  color: var(--text) !important;
  background: var(--surface-card);
}

[data-testid="stTabs"] [data-baseweb="tab-highlight"] {
  background-color: var(--primary);
}

.app-top-nav {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 64px;
  margin: -0.2rem 0 1.5rem;
  border-bottom: 1px solid var(--border);
}

.app-brand {
  display: inline-flex;
  align-items: center;
  gap: 0.62rem;
  color: var(--text);
  font-size: 1.2rem;
  font-weight: 700;
}

.claude-mark {
  width: 28px;
  height: 28px;
  position: relative;
  display: inline-block;
}

.claude-mark::before,
.claude-mark::after,
.claude-mark span::before,
.claude-mark span::after {
  content: "";
  position: absolute;
  left: 50%;
  top: 50%;
  width: 4px;
  height: 24px;
  border-radius: 999px;
  background: var(--text);
  transform-origin: 50% 50%;
}

.claude-mark::before { transform: translate(-50%, -50%) rotate(0deg); }
.claude-mark::after { transform: translate(-50%, -50%) rotate(45deg); }
.claude-mark span::before { transform: translate(-50%, -50%) rotate(90deg); }
.claude-mark span::after { transform: translate(-50%, -50%) rotate(135deg); }

.app-nav-links {
  display: flex;
  gap: 1.35rem;
  color: var(--text);
  font-size: 0.92rem;
  font-weight: 600;
}

.app-nav-links span:last-child {
  color: var(--primary-dark);
}

.app-hero {
  position: relative;
  overflow: hidden;
  border-radius: 16px;
  padding: 3rem;
  margin-bottom: 2rem;
  color: var(--text);
  background: var(--surface-card);
  border: 1px solid var(--border);
}

.app-hero::before {
  content: "";
  position: absolute;
  right: 2rem;
  top: 2rem;
  width: 240px;
  height: 160px;
  border-radius: 16px;
  background: var(--surface-dark);
  box-shadow: inset 0 0 0 1px var(--surface-dark-elevated);
}

.app-hero::after {
  content: "Project Knowledge → RFP Analysis";
  position: absolute;
  right: 3.2rem;
  top: 3.4rem;
  width: 185px;
  color: var(--on-dark-soft);
  font-size: 0.82rem;
  line-height: 1.5;
  padding-top: 2.1rem;
  border-top: 6px solid var(--primary);
}

.app-hero h1 {
  color: var(--text);
  margin: 0 0 0.65rem 0;
  max-width: 700px;
}

.app-hero p {
  color: var(--body);
  margin: 0;
  max-width: 660px;
  font-size: 1rem;
  line-height: 1.6;
}

.app-panel {
  background: var(--surface-card);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 1.5rem;
  box-shadow: none;
  margin: 0.85rem 0 1.15rem;
}

.app-section-label {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  color: var(--primary-dark);
  background: rgba(204, 120, 92, 0.12);
  border-radius: 999px;
  padding: 0.25rem 0.75rem;
  font-size: 0.74rem;
  font-weight: 800;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  margin-bottom: 0.45rem;
}

.app-muted {
  color: var(--muted);
  font-size: 0.92rem;
}

.app-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 1rem;
  margin: 1.35rem 0;
}

.app-card {
  background: var(--surface-card);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 1.5rem;
  box-shadow: none;
}

.app-card:nth-child(3n) {
  background: var(--surface-dark);
  border-color: var(--surface-dark);
}

.app-card strong {
  display: block;
  color: var(--text);
  margin-bottom: 0.35rem;
}

.app-card span {
  color: var(--muted);
  font-size: 0.9rem;
}

.app-card:nth-child(3n) strong {
  color: var(--on-dark);
}

.app-card:nth-child(3n) span {
  color: var(--on-dark-soft);
}

a {
  color: var(--primary-dark) !important;
}

code, pre {
  background: var(--surface-dark-soft) !important;
  color: var(--on-dark) !important;
  border-radius: 8px !important;
}

@media (max-width: 744px) {
  .main .block-container {
    padding-left: 1rem;
    padding-right: 1rem;
  }

  .app-hero {
    padding: 1.5rem;
    border-radius: 12px;
  }

  .app-hero::before,
  .app-hero::after {
    display: none;
  }

  .app-nav-links {
    display: none;
  }

  .app-grid {
    grid-template-columns: 1fr;
  }
}
</style>
        """,
        unsafe_allow_html=True,
    )


def hero(title: str, description: str) -> None:
    st.markdown(
        f"""
<div class="app-top-nav">
  <div class="app-brand"><span class="claude-mark"><span></span></span><span>Claude</span></div>
  <div class="app-nav-links"><span>Product</span><span>Solutions</span><span>Research</span><span>RFP Analysis</span></div>
</div>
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