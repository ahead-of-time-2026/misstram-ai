"""Who can do what in MissTram, as data: the control room renders it and the agent obeys it.

Four actors share one forecast:
- Timestral produces the numbers (quantiles of daily entries per station). Nothing else invents a number.
- The agent (Mistral Large 4 + tools) decides what to forecast, builds the what-if scenario, reads the
  range against a normal day and drafts actions. It can act alone only on internal, reversible things.
- The human operator approves, edits or rejects every outward action, and owns the planning rules.
- The sandbox is the only thing that "sends", and it never reaches the real world in this demo.
"""

from __future__ import annotations

ACTORS = ["Timestral", "Agent", "Operator", "Sandbox"]

# (capability, {actor: role}) — "does" = does it alone, "approves" = must say yes first, "" = cannot.
CAPABILITIES: list[tuple[str, dict[str, str]]] = [
    ("Report a signal (event, weather, accident)", {"Agent": "reads feeds", "Operator": "types one in"}),
    ("Read ridership and covariates in ClickHouse", {"Agent": "does"}),
    ("Decide what to forecast (stations, days, covariates)", {"Agent": "does", "Operator": "can override"}),
    ("Produce a forecast (quantiles)", {"Timestral": "does"}),
    ("Build a what-if scenario on top of the forecast", {"Agent": "does", "Operator": "sets the assumptions"}),
    ("Rate the crowd against a normal day", {"Agent": "does (rules below)"}),
    ("Draft actions sized at the median and at the q90", {"Agent": "does"}),
    ("Monitor and re-forecast", {"Agent": "does"}),
    ("Approve, edit or reject an action", {"Operator": "does"}),
    ("Broadcast, deploy staff, request trains, control crowds", {"Operator": "approves", "Sandbox": "sends"}),
    ("Log forecasts, proposals and decisions in ClickHouse", {"Agent": "does", "Operator": "does"}),
    ("Trace every step in Langfuse", {"Agent": "does", "Operator": "scores the agent"}),
]

ROLE_CARDS = {
    "Timestral": {
        "icon": "📈",
        "what": "Forecasts daily entries per station, with a range (q01 … q99).",
        "cannot": "Decide, explain or act.",
    },
    "Agent": {
        "icon": "🤖",
        "what": "Picks stations and covariates, runs Timestral, compares to a normal day, drafts actions.",
        "cannot": "Send anything outside: every outward action waits for a human.",
    },
    "Operator": {
        "icon": "🧑‍✈️",
        "what": "Approves, edits or rejects each action; sets the scenario assumptions and planning rules.",
        "cannot": "Change the forecast numbers.",
    },
    "Sandbox": {
        "icon": "📦",
        "what": "Receives approved actions and logs what would have been sent.",
        "cannot": "Reach real screens, apps, trains or staff in this demo.",
    },
}

# Crowd level = (risk quantile) / (normal day). Normal day = median of the last 8 same weekdays.
SEVERITY_LEVELS = [("normal", 0.0), ("watch", 1.3), ("high", 1.6), ("critical", 2.5)]
SEVERITY_ICON = {"normal": "🟢", "watch": "🟡", "high": "🟠", "critical": "🔴"}
# The signal itself must move the median by at least this much (scenario vs baseline) before the agent proposes
# an outward action: a wide band on an ordinary day is not a reason to act.
SIGNAL_EFFECT_MIN = 0.05


def severity(ratio: float) -> str:
    level = "normal"
    for name, threshold in SEVERITY_LEVELS:
        if ratio >= threshold:
            level = name
    return level


def rank(level: str) -> int:
    return [name for name, _ in SEVERITY_LEVELS].index(level)


# Planning rules: how the operator turns extra entries into resources. Example values, owned by the operator.
PLANNING_RULES = {
    "staff": 1500,  # one extra agent per 1,500 extra entries over a normal day
    "extra_trains": 4000,  # one extra train per 4,000 extra entries over a normal day
}

ACTIONS: dict[str, dict] = {
    "monitor": {
        "label": "Monitor and re-forecast",
        "acts": "Agent",
        "approval": False,
        "channel": "internal",
        "min_severity": "normal",
        "reversible": True,
    },
    "broadcast": {
        "label": "Broadcast travel advice",
        "acts": "Comms team (station screens, app)",
        "approval": True,
        "channel": "screens + app",
        "min_severity": "watch",
        "reversible": True,
    },
    "staff": {
        "label": "Extra station staff",
        "acts": "Station manager",
        "approval": True,
        "channel": "staff rota",
        "min_severity": "high",
        "reversible": True,
    },
    "extra_trains": {
        "label": "Request extra trains",
        "acts": "Line traffic control",
        "approval": True,
        "channel": "traffic control",
        "min_severity": "high",
        "reversible": False,
    },
    "crowd_control": {
        "label": "Crowd control at the entrances",
        "acts": "Station manager + security",
        "approval": True,
        "channel": "on site",
        "min_severity": "critical",
        "reversible": True,
    },
}


def allowed_actions(level: str) -> list[str]:
    """Kinds the agent may propose for a station at this crowd level."""
    return [kind for kind, action in ACTIONS.items() if rank(level) >= rank(action["min_severity"])]
