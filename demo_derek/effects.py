"""What the operator's decisions do to the crowd.

Timestral's forecast never changes. The operator's decisions change two things, with planning assumptions the
operator owns (example values, shown on screen):

- Where travelers go. An approved broadcast moves a share of the extra crowd (entries above a normal day) at the
  advised stations to nearby stations that are not advised, pro rata of their normal day. When every nearby station
  is advised, those travelers take another time or another mode: they leave the peak.
- What a station can absorb. Each extra train adds PLANNING_RULES["extra_trains"] entries, each extra agent
  PLANNING_RULES["staff"] (the same rules that sized the action, so an option sized at the q90 brings the q90 back to
  a normal day's load), crowd control CROWD_CONTROL_SHARE of a normal day.

Crowd level after = (risk entries − moved away + moved in) ÷ (normal day + capacity added).
A rejected action changes nothing; "monitor" changes nothing.
"""

from __future__ import annotations

import pandas as pd

from demo_derek import roles
from demo_derek.signals import nearby_stations

FOLLOW_ADVICE = 0.15  # share of the extra crowd that follows a broadcast (operator assumption)
CROWD_CONTROL_SHARE = 0.20  # queues and one-way flows: + 20% of a normal day absorbed (operator assumption)
ACTIVE = {"approved", "edited"}


def chosen_units(proposal: dict, decision: dict) -> int:
    option = decision.get("option") or (proposal["options"][0] if proposal["options"] else None)
    return int(option["units"]) if option else 0


def apply(impact: pd.DataFrame, proposals: list[dict], decisions: dict, follow: float = FOLLOW_ADVICE,
          closed: str | None = None) -> pd.DataFrame:
    """One row per station and day: the crowd before and after the operator's decisions."""
    frame = impact[["station_id", "station", "day", "normal", "risk_q", "risk_entries", "ratio_risk",
                    "level"]].copy().reset_index(drop=True)
    frame[["moved_out", "moved_in", "capacity_added"]] = 0.0
    frame["changed_by"] = ""

    def rows(day: str, station_ids) -> pd.Index:
        return frame.index[(frame["day"] == day) & frame["station_id"].isin(station_ids)]

    def note(index, text: str) -> None:
        frame.loc[index, "changed_by"] = frame.loc[index, "changed_by"].map(lambda old: f"{old} · {text}" if old
                                                                            else text)

    for proposal in proposals:
        decision = decisions.get(proposal["proposal_id"])
        if not decision or decision["status"] not in ACTIVE:
            continue
        kind, day, advised = proposal["kind"], proposal["day"], proposal["station_ids"]
        if kind == "broadcast":
            for index in rows(day, advised):
                extra = max(0.0, frame.at[index, "risk_entries"] - frame.at[index, "normal"])
                out = follow * extra
                frame.at[index, "moved_out"] += out
                note([index], f"broadcast −{out:,.0f}")
                nearby = set(nearby_stations(frame.at[index, "station_id"])) - set(advised) - {closed}
                receivers = rows(day, nearby)
                if len(receivers):
                    weights = frame.loc[receivers, "normal"] / frame.loc[receivers, "normal"].sum()
                    for receiver, weight in weights.items():
                        frame.at[receiver, "moved_in"] += out * weight
                        note([receiver], f"+{out * weight:,.0f} from {frame.at[index, 'station']}")
        elif kind in ("staff", "extra_trains"):
            units = chosen_units(proposal, decision)
            index = rows(day, advised)
            frame.loc[index, "capacity_added"] += units * roles.PLANNING_RULES[kind]
            note(index, f"{units} {'trains' if kind == 'extra_trains' else 'agents'}")
        elif kind == "crowd_control":
            index = rows(day, advised)
            frame.loc[index, "capacity_added"] += CROWD_CONTROL_SHARE * frame.loc[index, "normal"]
            note(index, "crowd control")

    frame["entries_after"] = frame["risk_entries"] - frame["moved_out"] + frame["moved_in"]
    frame["capacity"] = frame["normal"] + frame["capacity_added"]
    frame["ratio_after"] = (frame["entries_after"] / frame["capacity"]).round(2)
    # Same rule as the agent: a station rated normal stays normal unless the decisions move a real share to it.
    quiet = (frame["level"] == "normal") & (frame["moved_in"] < roles.SIGNAL_EFFECT_MIN * frame["risk_entries"])
    frame["level_after"] = [("normal" if is_quiet else roles.severity(ratio))
                            for is_quiet, ratio in zip(quiet, frame["ratio_after"])]
    return frame


def preview(impact: pd.DataFrame, proposals: list[dict], decisions: dict, proposal: dict, option: dict | None,
            follow: float = FOLLOW_ADVICE, closed: str | None = None) -> list[dict]:
    """What approving `proposal` (with `option`) would change, on top of the decisions already taken."""
    now = apply(impact, proposals, decisions, follow, closed)
    trial = {**decisions, proposal["proposal_id"]: {"status": "approved", "option": option}}
    then = apply(impact, proposals, trial, follow, closed)
    changes = []
    for (_, before), (_, after) in zip(now.iterrows(), then.iterrows()):
        if abs(after["ratio_after"] - before["ratio_after"]) >= 0.01:
            changes.append({"station": before["station"], "day": before["day"],
                            "from_ratio": before["ratio_after"], "from_level": before["level_after"],
                            "to_ratio": after["ratio_after"], "to_level": after["level_after"]})
    return changes
