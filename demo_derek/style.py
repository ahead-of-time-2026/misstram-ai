"""The control room's look: warm paper, black ink, a red → yellow heat scale, square corners, monospace labels.

Inspired by Mistral AI's palette for the hackathon; the motif is our own five-colour stripe, no third-party logo.
Run with the theme flags in README.md so Streamlit's own widgets use the same colours.
"""

from __future__ import annotations

import html

import plotly.graph_objects as go
import streamlit as st

INK = "#1A1A1A"
PAPER = "#FFFAF0"
BEIGE = "#FFF0D6"
LINE = "#E6DCC8"
MUTED = "#6B6355"
RED = "#E10500"
ORANGE_DARK = "#FA500F"
ORANGE = "#FF8205"
AMBER = "#FFAF00"
YELLOW = "#FFD800"
STRIPE = [RED, ORANGE_DARK, ORANGE, AMBER, YELLOW]
MONO = "ui-monospace, 'SF Mono', Menlo, Consolas, monospace"

LEVEL_COLOR = {"normal": "#8C8577", "watch": YELLOW, "high": ORANGE, "critical": RED}
LEVEL_TEXT = {"normal": PAPER, "watch": INK, "high": INK, "critical": PAPER}

# Who decides what: one badge style per actor, used everywhere on the screen.
BADGES = {
    "timestral": ("Timestral computes", "b-timestral"),
    "agent": ("Agent decides", "b-agent"),
    "mistral": ("Mistral Large 4 drafts", "b-agent"),
    "you": ("You decide", "b-you"),
    "sandbox": ("Sandbox sends", "b-sandbox"),
    "data": ("Data", "b-data"),
}
STEP_BADGE = {"Agent": "agent", "Agent (rules)": "agent", "Mistral Large 4": "mistral", "Timestral": "timestral",
              "ClickHouse": "data", "ClickHouse / IDFM": "data", "Operator": "you", "Sandbox": "sandbox"}

CSS = f"""
<style>
.stApp {{ background: {PAPER}; }}
header[data-testid="stHeader"] {{ background: transparent; }}
section[data-testid="stSidebar"] {{ background: {BEIGE}; border-right: 1px solid {INK}; }}
h1, h2, h3, h4 {{ color: {INK}; letter-spacing: -0.02em; }}
.stButton button, .stLinkButton a, .stDownloadButton button {{ border-radius: 0 !important; border: 1px solid {INK}; }}
.stButton button[kind="primary"] {{ background: {INK}; color: {PAPER}; border-color: {INK}; }}
.stButton button[kind="primary"]:hover {{ background: {ORANGE_DARK}; border-color: {ORANGE_DARK}; color: {PAPER}; }}
.stTabs [data-baseweb="tab"] p {{ font-family: {MONO}; text-transform: uppercase; font-size: 0.78rem;
  letter-spacing: 0.05em; }}
.stTabs [data-baseweb="tab-highlight"] {{ background: {ORANGE_DARK}; }}
div[data-testid="stMetricValue"] {{ font-family: {MONO}; }}
.mt-stripe {{ display: flex; height: 8px; margin: 0 0 14px 0; }}
.mt-stripe span {{ flex: 1; }}
.mt-kicker {{ font-family: {MONO}; text-transform: uppercase; letter-spacing: 0.08em; font-size: 0.72rem;
  color: {MUTED}; margin-bottom: 2px; }}
.mt-title {{ font-size: 2.1rem; font-weight: 700; letter-spacing: -0.03em; color: {INK}; line-height: 1.1; }}
.mt-sub {{ color: {INK}; font-size: 1.02rem; margin: 6px 0 16px 0; }}
.mt-badge {{ display: inline-block; padding: 2px 7px; font-family: {MONO}; font-size: 0.66rem; font-weight: 600;
  text-transform: uppercase; letter-spacing: 0.06em; white-space: nowrap; vertical-align: middle; }}
.b-agent {{ background: {ORANGE_DARK}; color: #fff; }}
.b-you {{ background: {INK}; color: {YELLOW}; }}
.b-timestral {{ background: {PAPER}; color: {INK}; border: 1px solid {INK}; }}
.b-sandbox {{ background: {YELLOW}; color: {INK}; }}
.b-data {{ background: transparent; color: {MUTED}; border: 1px solid {LINE}; }}
.mt-level {{ display: inline-block; padding: 2px 8px; font-family: {MONO}; font-size: 0.7rem; font-weight: 700;
  text-transform: uppercase; letter-spacing: 0.05em; }}
.mt-rights {{ display: grid; grid-template-columns: repeat(4, 1fr); border: 1px solid {INK}; margin: 4px 0 18px 0; }}
.mt-rights > div {{ padding: 14px 16px; border-right: 1px solid {INK}; background: {PAPER}; }}
.mt-rights > div:last-child {{ border-right: none; }}
.mt-rights > div.you {{ background: {INK}; color: {PAPER}; }}
.mt-rights > div.agent {{ background: #FFF3E8; }}
.mt-rights h4 {{ margin: 6px 0 6px 0; font-size: 1.0rem; }}
.mt-rights > div.you h4 {{ color: {YELLOW}; }}
.mt-rights ul {{ margin: 0; padding-left: 1.05rem; font-size: 0.86rem; }}
.mt-rights .cannot {{ font-size: 0.76rem; opacity: 0.75; margin-top: 8px; font-family: {MONO}; }}
.mt-flow {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 0; margin: 0 0 12px 0; }}
.mt-flow > div {{ padding: 10px 14px; border-top: 4px solid {INK}; background: {BEIGE}; margin-right: 8px; }}
.mt-flow .v {{ font-weight: 700; font-size: 1.05rem; }}
.mt-flow .n {{ font-size: 0.8rem; color: {MUTED}; }}
.mt-steps {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
.mt-steps td {{ padding: 7px 8px; border-bottom: 1px solid {LINE}; vertical-align: top; }}
.mt-steps td.n {{ font-family: {MONO}; color: {MUTED}; width: 28px; }}
.mt-steps td.s {{ font-family: {MONO}; color: {MUTED}; text-align: right; width: 60px; }}
.mt-steps td.who {{ width: 190px; }}
.mt-card-head {{ display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin-bottom: 4px; }}
.mt-effect {{ border-left: 4px solid {ORANGE_DARK}; background: #FFF3E8; padding: 8px 10px; font-size: 0.86rem;
  margin: 6px 0; }}
.mt-done {{ border-left: 4px solid {INK}; background: {BEIGE}; padding: 8px 10px; font-size: 0.86rem; }}
.mt-done.rejected {{ border-left-color: {MUTED}; }}
.mt-journal {{ width: 100%; border-collapse: collapse; font-size: 0.84rem; }}
.mt-journal td {{ padding: 6px 6px; border-bottom: 1px solid {LINE}; vertical-align: top; }}
.mt-journal td.lane {{ width: 33%; }}
.mt-journal th {{ font-family: {MONO}; font-size: 0.68rem; text-transform: uppercase; letter-spacing: 0.06em;
  text-align: left; color: {MUTED}; padding: 4px 6px; border-bottom: 1px solid {INK}; }}
</style>
"""


def inject() -> None:
    st.html(CSS)


def esc(text) -> str:
    return html.escape(str(text))


def badge(key: str, text: str | None = None) -> str:
    label, css = BADGES[key]
    return f'<span class="mt-badge {css}">{esc(text or label)}</span>'


def level(name: str, ratio: float | None = None) -> str:
    text = name if ratio is None else f"{name} {ratio:.2f}×"
    return (f'<span class="mt-level" style="background:{LEVEL_COLOR[name]};color:{LEVEL_TEXT[name]}">'
            f"{esc(text)}</span>")


def stripe() -> str:
    return '<div class="mt-stripe">' + "".join(f'<span style="background:{c}"></span>' for c in STRIPE) + "</div>"


def header(kicker: str, title: str, sub: str) -> None:
    st.html(f'{stripe()}<div class="mt-kicker">{esc(kicker)}</div><div class="mt-title">{esc(title)}</div>'
            f'<div class="mt-sub">{sub}</div>')


def plotly_layout(fig: go.Figure, height: int, **extra) -> go.Figure:
    layout = dict(
        height=height, margin=dict(l=10, r=10, t=30, b=10), paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(family=MONO, color=INK, size=12),
        legend=dict(orientation="h", y=-0.2, font=dict(size=11)), hoverlabel=dict(font_family=MONO))
    layout.update(extra)
    fig.update_layout(**layout)
    fig.update_xaxes(showgrid=False, linecolor=INK, ticks="outside", tickcolor=INK)
    fig.update_yaxes(gridcolor=LINE, zeroline=False, linecolor=INK)
    return fig
