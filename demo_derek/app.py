"""MissTram control room: who decides what when a signal changes the crowd forecast, and what the decisions change.

Run from the repository root (theme flags in README.md):
    ../ahead-of-time-setup/.venv/bin/streamlit run demo_derek/app.py --server.fileWatcherType none
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # repository root, for forecast_derek

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from demo_derek import effects, roles, scorecard, style
from demo_derek.agent import run_agent
from demo_derek.decisions import decide, outbox
from demo_derek.realtime import live_check
from demo_derek.signals import accident_signal, event_signal, weather_signal
from demo_derek.style import badge, esc
from forecast_derek.stations import STATION_NAMES, VENUE_STATIONS

st.set_page_config(page_title="MissTram control room", page_icon="🚇", layout="wide")
style.inject()
UNITS = {"staff": "agents", "extra_trains": "trains"}
FIRST_DAY, LAST_DAY = date(2025, 9, 1), date(2026, 12, 31)


def day_label(day) -> str:
    return pd.Timestamp(day).strftime("%a %d %b")


# ---------- Charts ----------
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
    for day in run["plan"]["signal_days"]:
        middle = pd.Timestamp(day)
        fig.add_vrect(x0=middle - pd.Timedelta(hours=12), x1=middle + pd.Timedelta(hours=12),
                      fillcolor="rgba(255,216,0,0.28)", line_width=0, layer="below")
    fig.add_trace(go.Scatter(x=past.index, y=past, name="Observed entries", line=dict(color=style.INK, width=1.5)))
    band(fig, x, base["q10"], base["q90"], "Without the signal, q10–q90", "rgba(26,26,26,0.09)")
    fig.add_trace(go.Scatter(x=x, y=base["q50"], name="Without the signal, median",
                             line=dict(color="#8C8577", dash="dot")))
    band(fig, x, scen[low_q], scen[high_q], f"With the signal, {low_q}–{high_q}", "rgba(250,80,15,0.22)")
    fig.add_trace(go.Scatter(x=x, y=scen["q50"], name="With the signal, median",
                             line=dict(color=style.ORANGE_DARK, width=3)))
    fig.add_trace(go.Scatter(x=x, y=base["normal_entries"], name="Normal day",
                             line=dict(color=style.MUTED, dash="dash", width=1)))
    if actual.notna().any():
        fig.add_trace(go.Scatter(x=x, y=actual, mode="markers", name="What really happened",
                                 marker=dict(color=style.INK, size=11, symbol="x")))
    return style.plotly_layout(fig, 420, hovermode="x unified", yaxis_title="entries per day")


def crowd_chart(after: pd.DataFrame) -> go.Figure:
    """Crowd level per station-day: the agent's forecast, then after the operator's decisions."""
    labels = [f"{station}<br>{day_label(day)}" for station, day in zip(after["station"], after["day"])]
    fig = go.Figure()
    fig.add_trace(go.Bar(
        y=labels, x=after["ratio_risk"], orientation="h", name="Before: the agent's forecast",
        marker=dict(color=[style.LEVEL_COLOR[n] for n in after["level"]], opacity=0.35,
                    line=dict(color=style.INK, width=1)),
        text=[f"{r:.2f}×" for r in after["ratio_risk"]], textposition="outside", cliponaxis=False))
    fig.add_trace(go.Bar(
        y=labels, x=after["ratio_after"], orientation="h", name="After your decisions",
        marker=dict(color=[style.LEVEL_COLOR[n] for n in after["level_after"]], line=dict(color=style.INK, width=2)),
        text=[f"{r:.2f}×" for r in after["ratio_after"]], textposition="outside", cliponaxis=False))
    for name, threshold in roles.SEVERITY_LEVELS[1:]:
        fig.add_vline(x=threshold, line=dict(color=style.LEVEL_COLOR[name], width=2, dash="dot"))
    fig.add_vline(x=1.0, line=dict(color=style.INK, width=1))
    top = max(after["ratio_risk"].max(), after["ratio_after"].max(), 2.6) * 1.18
    fig.update_yaxes(autorange="reversed")
    return style.plotly_layout(fig, 130 + 62 * len(labels), barmode="group", bargap=0.3, xaxis_range=[0, top],
                               xaxis_title="crowd level (× a normal day)", margin=dict(l=10, r=50, t=30, b=10),
                               legend=dict(orientation="h", y=-0.12, yanchor="top", x=0))


def live_chart(run: dict, live: dict, station_id: str, day: date) -> go.Figure:
    """Cumulative entries so far against the forecast range, hour by hour (forecast × cumulative hourly share)."""
    shares = live["profile"][live["profile"]["station_id"] == station_id].set_index("hour")["share"]
    hours = list(range(24))
    cumulative_share = shares.reindex(hours, fill_value=0.0).cumsum()
    fig = go.Figure()
    for frame, name, color in ((run["baseline"], "without the signal", "rgba(26,26,26,0.09)"),
                               (run["scenario"], "with the signal", "rgba(250,80,15,0.22)")):
        row = frame[(frame["station_id"] == station_id) & (frame["target_day"] == day)].iloc[0]
        x = [h + 1 for h in hours]
        band(fig, x, row["q10"] * cumulative_share, row["q90"] * cumulative_share, f"q10–q90 path, {name}", color)
    measured = live["live"][live["live"]["station_id"] == station_id].set_index("hour")["entries"]
    if not measured.empty:
        cumulative = measured.reindex(range(int(measured.index.max()) + 1), fill_value=0).cumsum()
        fig.add_trace(go.Scatter(x=[h + 1 for h in cumulative.index], y=cumulative, name="Live entries so far",
                                 line=dict(color=style.INK, width=3)))
    return style.plotly_layout(fig, 360, xaxis_title="hour of the day (end)", yaxis_title="cumulative entries",
                               hovermode="x unified")


def accuracy_table(accuracy: dict) -> pd.DataFrame:
    rows = [("Model alone, every day of the window", accuracy["baseline"])]
    if accuracy.get("signal_days_with"):
        rows += [("Event days, forecast without the event", accuracy["signal_days_without"]),
                 ("Event days, forecast with the event", accuracy["signal_days_with"])]
    return pd.DataFrame([{"forecast": name, "station-days": block["n"], "WAPE %": block["wape_pct"],
                          "inside q10–q90 %": block["coverage_pct"]} for name, block in rows])


# ---------- Who decides what ----------
def rights_html(run: dict | None, decisions: dict) -> str:
    """Four columns: what Timestral computes, what the agent decides alone, what you decide, what the sandbox sends."""
    columns = [
        ("timestral", "", "The forecast", ["Daily entries per station, q01 … q99",
                                           "The baseline and the what-if, from the same model"],
         roles.ROLE_CARDS["Timestral"]["cannot"]),
        ("agent", "agent", "Mistral Large 4 + tools, alone",
         ["Which stations, days and covariates", "How the signal enters the forecast",
          "The crowd level of each station (rules)", "Which actions to propose, sized at q50 and q90",
          "To monitor and re-forecast"], "Cannot send anything outside MissTram."),
        ("you", "you", "The operator, for every outward action",
         ["Approve, edit or reject each action", "The size: the median or the q90", "The words of each message",
          "The assumptions: share displaced, share following advice"], "Cannot change Timestral's numbers."),
        ("sandbox", "", "What would go out", ["Only what you approved", "Logged in ClickHouse sandbox_messages"],
         roles.ROLE_CARDS["Sandbox"]["cannot"]),
    ]
    now = {}
    if run:
        outward = [p for p in run["proposals"] if p["approval"]]
        decided = sum(1 for p in outward if p["proposal_id"] in decisions)
        worst = run["impact"].sort_values("ratio_risk", ascending=False).iloc[0]
        forecasts = "1 forecast + the accident rule" if run["signal"]["kind"] == "accident" else "2 forecasts"
        now = {
            "timestral": f"{len(run['baseline'])} station-days · {forecasts}",
            "agent": (f"{len(run['plan']['stations'])} stations · {len(run['plan']['signal_days'])} day(s) · "
                      f"worst {worst['station']} {worst['level']} {worst['ratio_risk']}× · "
                      f"{len(run['proposals'])} proposal(s)"),
            "you": f"{decided} of {len(outward)} action(s) decided" if outward else "nothing to decide this time",
            "sandbox": f"{sum(1 for d in decisions.values() if d.get('sandbox_message_id'))} message(s) logged",
        }
    cells = []
    for key, css, who, items, cannot in columns:
        bullets = "".join(f"<li>{esc(item)}</li>" for item in items)
        this_run = (f'<div class="cannot" style="opacity:1;font-weight:600">THIS RUN · {esc(now[key])}</div>'
                    if key in now else "")
        cells.append(f'<div class="{css}">{badge(key)}<h4>{esc(who)}</h4><ul>{bullets}</ul>'
                     f'<div class="cannot">{esc(cannot)}</div>{this_run}</div>')
    return f'<div class="mt-rights">{"".join(cells)}</div>'


def steps_html(run: dict) -> str:
    rows = []
    for item in run["steps"]:
        key = style.STEP_BADGE.get(item["actor"], "data")
        who = badge(key, item["actor"] if key == "data" else None)
        seconds = "" if item["seconds"] is None else f"{item['seconds']} s"
        rows.append(f'<tr><td class="n">{item["#"]:02d}</td><td class="who">{who}</td>'
                    f'<td><b>{esc(item["what"])}</b><br><span style="color:{style.MUTED}">{esc(item["detail"])}</span>'
                    f'</td><td class="s">{seconds}</td></tr>')
    return f'<table class="mt-steps">{"".join(rows)}</table>'


def journal_html(run: dict, decisions: dict) -> str:
    """Who did what for this run, one line per proposal: the agent proposes, you decide, the sandbox sends."""
    worst = run["impact"].sort_values("ratio_risk", ascending=False).iloc[0]
    rows = [f"<tr><td>{badge('agent', 'Agent')} rated {esc(worst['station'])} "
            f"{style.level(worst['level'], worst['ratio_risk'])}</td><td></td><td></td></tr>"]
    for proposal in run["proposals"]:
        done = decisions.get(proposal["proposal_id"])
        agent = f"{badge('agent', 'Agent')} {esc(proposal['title'])}"
        if not proposal["approval"]:
            you, sent = f'<span style="color:{style.MUTED}">not needed: internal and reversible</span>', "—"
        elif not done:
            you, sent = "<b>waiting for you</b>", "—"
        else:
            option = done.get("option")
            size = (f" · cover {option['cover']} = {option['units']} {UNITS.get(proposal['kind'], 'units')}"
                    if option and done["status"] != "rejected" else "")
            you = f"{badge('you', 'You: ' + done['status'])}{esc(size)}"
            if done.get("sandbox_message_id"):
                sent = f"{badge('sandbox', 'Sandbox')} <code>{done['sandbox_message_id'][:8]}</code>"
            else:
                sent = "nothing sent" if done["status"] == "rejected" else "kept in this page (storage off)"
        rows.append(f'<tr><td class="lane">{agent}</td><td class="lane">{you}</td><td class="lane">{sent}</td></tr>')
    head = "<tr><th>Agent proposes</th><th>You decide</th><th>Sandbox sends</th></tr>"
    return f'<table class="mt-journal">{head}{"".join(rows)}</table>'


# ---------- Your decisions ----------
def record(run: dict, proposal: dict, decision: str, text: str, option: dict | None) -> None:
    if run["stored"]:
        result = decide(run, proposal, decision, edited_details=text, option=option)
    else:
        result = {"status": decision, "sandbox_message_id": None, "details": text or proposal["details"]}
    st.session_state["decisions"][proposal["proposal_id"]] = {**result, "option": option, "kind": proposal["kind"]}
    st.rerun()


def effect_html(changes: list[dict], size: str) -> str:
    if not changes:
        return (f'<div class="mt-effect"><b>If you approve{esc(size)}:</b> no change to the crowd level '
                "(nothing moves or nothing is left to absorb).</div>")
    lines = "<br>".join(f"{esc(c['station'])}, {day_label(c['day'])}: {style.level(c['from_level'], c['from_ratio'])}"
                        f" → {style.level(c['to_level'], c['to_ratio'])}" for c in changes[:4])
    return f'<div class="mt-effect"><b>If you approve{esc(size)}:</b><br>{lines}</div>'


def proposal_card(run: dict, proposal: dict, follow: float, closed: str | None) -> None:
    pid = proposal["proposal_id"]
    decisions = st.session_state["decisions"]
    done = decisions.get(pid)
    unit = UNITS.get(proposal["kind"], "units")
    with st.container(border=True):
        drafted = "mistral" if run["drafted_by"] != "rules" else "agent"
        st.html(f'<div class="mt-card-head">{badge(drafted, "Agent proposes")}'
                f'{style.level(proposal["level"])}<span class="mt-badge b-data">{esc(proposal["label"])}</span>'
                f'<span class="mt-badge b-data">{esc(proposal["acts"])}</span></div>'
                f'<div style="font-weight:700;font-size:1.02rem">{esc(proposal["title"])}</div>'
                f'<div>{esc(proposal["details"])}</div>'
                f'<div style="color:{style.MUTED};font-size:0.84rem">Why: {esc(proposal["why"])} · '
                f'{esc(", ".join(proposal["stations"]))} · {day_label(proposal["day"])}</div>')
        if not proposal["approval"]:
            st.html(f'<div class="mt-done">{badge("agent")} The agent does this alone: internal and reversible, '
                    "nothing leaves MissTram, nothing changes for travelers.</div>")
            return
        if done:
            option = done.get("option")
            size = (f" · cover {option['cover']} = {option['units']} {unit}"
                    if option and done["status"] != "rejected" else "")
            sent = (f" → {badge('sandbox', 'Sandbox')} <code>{done['sandbox_message_id'][:8]}</code>"
                    if done.get("sandbox_message_id") else "")
            st.html(f'<div class="mt-done {done["status"]}">{badge("you", "You: " + done["status"])}{esc(size)}'
                    f"{sent}</div>")
            return
        st.html(f'{badge("you")} <span style="font-size:0.86rem">approve, edit or reject — '
                "nothing goes out without you</span>")
        option = None
        if proposal["options"]:
            labels = [f"Cover {o['cover']}: {o['units']} {unit} for {o['extra_entries']:,} extra entries"
                      for o in proposal["options"]]
            option = proposal["options"][labels.index(st.radio("Size", labels, key=f"size-{pid}"))]
        changes = effects.preview(run["impact"], run["proposals"], decisions, proposal, option, follow, closed)
        size = f" (cover {option['cover']}: {option['units']} {unit})" if option else ""
        st.html(effect_html(changes, size))
        text = st.text_area("Message / details (change it, then press Approve my edit)", proposal["details"],
                            key=f"text-{pid}", height=80)
        approve, edit, reject = st.columns(3)
        if approve.button("Approve", key=f"approve-{pid}", type="primary", use_container_width=True):
            record(run, proposal, "approved", "", option)
        if edit.button("Approve my edit", key=f"edit-{pid}", use_container_width=True):
            record(run, proposal, "edited", text, option)
        if reject.button("Reject", key=f"reject-{pid}", use_container_width=True):
            record(run, proposal, "rejected", "", option)


# ---------- Sidebar: the signal ----------
with st.sidebar:
    st.html(f'{style.stripe()}<div class="mt-kicker">Step 1 · a feed or you</div>'
            '<div style="font-weight:700;font-size:1.3rem">Report a signal</div>')
    kind = st.radio("What happens?", ["event", "weather", "accident"],
                    format_func={"event": "Big event", "weather": "Weather change", "accident": "Accident"}.get)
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
        closed_id = st.selectbox("Closed station", ids, index=ids.index("71084"), format_func=STATION_NAMES.get)
        day = st.date_input("Day", date(2026, 6, 23), min_value=FIRST_DAY, max_value=LAST_DAY)
        share = st.slider("Share of the day's entries displaced (your assumption)", 0.05, 0.6, 0.3, 0.05)
        signal = accident_signal(closed_id, day, share)
    st.caption(f"**Known ahead:** {signal.known_ahead}  \n**Enters the forecast as:** {signal.enters_as}")
    st.divider()
    use_mistral = st.toggle("Draft with Mistral Large 4 (about 40 s)", value=True)
    store = st.toggle("Store in ClickHouse", value=True)
    if st.button("Run the agent", type="primary", use_container_width=True):
        with st.spinner("Agent running: data → Timestral → impact → drafts…"):
            st.session_state["run"] = run_agent(signal, use_mistral=use_mistral, store=store)
            st.session_state["decisions"] = {}
            st.session_state.pop("live", None)
    st.caption("IDFM daily entries run until 30 June 2026, so the demo replays past days: "
               "the chart shows what really happened next to the forecast.")

# ---------- Header: who decides what ----------
run = st.session_state.get("run")
decisions = st.session_state.setdefault("decisions", {})
style.header("Ahead of Time · Paris metro and RER", "MissTram control room",
             f"{badge('timestral')} the numbers &nbsp; {badge('agent')} what to forecast and what to propose "
             f"&nbsp; {badge('you')} what goes out &nbsp; {badge('sandbox')} only what you approved")
st.html(rights_html(run, decisions))

with st.expander("The full matrix, the crowd levels and the action catalogue"):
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
        st.caption(f"Planning rules (yours, example values): 1 extra agent per {roles.PLANNING_RULES['staff']:,} "
                   f"extra entries, 1 extra train per {roles.PLANNING_RULES['extra_trains']:,}.")

if run is None:
    st.info("Step 1: pick a signal in the sidebar and press **Run the agent**.")
    st.stop()

closed = run["signal"].get("params", {}).get("closed_station")
tab_agent, tab_human, tab_action, tab_live, tab_score, tab_trace = st.tabs(
    ["2 · Agent decides", "3 · You decide → the crowd", "4 · Sandbox", "Live check · ClickHouse",
     "Scorecard · Langfuse", "Trace and storage"])

with tab_agent:
    st.html(f'<div class="mt-effect" style="border-left-color:{style.ORANGE_DARK}">{badge("agent")} '
            f'{esc(run["summary"])}</div>')
    st.html(steps_html(run))
    accuracy = run.get("accuracy") or {}
    if accuracy.get("days_scored"):
        st.markdown("**Accuracy against what really happened** (WAPE = sum of absolute errors ÷ sum of actuals)")
        st.dataframe(accuracy_table(accuracy), hide_index=True, use_container_width=True)
        if accuracy["data_gaps"]:
            st.warning("Left out of the score as closures or data gaps, for the operator to label: " + "; ".join(
                f"{g['station']} on {g['day']} ({g['actual']} entries)" for g in accuracy["data_gaps"]))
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
    cards, crowd = st.columns([1, 1], gap="large")
    with crowd:
        st.html(f'{badge("you")} <b>Your assumption</b>')
        follow = st.slider("Share of the extra crowd that follows a broadcast", 0.0, 0.5, effects.FOLLOW_ADVICE,
                           0.05, help="Moved to nearby stations without advice, or to another time.")
        after = effects.apply(run["impact"], run["proposals"], decisions, follow, closed)
        hot = ["high", "critical"]
        before_hot, after_hot = int(after["level"].isin(hot).sum()), int(after["level_after"].isin(hot).sum())
        st.html(f'<div class="mt-kicker">The crowd after your decisions</div>'
                f'<div style="font-size:0.84rem;color:{style.MUTED}">Faded bar = the agent\'s forecast at the '
                "risk quantile. Solid bar = after what you approved. Black line = a normal day; dotted lines = "
                f"{', '.join(f'{n} {v}×' for n, v in roles.SEVERITY_LEVELS[1:])}.</div>")
        st.plotly_chart(crowd_chart(after), use_container_width=True)
        hot_metric, moved_metric, added_metric = st.columns(3)
        hot_metric.metric("Hot spots", after_hot, after_hot - before_hot, delta_color="inverse",
                          help="Station-days at high or critical after your decisions (change vs the agent's).")
        moved_metric.metric("Moved", f"{after['moved_out'].sum() / 1000:,.1f}k",
                            help="Travelers moved by the broadcasts you approved: to nearby stations or another time.")
        added_metric.metric("Absorbed", f"+{after['capacity_added'].sum() / 1000:,.1f}k",
                            help="Extra entries absorbed by the trains, staff and crowd control you approved.")
        with st.expander("Traffic per station: before → after (entries)"):
            st.dataframe(after[["station", "day", "normal", "risk_entries", "moved_out", "moved_in", "entries_after",
                                "capacity_added", "capacity", "ratio_risk", "ratio_after", "level", "level_after",
                                "changed_by"]].round(0).rename(columns={
                                    "risk_entries": "entries before", "moved_out": "moved away",
                                    "moved_in": "moved in", "entries_after": "entries after",
                                    "capacity_added": "capacity added", "ratio_risk": "× before",
                                    "ratio_after": "× after", "level": "level before", "changed_by": "by"}),
                         hide_index=True, use_container_width=True)
        st.caption(f"Crowd level after = (risk entries − moved away + moved in) ÷ (normal day + capacity added). "
                   f"One extra train absorbs {roles.PLANNING_RULES['extra_trains']:,} entries, one agent "
                   f"{roles.PLANNING_RULES['staff']:,}, crowd control {effects.CROWD_CONTROL_SHARE:.0%} of a normal "
                   "day. Your planning assumptions, example values: Timestral's forecast itself never changes.")
        st.html('<div class="mt-kicker" style="margin-top:10px">Decision journal</div>' + journal_html(run, decisions))
    with cards:
        outward = [p for p in run["proposals"] if p["approval"]]
        st.html(f'<div class="mt-kicker">{len(outward)} action(s) wait for you · '
                f'{sum(1 for p in outward if p["proposal_id"] in decisions)} decided</div>')
        for proposal in run["proposals"]:
            proposal_card(run, proposal, follow, closed)

with tab_action:
    st.html(f'{badge("sandbox")} Approved actions go to the <b>sandbox only</b>: these rows are what '
            "<i>would</i> have been sent.")
    if run["stored"]:
        decided, messages = outbox(run["run_id"])
        st.markdown("**ClickHouse `sandbox_messages`**")
        st.dataframe(messages, hide_index=True, use_container_width=True)
        st.markdown("**ClickHouse `operator_decisions`**")
        st.dataframe(decided, hide_index=True, use_container_width=True)
    else:
        st.warning("Storage is off for this run: decisions stay in this page.")
        st.json(decisions)

with tab_live:
    st.markdown(
        "Validations land in ClickHouse `validations_live` as they happen. The materialized view "
        "`live_station_hour_mv` sums them per station and hour at insert time, and **one SQL query** compares the "
        "day so far with the Timestral range scaled by the IDFM hourly profile. *above q90* = the day runs hotter "
        "than forecast: the agent re-plans or alerts the operator. Here the live feed is a **replay of the real "
        "day** (IDFM open data has no live counts): its total, spread over the hourly profile, with the extra "
        "volume of an event at 22:00 and 23:00, when the crowd leaves.")
    if not run["stored"]:
        st.warning("Run the agent with storage on: the live check reads the forecasts from ClickHouse.")
    else:
        live_day = st.selectbox("Day to replay", run["plan"]["signal_days"])
        until = st.slider("Stream the real day up to this hour", 6, 24, 23)
        if st.button("Stream into ClickHouse and check", type="primary"):
            st.session_state["live"] = live_check(run, date.fromisoformat(live_day), until)
            st.session_state["live_day"] = live_day
        live = st.session_state.get("live")
        if live:
            rows_metric, insert_metric, query_metric = st.columns(3)
            rows_metric.metric("Rows streamed", live["rows"])
            insert_metric.metric("Insert + materialized view (ms)", live["insert_ms"])
            query_metric.metric("Live check query (ms)", live["query_ms"])
            icons = {"above q90": "🔴 above q90", "below q10": "🔵 below q10", "inside q10-q90": "🟢 inside"}
            nowcast = live["nowcast"].assign(status=live["nowcast"]["status"].map(icons),
                                             forecast=live["nowcast"]["forecast"].str.split(":").str[0])
            st.dataframe(nowcast.drop(columns=["station_id"]), hide_index=True, use_container_width=True)
            live_ids = list(dict.fromkeys(live["nowcast"]["station_id"]))
            if live_ids:
                hot_ids = live["nowcast"][live["nowcast"]["status"] == "above q90"]["station_id"].tolist()
                chosen = st.selectbox("Station", live_ids, index=live_ids.index(hot_ids[0]) if hot_ids else 0,
                                      format_func=STATION_NAMES.get, key="live-station")
                st.plotly_chart(live_chart(run, live, chosen, date.fromisoformat(st.session_state["live_day"])),
                                use_container_width=True)
            with st.expander("The live check, in SQL"):
                st.code(live["sql"], language="sql")

with tab_score:
    st.markdown(
        "Every agent run is one Langfuse trace. The agent scores itself (`policy_check`, `drafts_grounded`), "
        "the forecast is scored against what really happened (`replay_*`), and **the operator scores the agent**: "
        "each approve, edit or reject is a `human_decision` score. ClickHouse keeps the details of every decision.")
    if st.button("Refresh the scorecard"):
        st.session_state["scorecard"] = (scorecard.langfuse_scores(), scorecard.human_decisions(),
                                         scorecard.agent_runs())
    if "scorecard" in st.session_state:
        scores, decided, runs = st.session_state["scorecard"]
        st.markdown("**Langfuse scores, last 7 days** (read back from the Langfuse API)")
        st.dataframe(scores, hide_index=True, use_container_width=True)
        left, right = st.columns(2)
        left.markdown("**Operator decisions per action** (ClickHouse `operator_decisions`)")
        left.dataframe(decided, hide_index=True, use_container_width=True)
        right.markdown("**Agent runs** (ClickHouse `agent_outputs`)")
        right.dataframe(runs, hide_index=True, use_container_width=True)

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
