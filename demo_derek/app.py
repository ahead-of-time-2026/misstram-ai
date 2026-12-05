"""MissTram control room: who does what when a signal changes the crowd forecast.

Run from the repository root:
    ../ahead-of-time-setup/.venv/bin/streamlit run demo_derek/app.py --server.fileWatcherType none
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repository root, for forecast_derek

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from demo_derek import roles
from demo_derek.agent import run_agent
from demo_derek.decisions import decide, outbox
from demo_derek.signals import accident_signal, event_signal, weather_signal
from forecast_derek.stations import STATION_NAMES, VENUE_STATIONS

st.set_page_config(page_title="MissTram control room", page_icon="🚇", layout="wide")
UNITS = {"staff": "agents", "extra_trains": "trains"}
FIRST_DAY, LAST_DAY = date(2025, 9, 1), date(2026, 12, 31)


def band(fig: go.Figure, x, low, high, name: str, color: str) -> None:
    fig.add_trace(go.Scatter(x=x, y=high, line=dict(width=0), showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=x, y=low, fill="tonexty", fillcolor=color, line=dict(width=0), name=name,
                             hoverinfo="skip"))


def chart(run: dict, station_id: str) -> go.Figure:
    low_q, high_q = ("q05", "q95") if run["signal"]["kind"] == "accident" else ("q10", "q90")
    base = run["baseline"][run["baseline"]["station_id"] == station_id]
    scen = run["scenario"][run["scenario"]["station_id"] == station_id]
    x = pd.to_datetime(base["target_day"])
    history = run["history"][station_id]
    past = history[x.min() - pd.Timedelta(days=14): x.min() - pd.Timedelta(days=1)]
    actual = history.reindex(x)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=past.index, y=past, name="Observed entries", line=dict(color="#4a4a4a")))
    band(fig, x, base["q10"], base["q90"], "Baseline q10–q90 (without the signal)", "rgba(120,120,120,0.22)")
    fig.add_trace(go.Scatter(x=x, y=base["q50"], name="Baseline median", line=dict(color="#8a8a8a", dash="dot")))
    band(fig, x, scen[low_q], scen[high_q], f"Scenario {low_q}–{high_q} (with the signal)", "rgba(230,81,0,0.25)")
    fig.add_trace(go.Scatter(x=x, y=scen["q50"], name="Scenario median", line=dict(color="#e65100", width=3)))
    fig.add_trace(go.Scatter(x=x, y=base["normal_entries"], name="Normal day",
                             line=dict(color="#2e7d32", dash="dash")))
    if actual.notna().any():
        fig.add_trace(go.Scatter(x=x, y=actual, mode="markers", name="What really happened",
                                 marker=dict(color="black", size=10, symbol="x")))
    for day in run["plan"]["signal_days"]:
        middle = pd.Timestamp(day)
        fig.add_vrect(x0=middle - pd.Timedelta(hours=12), x1=middle + pd.Timedelta(hours=12),
                      fillcolor="rgba(255,193,7,0.2)", line_width=0)
    fig.update_layout(height=420, margin=dict(l=10, r=10, t=10, b=10), hovermode="x unified",
                      legend=dict(orientation="h", y=-0.18), yaxis_title="entries per day")
    return fig


def record(run: dict, proposal: dict, decision: str, text: str, option: dict | None) -> None:
    if run["stored"]:
        result = decide(run, proposal, decision, edited_details=text, option=option)
    else:
        result = {"status": decision, "sandbox_message_id": None, "details": text or proposal["details"]}
    st.session_state["decisions"][proposal["proposal_id"]] = result
    st.rerun()


def proposal_card(run: dict, proposal: dict) -> None:
    pid = proposal["proposal_id"]
    done = st.session_state["decisions"].get(pid)
    with st.container(border=True):
        info, act = st.columns([3, 2])
        with info:
            st.markdown(f"{roles.SEVERITY_ICON.get(proposal['level'], '')} **{proposal['title']}**")
            st.write(proposal["details"])
            st.caption(f"Why: {proposal['why']}")
            st.caption(f"{proposal['label']} · executed by **{proposal['acts']}** · "
                       f"{', '.join(proposal['stations'])} · {proposal['day']}")
            if proposal["options"]:
                unit = UNITS.get(proposal["kind"], "units")
                st.dataframe(pd.DataFrame(proposal["options"]).rename(
                    columns={"cover": "sized to cover", "extra_entries": "extra entries", "units": unit}),
                    hide_index=True)
        with act:
            if not proposal["approval"]:
                st.success("🤖 The agent does this alone: internal and reversible, nothing leaves MissTram.")
            elif done:
                where = (f" → sandbox message `{done['sandbox_message_id'][:8]}`"
                         if done.get("sandbox_message_id") else "")
                (st.error if done["status"] == "rejected" else st.success)(
                    f"🧑‍✈️ {done['status'].title()} by the operator{where}")
            else:
                st.markdown("🧑‍✈️ **Operator decision**")
                option = None
                if proposal["options"]:
                    unit = UNITS.get(proposal["kind"], "units")
                    labels = [f"Cover {o['cover']}: {o['units']} {unit}" for o in proposal["options"]]
                    option = proposal["options"][labels.index(st.radio("Size", labels, key=f"size-{pid}"))]
                text = st.text_area("Message / details (edit, then press Edit to approve your text)",
                                    proposal["details"], key=f"text-{pid}", height=90)
                approve, edit, reject = st.columns(3)
                if approve.button("✅ Approve", key=f"approve-{pid}", use_container_width=True):
                    record(run, proposal, "approved", "", option)
                if edit.button("✏️ Edit", key=f"edit-{pid}", use_container_width=True):
                    record(run, proposal, "edited", text, option)
                if reject.button("❌ Reject", key=f"reject-{pid}", use_container_width=True):
                    record(run, proposal, "rejected", "", option)


# ---------- Sidebar: the signal ----------
with st.sidebar:
    st.header("① Signal")
    kind = st.radio("What happens?", ["event", "weather", "accident"],
                    format_func={"event": "🎤 Big event", "weather": "🌧️ Weather change",
                                 "accident": "🚨 Accident"}.get)
    venues = list(VENUE_STATIONS)
    if kind == "event":
        venue = st.selectbox("Venue", venues, index=venues.index("Stade de France"))
        day = st.date_input("Event day", date(2026, 5, 23), min_value=FIRST_DAY, max_value=LAST_DAY)
        days = st.slider("Event days in a row", 1, 3, 2)
        signal = event_signal(venue, day, days)
    elif kind == "weather":
        venue = st.selectbox("Area", venues, index=venues.index("Accor Arena"))
        day = st.date_input("Day", date(2026, 6, 23), min_value=FIRST_DAY, max_value=LAST_DAY)
        rain = st.slider("Rain (mm)", 0, 40, 25)
        temp = st.slider("Max temperature (°C)", -5, 40, 12)
        signal = weather_signal(venue, day, rain, temp)
    else:
        ids = sorted(STATION_NAMES, key=STATION_NAMES.get)
        closed = st.selectbox("Closed station", ids, index=ids.index("71084"), format_func=STATION_NAMES.get)
        day = st.date_input("Day", date(2026, 6, 23), min_value=FIRST_DAY, max_value=LAST_DAY)
        share = st.slider("Share of the day's entries displaced (operator assumption)", 0.05, 0.6, 0.3, 0.05)
        signal = accident_signal(closed, day, share)
    st.caption(f"**Known ahead:** {signal.known_ahead}  \n**Enters the forecast as:** {signal.enters_as}")
    st.divider()
    use_mistral = st.toggle("Draft with Mistral Large 4 (about 40 s)", value=True)
    store = st.toggle("Store in ClickHouse", value=True)
    if st.button("▶ Run the agent", type="primary", use_container_width=True):
        with st.spinner("Agent running: data → Timestral → impact → drafts…"):
            st.session_state["run"] = run_agent(signal, use_mistral=use_mistral, store=store)
            st.session_state["decisions"] = {}
    st.caption("IDFM daily entries run until 30 June 2026, so the demo replays past days: "
               "the chart shows what really happened next to the forecast.")

# ---------- Who does what ----------
st.title("🚇 MissTram control room")
st.markdown("**Timestral forecasts · the agent proposes · a human decides · only the sandbox acts**")
for column, actor in zip(st.columns(4), roles.ACTORS):
    card = roles.ROLE_CARDS[actor]
    with column.container(border=True):
        st.markdown(f"**{card['icon']} {actor}**")
        st.write(card["what"])
        st.caption(f"Cannot: {card['cannot']}")

with st.expander("Who can do what: the full matrix, crowd levels and the action catalogue"):
    st.dataframe(pd.DataFrame([{"Capability": capability, **{a: who.get(a, "—") for a in roles.ACTORS}}
                               for capability, who in roles.CAPABILITIES]),
                 hide_index=True, use_container_width=True)
    levels, actions = st.columns([1, 2])
    with levels:
        st.markdown("**Crowd level** = risk quantile ÷ normal day")
        st.dataframe(pd.DataFrame([{"level": f"{roles.SEVERITY_ICON[n]} {n}", "from": f"{v}×"}
                                   for n, v in roles.SEVERITY_LEVELS]), hide_index=True)
        st.caption(f"Normal day = median of the last 8 same weekdays. An outward action also needs the signal "
                   f"to move the median by at least {roles.SIGNAL_EFFECT_MIN:.0%}.")
    with actions:
        st.markdown("**Action catalogue** (the agent can only pick from it)")
        st.dataframe(pd.DataFrame([{"action": a["label"], "executed by": a["acts"],
                                    "approval": "operator" if a["approval"] else "none (internal)",
                                    "from level": a["min_severity"], "reversible": "yes" if a["reversible"] else "no"}
                                   for a in roles.ACTIONS.values()]), hide_index=True, use_container_width=True)
        st.caption(f"Planning rules (operator-owned, example values): 1 extra agent per "
                   f"{roles.PLANNING_RULES['staff']:,} extra entries, 1 extra train per "
                   f"{roles.PLANNING_RULES['extra_trains']:,}.")

run = st.session_state.get("run")
if run is None:
    st.info("Pick a signal in the sidebar and press **Run the agent**.")
    st.stop()

# ---------- The flow for this run ----------
decisions = st.session_state.setdefault("decisions", {})
needs_approval = [p for p in run["proposals"] if p["approval"]]
in_sandbox = [d for d in decisions.values() if d.get("sandbox_message_id")]
flow = [
    ("① Signal", run["signal"]["title"], f"{run['signal']['source']} · {run['signal']['day']}"),
    ("② Agent", f"{len(run['proposals'])} proposal(s)", f"drafted by {run['drafted_by'].split(' (')[0]}"),
    ("③ Human", f"{len(decisions)} / {len(needs_approval)} decided", "approve · edit · reject"),
    ("④ Action", f"{len(in_sandbox)} in the sandbox", "nothing is sent for real"),
]
for column, (head, value, note) in zip(st.columns(4), flow):
    with column.container(border=True):
        st.caption(head)
        st.markdown(f"**{value}**")
        st.caption(note)

tab_agent, tab_human, tab_action, tab_trace = st.tabs(
    ["② What the agent did", "③ Human decision", "④ Actions (sandbox)", "🔎 Trace and storage"])

with tab_agent:
    st.info(run["summary"])
    st.dataframe(pd.DataFrame(run["steps"]).astype({"seconds": "object"}).fillna(""), hide_index=True,
                 use_container_width=True)
    impact = run["impact"]
    worst = impact.sort_values("ratio_risk", ascending=False).iloc[0]["station_id"]
    station_ids = list(dict.fromkeys(impact["station_id"]))
    station_id = st.selectbox("Station", station_ids, index=station_ids.index(worst), format_func=STATION_NAMES.get)
    st.plotly_chart(chart(run, station_id), use_container_width=True)
    if run["signal"]["kind"] != "event":
        st.caption("This signal is a what-if on a past day: the crosses show the day as it really was, "
                   "without the signal.")
    table = impact.assign(level=impact["level"].map(lambda n: f"{roles.SEVERITY_ICON[n]} {n}"))
    st.dataframe(table[["station", "day", "normal", "baseline_q50", "q50", "risk_q", "risk_entries", "ratio_risk",
                        "signal_effect_pct", "level", "actual"]].rename(columns={
                            "baseline_q50": "median without", "q50": "median with", "risk_q": "risk quantile",
                            "risk_entries": "risk entries", "ratio_risk": "× normal", "signal_effect_pct": "signal effect %",
                            "actual": "what really happened"}),
                 hide_index=True, use_container_width=True)

with tab_human:
    st.markdown("The agent cannot send anything. Each outward action waits for the operator, who can pick the "
                "size (median or risk quantile), edit the message, or reject it.")
    for proposal in run["proposals"]:
        proposal_card(run, proposal)

with tab_action:
    st.markdown("Approved actions go to the **sandbox only**: these rows are what *would* have been sent.")
    if run["stored"]:
        decided, messages = outbox(run["run_id"])
        st.markdown("**ClickHouse `sandbox_messages`**")
        st.dataframe(messages, hide_index=True, use_container_width=True)
        st.markdown("**ClickHouse `operator_decisions`**")
        st.dataframe(decided, hide_index=True, use_container_width=True)
    else:
        st.warning("Storage is off for this run: decisions stay in this page.")
        st.json(decisions)

with tab_trace:
    if run["trace_url"]:
        st.link_button("Open this run in Langfuse", run["trace_url"])
    st.markdown(
        f"- **run_id** `{run['run_id']}`\n"
        "- **Langfuse**: one trace per agent run with the spans `clickhouse.query`, `open_meteo.daily`, "
        "`timestral.forecast` (baseline, scenario), `mistral.draft`; scores `policy_check` (agent) and "
        "`human_decision` (operator: approved 1, edited 0.5, rejected 0)\n"
        "- **ClickHouse**: `forecasts` (purpose `baseline:*` / `scenario:*`), `agent_outputs` (signal, plan, steps, "
        "impact, proposals, run_summary), `operator_decisions`, `sandbox_messages`")
    st.code(f"SELECT agent, ts FROM agent_outputs WHERE run_id = '{run['run_id']}' ORDER BY ts;\n"
            f"SELECT decision, decided_at FROM operator_decisions WHERE run_id = '{run['run_id']}';\n"
            f"SELECT kind, status, payload FROM sandbox_messages WHERE run_id = '{run['run_id']}';", language="sql")
    if run["store_error"]:
        st.error(run["store_error"])
