from __future__ import annotations

import html

import streamlit as st


def apply_global_style() -> None:
    """Apply the BMW M-inspired visual system without overriding Korean fonts."""
    st.markdown(
        """
<style>
:root {
  --canvas: #000000;
  --surface-soft: #0d0d0d;
  --surface-card: #1a1a1a;
  --surface-elevated: #262626;
  --carbon-gray: #2b2b2b;
  --ink: #ffffff;
  --body: #bbbbbb;
  --body-strong: #e6e6e6;
  --muted: #7e7e7e;
  --hairline: #3c3c3c;
  --hairline-strong: #262626;
  --m-blue-light: #0066b1;
  --m-blue-dark: #1c69d4;
  --m-red: #e22718;
  --success: #0fa336;
  --warning: #f4b400;
  --danger: #e22718;
}

.stApp,
[data-testid="stAppViewContainer"],
[data-testid="stHeader"] {
  background: var(--canvas);
  color: var(--ink);
}

.main .block-container {
  max-width: 1440px;
  padding-top: 40px;
  padding-bottom: 96px;
}

/* Font family intentionally remains untouched for Korean rendering. */
h1, h2, h3, h4, h5, h6,
p, label, span, div,
[data-testid="stMarkdownContainer"],
[data-testid="stCaptionContainer"] {
  color: inherit;
}

h1, h2, h3 {
  color: var(--ink) !important;
  letter-spacing: 0 !important;
}

h1 { font-size: 2.25rem; line-height: 1.12; }
h2 { font-size: 1.45rem; line-height: 1.2; margin-top: 2rem; }
h3 { font-size: 1.12rem; line-height: 1.3; }
p, [data-testid="stCaptionContainer"] { color: var(--body) !important; }

section[data-testid="stSidebar"] {
  background: var(--canvas);
  border-right: 1px solid var(--hairline);
}

section[data-testid="stSidebar"] * { color: var(--body-strong); }
section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] { color: var(--muted) !important; }
section[data-testid="stSidebar"] button {
  background: transparent;
  border: 1px solid var(--hairline);
  border-radius: 0;
  color: var(--ink);
  box-shadow: none;
}

/* M tricolor is a signature divider, not a call-to-action fill. */
.app-m-stripe {
  display: flex;
  width: 120px;
  height: 4px;
  margin: 0 0 24px;
}
.app-m-stripe span { flex: 1; }
.app-m-stripe span:nth-child(1) { background: var(--m-blue-light); }
.app-m-stripe span:nth-child(2) { background: var(--m-blue-dark); }
.app-m-stripe span:nth-child(3) { background: var(--m-red); }

.app-hero {
  position: relative;
  background: var(--canvas);
  border-top: 1px solid var(--hairline);
  border-bottom: 1px solid var(--hairline);
  border-radius: 0;
  padding: 64px;
  margin: 0 0 40px;
  box-shadow: none;
}
.app-hero h1 {
  color: var(--ink) !important;
  margin: 0 0 12px;
}
.app-hero p {
  color: var(--body-strong) !important;
  margin: 0;
  max-width: 780px;
}

hr, [data-testid="stDivider"] {
  border-color: var(--hairline) !important;
}

/* Flat, engineered controls. */
div.stButton > button,
button[kind="secondary"],
button[kind="primary"] {
  min-height: 48px;
  border-radius: 0 !important;
  border: 1px solid var(--hairline) !important;
  background: transparent !important;
  color: var(--ink) !important;
  box-shadow: none !important;
}

div.stButton > button[kind="primary"],
button[kind="primary"] {
  border-color: var(--ink) !important;
}

div.stButton > button:hover,
div.stButton > button[kind="primary"]:hover {
  background: var(--ink) !important;
  border-color: var(--ink) !important;
  color: var(--canvas) !important;
}

div.stButton > button:focus-visible {
  outline: 2px solid var(--m-blue-dark) !important;
  outline-offset: 2px;
}

[data-baseweb="input"] > div,
[data-baseweb="select"] > div,
div[data-baseweb="base-input"],
textarea,
input {
  border-radius: 0 !important;
  background: var(--surface-card) !important;
  color: var(--ink) !important;
  border-color: var(--hairline) !important;
}
[data-baseweb="select"] span,
[data-baseweb="input"] input,
textarea,
input { color: var(--ink) !important; }
[data-baseweb="select"] > div:focus-within,
[data-baseweb="input"] > div:focus-within {
  border-color: var(--ink) !important;
  box-shadow: none !important;
}

[data-baseweb="popover"],
[data-baseweb="menu"] { background: var(--surface-card) !important; }
[role="option"] { color: var(--ink) !important; }
[role="option"]:hover { background: var(--surface-elevated) !important; }

/* Data and operational surfaces use hairlines rather than shadows. */
div[data-testid="stMetric"],
div[data-testid="stForm"],
div[data-testid="stExpander"],
div[data-testid="stDataFrame"],
div[data-testid="stAlert"] {
  border-radius: 0 !important;
  box-shadow: none !important;
}

div[data-testid="stMetric"] {
  background: var(--surface-card);
  border: 1px solid var(--hairline);
  padding: 24px;
}
div[data-testid="stMetricLabel"] { color: var(--body) !important; }
div[data-testid="stMetricValue"] { color: var(--ink) !important; }

div[data-testid="stExpander"] {
  background: var(--surface-soft);
  border: 1px solid var(--hairline);
}
div[data-testid="stExpander"] summary { color: var(--ink) !important; }

div[data-testid="stDataFrame"] {
  border: 1px solid var(--hairline);
  background: var(--surface-soft);
}
[data-testid="stDataFrame"] [role="columnheader"] {
  background: var(--surface-elevated) !important;
  color: var(--ink) !important;
}

[data-testid="stTabs"] [data-baseweb="tab-list"] {
  gap: 24px;
  border-bottom: 1px solid var(--hairline);
}
[data-testid="stTabs"] button[role="tab"] {
  background: transparent !important;
  border-radius: 0 !important;
  color: var(--body) !important;
  padding: 12px 0 !important;
}
[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
  color: var(--ink) !important;
  border-bottom: 2px solid var(--ink) !important;
}

[data-testid="stAlert"] {
  border: 1px solid var(--hairline) !important;
  background: var(--surface-card) !important;
  color: var(--body-strong) !important;
}

.app-panel,
.app-card {
  background: var(--surface-card);
  border: 1px solid var(--hairline);
  border-radius: 0;
  box-shadow: none;
}
.app-panel {
  padding: 24px;
  margin: 24px 0 40px;
}
.app-section-label {
  color: var(--body-strong);
  font-size: 0.82rem;
  font-weight: 700;
  letter-spacing: 0;
  margin-bottom: 8px;
}
.app-muted { color: var(--muted); }
.app-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 24px;
  margin: 40px 0;
}
.app-card { padding: 24px; }
.app-card strong { display: block; color: var(--ink); margin-bottom: 8px; }
.app-card span { color: var(--body); }

@media (max-width: 1024px) {
  .main .block-container { padding-left: 24px; padding-right: 24px; }
  .app-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 767px) {
  .main .block-container { padding: 24px 16px 64px; }
  .app-hero { padding: 40px 24px; margin-bottom: 24px; }
  .app-grid { grid-template-columns: 1fr; gap: 16px; margin: 24px 0; }
  h1 { font-size: 1.8rem; }
  h2 { font-size: 1.3rem; }
}
</style>
        """,
        unsafe_allow_html=True,
    )


def hero(title: str, description: str) -> None:
    st.markdown(
        f"""
<div class="app-hero">
  <div class="app-m-stripe"><span></span><span></span><span></span></div>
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