from __future__ import annotations

import html

import streamlit as st


def apply_global_style() -> None:
    st.markdown(
        """
<style>
:root {
  --app-bg: #ffffff;
  --surface: #ffffff;
  --surface-soft: #f7f7f7;
  --border: #dddddd;
  --text: #222222;
  --muted: #6a6a6a;
  --primary: #ff385c;
  --primary-dark: #e00b41;
  --accent: #92174d;
  --warning: #8a5a00;
  --danger: #c13515;
  --shadow: 0 0 0 1px rgba(0, 0, 0, 0.02), 0 2px 6px rgba(0, 0, 0, 0.04), 0 4px 8px rgba(0, 0, 0, 0.10);
}

.stApp {
  background: var(--app-bg);
  color: var(--text);
}

section[data-testid="stSidebar"] {
  background: #ffffff;
  border-right: 1px solid var(--border);
}

section[data-testid="stSidebar"] * {
  color: var(--text);
}

section[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
  color: var(--muted);
}

section[data-testid="stSidebar"] button {
  border-color: var(--border);
  background: #ffffff;
  color: var(--text);
}

.main .block-container {
  max-width: 1280px;
  padding-top: 1.5rem;
  padding-bottom: 4rem;
}

h1, h2, h3 {
  color: var(--text);
  letter-spacing: 0;
}

h1 {
  font-size: 1.75rem;
  line-height: 1.2;
  margin-bottom: 0.5rem;
}

h2 {
  font-size: 1.3rem;
}

h3 {
  font-size: 1.08rem;
}

div[data-testid="stMetric"],
div[data-testid="stForm"],
div[data-testid="stExpander"],
div[data-testid="stDataFrame"],
div[data-testid="stAlert"] {
  border-radius: 14px;
}

div[data-testid="stMetric"] {
  background: var(--surface);
  border: 1px solid var(--border);
  box-shadow: none;
  padding: 1.25rem;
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
  min-height: 3rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface);
  box-shadow: none;
  font-weight: 500;
}

div.stButton > button:hover {
  border-color: var(--text);
  color: var(--text);
  box-shadow: var(--shadow);
}

button[kind="primary"]:hover,
div.stButton > button[kind="primary"]:hover {
  background: var(--primary-dark);
  border-color: var(--primary-dark);
  color: white;
}

div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div,
textarea,
input {
  border-radius: 8px !important;
}

div[data-baseweb="input"] > div,
div[data-baseweb="select"] > div {
  min-height: 3.45rem;
  border-color: var(--border) !important;
  background: #ffffff !important;
}

div[data-baseweb="input"] > div:focus-within,
div[data-baseweb="select"] > div:focus-within {
  border: 2px solid var(--text) !important;
  box-shadow: none !important;
}

[data-testid="stTabs"] [data-baseweb="tab-list"] {
  gap: 1.5rem;
  border-bottom: 1px solid var(--border);
}

[data-testid="stTabs"] [data-baseweb="tab"] {
  color: var(--muted);
  font-weight: 600;
  padding: 0.65rem 0;
}

[data-testid="stTabs"] [aria-selected="true"] {
  color: var(--text) !important;
}

[data-testid="stTabs"] [data-baseweb="tab-highlight"] {
  background-color: var(--text);
}

.app-hero {
  position: relative;
  min-height: 240px;
  overflow: hidden;
  border-radius: 20px;
  padding: 2rem;
  margin-bottom: 1.75rem;
  color: white;
  background-image: linear-gradient(90deg, rgba(34, 34, 34, 0.74) 0%, rgba(34, 34, 34, 0.38) 46%, rgba(34, 34, 34, 0.04) 100%), url('https://images.unsplash.com/photo-1601918774946-25832a4be0d6?auto=format&fit=crop&w=1800&q=85');
  background-position: center;
  background-size: cover;
}

.app-hero h1 {
  color: white;
  margin: 0 0 0.35rem 0;
}

.app-hero p {
  color: #ffffff;
  margin: 0;
  max-width: 600px;
}

.app-panel {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 1.25rem;
  box-shadow: none;
  margin: 0.75rem 0 1rem;
}

.app-section-label {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  color: var(--primary-dark);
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
  gap: 1rem;
  margin: 1.25rem 0;
}

.app-card {
  background: var(--surface);
  border: 0;
  border-radius: 14px;
  padding: 1.25rem;
  box-shadow: none;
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

.airbnb-nav {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 64px;
  margin: -0.25rem 0 1.25rem;
  border-bottom: 1px solid var(--border);
}

.airbnb-brand {
  display: inline-flex;
  align-items: center;
  gap: 0.45rem;
  color: var(--primary);
  font-size: 1.45rem;
  font-weight: 700;
}

.airbnb-brand img {
  width: 27px;
  height: 27px;
}

.airbnb-nav-links {
  display: flex;
  gap: 1.25rem;
  color: var(--text);
  font-size: 0.95rem;
  font-weight: 600;
}

.airbnb-nav-links span:last-child {
  color: var(--primary-dark);
}

@media (max-width: 744px) {
  .main .block-container {
    padding-left: 1rem;
    padding-right: 1rem;
  }

  .app-hero {
    min-height: 190px;
    padding: 1.5rem;
    border-radius: 14px;
  }

  .airbnb-nav-links {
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
<div class="airbnb-nav">
  <div class="airbnb-brand"><img src="https://upload.wikimedia.org/wikipedia/commons/6/69/Airbnb_Logo_B%C3%A9lo.svg" alt="Airbnb logo">airbnb</div>
  <div class="airbnb-nav-links"><span>숙소</span><span>체험</span><span>서비스</span><span>RFP 분석</span></div>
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
