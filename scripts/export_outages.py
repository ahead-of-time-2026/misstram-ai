"""Export precomputed line outage scenarios for the static operator page: web/public/data/outages.json.

The web app is deployed without a backend, so the jury's "trigger an outage" control reads this file. Every number
comes from ClickHouse: the Timestral hourly forecast of one stored run, redistributed by the parameterised views
of sql/004_redistribution.sql (rule-based scenario, not a Timestral forecast). Read-only: nothing is written.

The action plan is derived from those numbers by fixed rules (see RULES below), in the shape of the operator
proposals (web/mocks/proposals.json), so the page can show it next to or instead of the agents' proposals.

    uv run python -m scripts.export_outages
"""
import json
import math
from datetime import datetime, timezone
from pathlib import Path

from common import clickhouse
from forecast import disruption

RUN_ID = "d9e31ea3-5faf-42d0-b997-3446cdce979a"
DAY = "2025-03-16"
HOURS = list(range(17, 24))
RADIUS_M = disruption.RADIUS_M
# Lines with stations in the run. A line whose closure moves nothing in the run (all its stations are interchanges,
# or no other station of the run lies within 600 m) is skipped and reported on the console.
CANDIDATES = [
    {"line": "METRO 9"},
    {"line": "METRO 9", "from_station": "Michel-Ange - Molitor", "to_station": "Porte de Saint-Cloud"},
    {"line": "METRO 10"},
    {"line": "METRO 6"},
    {"line": "METRO 14"},
    {"line": "METRO 8"},
    {"line": "METRO 5"},
    {"line": "METRO 13"},
    {"line": "RER A"},
    {"line": "RER C"},
]
# Same thresholds as the map (web/DESIGN.md): above 1.6 x the no-outage median a station overflows, above 1.25 it fills.
REINFORCE_RATIO = 1.6
STAFF_RATIO = 1.25
# Passengers per metro train, the value the operator agent uses (agents/subagents.py, TRAIN_CAPACITY).
TRAIN_CAPACITY = 600
RULES = {
    "reference": "Ratios compare the evening after the outage with the same evening without it: "
                 "ratio_q50 = after q50 / before q50, ratio_q90 = after q90 / before q50.",
    "broadcast": "Always, on the cut line: announce the closed stations and the receiving stations. "
                 "q90 option: every station of the cut line and the receiving stations, 17:00 to midnight. "
                 "q50 option: the closed stations only, at their peak hour.",
    "extra_trains": f"Receiving station with ratio_q90 > {REINFORCE_RATIO}: extra trains on its other lines and staff. "
                    f"Trains = ceil(redirected travelers at the peak hour / {TRAIN_CAPACITY}).",
    "staff": f"Receiving station with {STAFF_RATIO} < ratio_q90 <= {REINFORCE_RATIO}: staff at the accesses.",
    "cap": f"max_redirected = redirected travelers a receiving station can take before its q90 exceeds {REINFORCE_RATIO} x "
           "its no-outage median, at most its redirected q90 (summed over receiving stations for the broadcast).",
}
OUT = Path(__file__).resolve().parent.parent / "web" / "public" / "data" / "outages.json"
WEB_STATIONS = OUT.parent / "stations.json"
NNBSP = " "  # thin non-breaking space, the French thousands separator


def fr(v) -> str:
    return f"{round(v):,}".replace(",", NNBSP)


def en(v) -> str:
    return f"{round(v):,}"


def line_name(label: str, lang: str) -> str:
    """'METRO 9' -> 'ligne 9' / 'line 9'; 'RER A' stays 'RER A'."""
    if label.startswith("METRO "):
        return ("ligne " if lang == "fr" else "line ") + label.split(" ", 1)[1]
    return label


def fr_the(label: str) -> str:
    """French article: 'la ligne 9', 'le RER A'."""
    return f"la {line_name(label, 'fr')}" if label.startswith("METRO ") else f"le {label}"


def fr_of(label: str) -> str:
    return f"de la {line_name(label, 'fr')}" if label.startswith("METRO ") else f"du {label}"


def fr_all(label: str) -> str:
    return f"toute la {line_name(label, 'fr')}" if label.startswith("METRO ") else f"tout le {label}"


def short(label: str) -> str:
    return label.split(" ", 1)[1] if " " in label else label


def names(items, lang):
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + (" et " if lang == "fr" else " and ") + items[-1]


def from_fr(items) -> str:
    """'de Jasmin', "d'Exelmans": French elision before a vowel."""
    text = names(items, "fr")
    return ("d'" if text[:1].upper() in "AEÉÈIÎOUY" else "de ") + text


def run_info(client) -> dict:
    df = client.query_df(
        "SELECT any(model_size) AS model_size, min(target_day) AS start, max(target_day) AS end, "
        "uniq(station_id) AS stations, max(created_at) AS created_at "
        "FROM forecasts WHERE run_id = {r:String} AND source = 'timestral'", parameters={"r": RUN_ID})
    row = df.iloc[0]
    event = client.query_df(
        "SELECT title, venue, start_ts, size, source FROM events_history WHERE toDate(start_ts) = {d:Date} "
        "ORDER BY size DESC LIMIT 1", parameters={"d": DAY})
    return {
        "model": f"Timestral-{row.model_size}",
        "forecast_start": str(row.start)[:10], "forecast_end": str(row.end)[:10],
        "stations_in_run": int(row.stations), "forecast_created_at": str(row.created_at),
        "event": None if event.empty else {
            "title": str(event.title.iloc[0]), "venue": str(event.venue.iloc[0]),
            "start": str(event.start_ts.iloc[0]), "attendance": int(event["size"].iloc[0]),
            "source": str(event.source.iloc[0])},
    }


def stations_meta(client) -> dict:
    df = client.query_df("SELECT station_id, name, lat, lon, lines FROM stations")
    return {int(r.station_id): {"name": r.name, "lat": float(r.lat), "lon": float(r.lon), "lines": list(r.lines)}
            for r in df.itertuples()}


def base_forecast(client) -> dict:
    """Latest Timestral hourly quantiles of the run, per (station, hour), same selection as the views."""
    df = client.query_df(
        "SELECT station_id, target_hour, q10, q50, q90 FROM forecasts "
        "WHERE run_id = {r:String} AND source = 'timestral' AND target_day = {d:Date} "
        "AND target_hour BETWEEN {h0:UInt8} AND {h1:UInt8} "
        "ORDER BY created_at DESC LIMIT 1 BY station_id, target_day, target_hour",
        parameters={"r": RUN_ID, "d": DAY, "h0": HOURS[0], "h1": HOURS[-1]})
    return {(int(r.station_id), int(r.target_hour)): (float(r.q10), float(r.q50), float(r.q90)) for r in df.itertuples()}


def web_index() -> dict:
    """Stations of the web map by id (the same IDFM ids as ClickHouse for most of them)."""
    return {s["id"]: s for s in json.loads(WEB_STATIONS.read_text())}


def web_id(index, station_id, meta) -> str | None:
    """The web map's station for a ClickHouse station: same id, else the nearest one within about 250 m."""
    def far(s):
        return math.hypot(s["lat"] - meta["lat"], (s["lon"] - meta["lon"]) * 0.66)
    same = index.get(str(station_id))
    if same and far(same) < 0.01:
        return same["id"]
    best = min(index.values(), key=far)
    return best["id"] if far(best) < 0.00225 else None


def series(base, station_id) -> dict:
    hours = [base.get((station_id, h), (0.0, 0.0, 0.0)) for h in HOURS]
    return {"q10": [q[0] for q in hours], "q50": [q[1] for q in hours], "q90": [q[2] for q in hours]}


def total(s: dict) -> dict:
    return {k: round(sum(v)) for k, v in s.items()}


def scenario(client, spec, base, meta, index) -> dict | None:
    params = disruption._params(client, RUN_ID, spec, RADIUS_M)
    where = " WHERE target_day = {d:Date} AND target_hour BETWEEN {h0:UInt8} AND {h1:UInt8}"
    extra = {"d": DAY, "h0": HOURS[0], "h1": HOURS[-1]}
    adjusted = client.query_df(disruption._call("redistribution_adjusted") + where, parameters={**params, **extra})
    flows = client.query_df(disruption._call("redistribution_flows") + where, parameters={**params, **extra})
    if adjusted.empty:
        return None

    after = {}
    for r in adjusted.itertuples():
        after[(int(r.station_id), int(r.target_hour))] = (float(r.q10), float(r.q50), float(r.q90))
    nearby = flows[flows["kind"] == "nearby"]
    closed_ids = sorted({int(s) for s in nearby["src"]})
    receiving_ids = sorted({int(s) for s in nearby["dst"]})
    interchange_ids = sorted({int(s) for s in flows.loc[flows["kind"] == "same_station", "src"]})
    sources = {dst: sorted({int(s) for s in grp["src"]}) for dst, grp in nearby.groupby("dst")}
    transfer = {int(src): sum(m[disruption.Q50] for m in grp["moved"])
                for src, grp in flows[flows["kind"] == "same_station"].groupby("src")}

    stations = []
    for role, ids in (("closed", closed_ids), ("receiving", receiving_ids), ("interchange", interchange_ids)):
        for sid in ids:
            m = meta[sid]
            before_h = series(base, sid)
            if role == "interchange":
                after_h = before_h
            else:
                hours = [after.get((sid, h), base.get((sid, h), (0.0, 0.0, 0.0))) for h in HOURS]
                after_h = {"q10": [q[0] for q in hours], "q50": [q[1] for q in hours], "q90": [q[2] for q in hours]}
            b, a = total(before_h), total(after_h)
            # Peak hour: most redirected travelers for a receiving station, most entries otherwise.
            key = ([x - y for x, y in zip(after_h["q90"], before_h["q90"])] if role == "receiving"
                   else before_h["q50"])
            peak = HOURS[max(range(len(HOURS)), key=lambda i: key[i])]
            row = {
                "station_id": sid, "web_id": web_id(index, sid, m), "name": m["name"], "role": role,
                "lat": m["lat"], "lon": m["lon"],
                "lines": [l for l in m["lines"] if l != params["line"]],
                "before": b, "after": a, "peak_hour": peak,
                "hourly": {"before": {k: [round(x) for x in v] for k, v in before_h.items()},
                           "after": {k: [round(x) for x in v] for k, v in after_h.items()}},
            }
            if role != "interchange" and b["q50"] > 0:
                row["ratio_q50"] = round(a["q50"] / b["q50"], 2)
                row["ratio_q90"] = round(a["q90"] / b["q50"], 2)
            if role == "receiving":
                i = HOURS.index(peak)
                row["redirected"] = {k: a[k] - b[k] for k in ("q10", "q50", "q90")}
                row["redirected_peak"] = {k: round(after_h[k][i] - before_h[k][i]) for k in ("q50", "q90")}
                row["from"] = [meta[s]["name"] for s in sources.get(sid, [])]
                headroom = max(0, round(REINFORCE_RATIO * b["q50"] - b["q90"]))
                row["cap"] = min(headroom, row["redirected"]["q90"])
            if role == "interchange":
                # The cut line's share of the station (1 / number of lines): these travelers change platform on site.
                row["transfer_q50"] = round(transfer.get(sid, 0.0))
            stations.append(row)

    label = params["line"]
    segment = None
    if params["from_station"]:
        segment = {"from": meta[params["from_station"]]["name"], "to": meta[params["to_station"]]["name"]}
    out = {
        "id": (short(label) + ("-" + str(params["from_station"]) + "-" + str(params["to_station"]) if segment else "")).lower(),
        "line": label, "short": short(label), "mode": label.split(" ")[0], "segment": segment,
        "stations": stations,
        "totals": {
            "closed_q50": sum(s["before"]["q50"] for s in stations if s["role"] == "closed"),
            "closed_q90": sum(s["before"]["q90"] for s in stations if s["role"] == "closed"),
            "redirected_q50": sum(s["redirected"]["q50"] for s in stations if s["role"] == "receiving"),
            "redirected_q90": sum(s["redirected"]["q90"] for s in stations if s["role"] == "receiving"),
        },
    }
    out["plan"] = action_plan(out)
    return out


def proposal(sc, key, kind, station, texts, options, recommended, cap) -> dict:
    """One proposal in the shape of web/mocks/proposals.json, French first, English under `en`."""
    return {
        "proposal_id": f"outage-{sc['id']}-{key}", "run_id": RUN_ID, "kind": kind,
        "title": texts["fr"]["title"], "details": texts["fr"]["details"],
        "forecast": {"station": station["name"], "ratio_q50": station.get("ratio_q50", 0),
                     "ratio_q90": station.get("ratio_q90", 0)},
        "options": [{"cover": c, "action": texts["fr"][c], "expected_entries": e} for c, e in options],
        "recommended": recommended, "max_redirected": cap, "risk": texts["fr"]["risk"], "status": "pending",
        "en": {"title": texts["en"]["title"], "details": texts["en"]["details"], "risk": texts["en"]["risk"],
               "options": {c: texts["en"][c] for c, _ in options}},
    }


def action_plan(sc) -> list:
    closed = [s for s in sc["stations"] if s["role"] == "closed"]
    receiving = sorted((s for s in sc["stations"] if s["role"] == "receiving"),
                       key=lambda s: s.get("ratio_q90", 0), reverse=True)
    label, plan = sc["line"], []
    where = {lang: (fr_of(label) if lang == "fr" else line_name(label, lang)) + (
        (f" entre {sc['segment']['from']} et {sc['segment']['to']}" if lang == "fr"
         else f" between {sc['segment']['from']} and {sc['segment']['to']}") if sc["segment"] else "")
        for lang in ("fr", "en")}
    cap_total = sum(s["cap"] for s in receiving)
    if closed:
        peak = max(closed, key=lambda s: s["before"]["q50"])["peak_hour"]
        alt = {lang: names([f"{s['name']} ({', '.join(line_name(l, lang) for l in s['lines'][:2])})" for s in receiving[:4]], lang)
               for lang in ("fr", "en")}
        top = receiving[0] if receiving else closed[0]
        t = sc["totals"]
        plan.append(proposal(sc, "broadcast", "broadcast", top, {
            "fr": {"title": f"Annoncer la coupure {where['fr']}",
                   "details": f"{'Gares fermées' if len(closed) > 1 else 'Gare fermée'} : {names([s['name'] for s in closed], 'fr')}. Report vers {alt['fr']}, de 17 h à minuit.",
                   "q90": f"Annonces en gare, à bord et dans l'application sur {fr_all(label)} et aux gares de report, de 17 h à minuit",
                   "q50": (f"Annonces dans les gares fermées seulement, autour du pic de {peak} h" if len(closed) > 1
                           else f"Annonces dans la gare fermée seulement, autour du pic de {peak} h"),
                   "risk": f"Les gares de report reçoivent jusqu'à {fr(t['redirected_q90'])} voyageurs (q90). "
                           f"Au-delà de {fr(cap_total)}, elles dépassent 1,6 fois leur soirée sans panne : orienter le reste vers d'autres itinéraires."},
            "en": {"title": f"Announce the closure of {where['en']}",
                   "details": f"Closed {'stations' if len(closed) > 1 else 'station'}: {names([s['name'] for s in closed], 'en')}. Redirect to {alt['en']}, 17:00 to midnight.",
                   "q90": f"Announcements in stations, on board and in the app along {line_name(label, 'en')} and at the receiving stations, 17:00 to midnight",
                   "q50": f"Announcements at the closed stations only, around the {peak}:00 peak",
                   "risk": f"Receiving stations take up to {en(t['redirected_q90'])} travelers (q90). "
                           f"Beyond {en(cap_total)}, they exceed 1.6 times their evening without the outage: steer the rest to other routes."},
        }, [("q90", t["closed_q90"]), ("q50", t["closed_q50"])], "q90", cap_total))
    for s in receiving:
        r90 = s.get("ratio_q90", 0)
        if r90 <= STAFF_RATIO:
            continue
        rail = [l for l in s["lines"] if not l.startswith(("TER", "TRAIN"))][:2] or s["lines"][:1]
        lines = {"fr": names([fr_the(l) for l in rail], "fr"), "en": names([line_name(l, "en") for l in rail], "en")}
        src = {"fr": from_fr(s["from"]), "en": "from " + names(s["from"], "en")}
        red, h = s["redirected"], s["peak_hour"]
        ratio_fr = f"{r90:.1f}".replace(".", ",")
        if r90 > REINFORCE_RATIO:
            n90 = max(1, math.ceil(s["redirected_peak"]["q90"] / TRAIN_CAPACITY))
            n50 = max(1, math.ceil(s["redirected_peak"]["q50"] / TRAIN_CAPACITY))
            plan.append(proposal(sc, f"trains-{s['station_id']}", "extra_trains", s, {
                "fr": {"title": f"Renfort à {s['name']}",
                       "details": f"{fr(red['q50'])} voyageurs redirigés (médian), jusqu'à {fr(red['q90'])} (q90), venus {src['fr']}. Pic à {h} h.",
                       "q90": f"{n90} rame{'s' if n90 > 1 else ''} en renfort sur {lines['fr']} autour de {h} h, et agents en gare de 17 h à minuit",
                       "q50": f"{n50} rame{'s' if n50 > 1 else ''} en renfort sur {lines['fr']} autour de {h} h",
                       "risk": f"Sans renfort, {s['name']} atteint {ratio_fr} fois sa soirée sans panne (q90)."},
                "en": {"title": f"Reinforce {s['name']}",
                       "details": f"{en(red['q50'])} redirected travelers (median), up to {en(red['q90'])} (q90), {src['en']}. Peak at {h}:00.",
                       "q90": f"{n90} extra train{'s' if n90 > 1 else ''} on {lines['en']} around {h}:00, and station staff 17:00 to midnight",
                       "q50": f"{n50} extra train{'s' if n50 > 1 else ''} on {lines['en']} around {h}:00",
                       "risk": f"Without reinforcement, {s['name']} reaches {r90:.1f} times its evening without the outage (q90)."},
            }, [("q90", s["after"]["q90"]), ("q50", s["after"]["q50"])], "q90", s["cap"]))
        else:
            plan.append(proposal(sc, f"staff-{s['station_id']}", "staff", s, {
                "fr": {"title": f"Agents en gare à {s['name']}",
                       "details": f"{fr(red['q50'])} voyageurs redirigés (médian), jusqu'à {fr(red['q90'])} (q90), venus {src['fr']}.",
                       "q90": "Agents aux accès et sur les quais de 17 h à minuit",
                       "q50": f"Agents aux accès autour du pic de {h} h",
                       "risk": f"{s['name']} atteint {ratio_fr} fois sa soirée sans panne (q90)."},
                "en": {"title": f"Staff at {s['name']}",
                       "details": f"{en(red['q50'])} redirected travelers (median), up to {en(red['q90'])} (q90), {src['en']}.",
                       "q90": "Staff at the accesses and on the platforms, 17:00 to midnight",
                       "q50": f"Staff at the accesses around the {h}:00 peak",
                       "risk": f"{s['name']} reaches {r90:.1f} times its evening without the outage (q90)."},
            }, [("q90", s["after"]["q90"]), ("q50", s["after"]["q50"])], "q50", s["cap"]))
    return plan


def main() -> None:
    client = clickhouse.get_client()
    info = run_info(client)
    base, meta, index = base_forecast(client), stations_meta(client), web_index()
    scenarios = []
    for spec in CANDIDATES:
        sc = scenario(client, spec, base, meta, index)
        if sc is None or not any(s["role"] == "closed" for s in sc["stations"]):
            print(f"skipped {spec}: the closure moves no traveler in this run")
            continue
        scenarios.append(sc)
        t = sc["totals"]
        print(f"{sc['id']:>16}  closed {sum(s['role'] == 'closed' for s in sc['stations'])}  "
              f"receiving {sum(s['role'] == 'receiving' for s in sc['stations'])}  "
              f"redirected q50 {t['redirected_q50']}  q90 {t['redirected_q90']}  proposals {len(sc['plan'])}")
    payload = {
        "provenance": {
            "run_id": RUN_ID, **info, "date": DAY, "hours": [HOURS[0], HOURS[-1]], "radius_m": RADIUS_M,
            "method": "rule-based redistribution of Timestral volume within 600 m",
            "sql": "sql/004_redistribution.sql (views redistribution_flows, redistribution_adjusted)",
            "script": "scripts/export_outages.py",
            "totals": "evening sums of the hourly quantiles, 17:00 to 23:59, added level by level",
            "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        },
        "rules": RULES,
        "scenarios": scenarios,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB, {len(scenarios)} scenarios)")


if __name__ == "__main__":
    main()
