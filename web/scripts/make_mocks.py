"""web/mocks/*.json in the exact shapes of docs/contracts.md, filled with real numbers, for the demo scenario:
a Saturday evening, a concert ending at Accor Arena at 22:45, line 13 disrupted.

    python3 web/scripts/make_mocks.py

Daily forecasts are Timestral's (public/data/stations.json); the hour is placed with IDFM's official hourly profile
for Saturdays (SAHV) at that station; the event effect is the one measured on the station's exceptional days.
Arrival times are an example the itineraries tool will replace.
"""

import csv
import json
import math
import uuid
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent
RAW = Path.home() / "Projects" / "misstram" / "data" / "raw"
stations = json.loads((WEB / "public" / "data" / "stations.json").read_text())
summary = json.loads((WEB / "public" / "data" / "summary.json").read_text())
DAY = next(i for i, d in enumerate(summary["forecast_dates"]) if __import__("datetime").date.fromisoformat(d).weekday() == 5)
DATE, HOUR = summary["forecast_dates"][DAY], "22H-23H"
AT = f"{DATE}T22:45"
VENUE = next(v for v in summary["venues"] if v["id"] == "bercy")
OUT = WEB / "mocks-donnees-reelles"  # web/mocks belongs to the team (docs/contracts.md); ours are built from real data
OUT.mkdir(exist_ok=True)

share = {}
with open(RAW / "profils-t2.csv", encoding="utf-8-sig") as f:
    for r in csv.DictReader(f, delimiter=";"):
        if r["cat_jour"] == "SAHV" and r["trnc_horr_60"] == HOUR and r["id_zdc"]:
            z = r["id_zdc"].removesuffix(".0")
            share[z] = share.get(z, 0) + float(r["pourcentage_validations"] or 0) / 100


def metres(a, b):
    k = math.pi / 180
    x = (b["lon"] - a["lon"]) * k * math.cos((a["lat"] + b["lat"]) / 2 * k)
    return math.hypot(x, (b["lat"] - a["lat"]) * k) * 6371000


def usual(s):
    dates = summary["history_dates"]
    import datetime as dt
    dow = dt.date.fromisoformat(DATE).weekday()
    same = sorted(v for v, d in zip(s["history"], dates) if v is not None and dt.date.fromisoformat(d).weekday() == dow)
    return same[len(same) // 2] if same else s["normal"]


crowd = []
for s in stations:
    near = metres(s, VENUE) <= 1500
    boost = s["peak"]["ratio"] if near and s["peak"]["days"] >= 3 else 1.0
    on13 = any(l["short"] == "13" for l in s["lines"])
    widen = 1.15 if on13 else 1.0  # a disrupted line's stations: the range is widened, the load moves elsewhere
    u, h = usual(s), share.get(s["id"], 0.05)
    q = {k: s["forecast"][k][DAY] * boost for k in ("q10", "q50", "q90")}
    drivers = []
    if near and boost > 1:
        drivers.append(f"Concert ending at Accor Arena at 22:45 (x{boost:.2f}, measured on {s['peak']['days']} past exceptional days)")
    if on13:
        drivers.append("Line 13 disruption: load redistributed to lines within 600 m, range widened")
    crowd.append({
        "station_id": s["id"], "name": s["name"], "lat": s["lat"], "lon": s["lon"],
        "ratio_to_normal": {"q10": round(q["q10"] / u / widen, 2), "q50": round(q["q50"] / u, 2), "q90": round(q["q90"] / u * widen, 2)},
        "entries_hour": {k: int(round(v * h)) for k, v in q.items()},
        "drivers": drivers,
    })
(OUT / "stations_crowd.json").write_text(json.dumps(crowd, ensure_ascii=False, indent=1))

by = {c["name"].lower(): c for c in crowd}
r = lambda n: by.get(n.lower(), {"ratio_to_normal": {"q90": 1.0}})["ratio_to_normal"]["q90"]  # noqa: E731
r50 = lambda n: by.get(n.lower(), {"ratio_to_normal": {"q50": 1.0}})["ratio_to_normal"]["q50"]  # noqa: E731
run = str(uuid.uuid4())
route = {"run_id": run, "itineraries": [
    {"rank": 1, "summary": "Ligne 6 puis RER A", "arrival_scheduled": "23:21", "crowd_score": {"q50": round(r50("Nation"), 2), "q90": round(max(r("Nation"), r("Chatelet-Les Halles")), 2)},
     "legs": [{"mode": "metro", "line": "6", "from": "Bercy", "to": "Nation", "crowd_ratio_q90": r("Nation")},
              {"mode": "rer", "line": "A", "from": "Nation", "to": "Chatelet-Les Halles", "crowd_ratio_q90": r("Chatelet-Les Halles")}],
     "explanation": f"Évite la ligne 14 : sortie du concert à Bercy, jusqu'à {r('Bercy'):.1f} fois l'affluence habituelle."},
    {"rank": 2, "summary": "À pied jusqu'à Gare de Lyon, puis ligne 1", "arrival_scheduled": "23:19", "crowd_score": {"q50": round(r50("Gare De Lyon"), 2), "q90": round(r("Gare De Lyon"), 2)},
     "legs": [{"mode": "walk", "line": None, "from": "Bercy", "to": "Gare De Lyon", "crowd_ratio_q90": None},
              {"mode": "metro", "line": "1", "from": "Gare De Lyon", "to": "Chatelet", "crowd_ratio_q90": r("Gare De Lyon")}],
     "explanation": "Plus rapide en moyenne, mais Gare de Lyon est chargée après le concert."},
    {"rank": 3, "summary": "Ligne 14 directe", "arrival_scheduled": "23:12", "crowd_score": {"q50": round(r50("Bercy"), 2), "q90": round(r("Bercy"), 2)},
     "legs": [{"mode": "metro", "line": "14", "from": "Bercy", "to": "Chatelet", "crowd_ratio_q90": r("Bercy")}],
     "explanation": "La plus rapide à vide ; la sortie du concert rend l'attente longue et incertaine."},
], "uncertain": False, "question": None}
(OUT / "route.json").write_text(json.dumps(route, ensure_ascii=False, indent=1))

bercy = by["bercy"]
proposals = [
    {"proposal_id": str(uuid.uuid4()), "run_id": run, "kind": "broadcast", "title": "Advise line 6 for the concert exit at Bercy",
     "details": "Screens at Bercy, Gare de Lyon, Cour Saint-Émilion + app, 22:30–23:30",
     "forecast": {"station": "Bercy", "ratio_q50": bercy["ratio_to_normal"]["q50"], "ratio_q90": bercy["ratio_to_normal"]["q90"]},
     "options": [{"cover": "q90", "action": "Screens and app at Bercy, Gare de Lyon, Cour Saint-Émilion, 22:30-23:30", "expected_entries": bercy["entries_hour"]["q90"]},
                 {"cover": "q50", "action": "Screens at Bercy only, 22:45-23:15", "expected_entries": bercy["entries_hour"]["q50"]}],
     "recommended": "q90", "max_redirected": 1500, "risk": "Line 6 saturates above ~1,500 redirected travelers", "status": "pending"},
    {"proposal_id": str(uuid.uuid4()), "run_id": run, "kind": "extra_trains", "title": "Request extra trains on line 14, 22:45–23:15",
     "details": "Two extra trains southbound from Saint-Lazare to Olympiades",
     "forecast": {"station": "Bercy", "ratio_q50": bercy["ratio_to_normal"]["q50"], "ratio_q90": bercy["ratio_to_normal"]["q90"]},
     "options": [{"cover": "q90", "action": "2 extra trains on line 14, 22:45-23:15", "expected_entries": bercy["entries_hour"]["q90"]},
                 {"cover": "q50", "action": "1 extra train on line 14, 22:50-23:10", "expected_entries": bercy["entries_hour"]["q50"]}],
     "recommended": "q90", "max_redirected": None, "risk": "Needs a driver on standby; no effect if line 14 is disrupted", "status": "pending"},
    {"proposal_id": str(uuid.uuid4()), "run_id": run, "kind": "staff", "title": "Station staff at Bercy and Gare de Lyon exits",
     "details": "Four agents to split the flows between line 6, line 14 and RER A",
     "forecast": {"station": "Gare De Lyon", "ratio_q50": by["gare de lyon"]["ratio_to_normal"]["q50"], "ratio_q90": by["gare de lyon"]["ratio_to_normal"]["q90"]},
     "options": [{"cover": "q90", "action": "6 agents at Bercy and Gare de Lyon exits, 22:30-23:30", "expected_entries": by["gare de lyon"]["entries_hour"]["q90"]},
                 {"cover": "q50", "action": "4 agents at Bercy exits, 22:40-23:20", "expected_entries": by["gare de lyon"]["entries_hour"]["q50"]}],
     "recommended": "q50", "max_redirected": None, "risk": "Staff taken from other stations for one hour", "status": "pending"},
]
(OUT / "proposals.json").write_text(json.dumps(proposals, ensure_ascii=False, indent=1))
run_doc = {"run_id": run, "trigger": "Concert à l'Accor Arena ce soir, ligne 13 interrompue (injectée)",
           "plan": [{"step": 1, "agent": "context", "goal": "Événements, météo et calendrier de ce soir"},
                    {"step": 2, "agent": "forecast", "goal": "Entrées des gares à moins de 1,5 km de l'Accor Arena"},
                    {"step": 3, "agent": "disruption", "goal": "Reporter la charge de la ligne 13 sur les lignes à moins de 600 m"},
                    {"step": 4, "agent": "critic", "goal": "Écarter les fourchettes trop larges, vérifier qu'aucune ligne interrompue n'est conseillée"},
                    {"step": 5, "agent": "drafter", "goal": "Écrire la réponse au voyageur et les propositions à l'opérateur"}],
           "steps": [{"agent": "forecast", "tool": "forecast_station_days", "args": {"stations": [bercy["station_id"]], "model": "Timestral-123M"},
                      "sql": "SELECT station_id, day, sum(entries) FROM ridership_daily WHERE station_id IN (...) GROUP BY station_id, day",
                      "timestral_call": "forecaster.forecast(context, prediction_length=14)", "duration_ms": None}],
           "cost_eur": None, "latency_ms": None, "langfuse_trace_url": None}
(OUT / "run.json").write_text(json.dumps(run_doc, ensure_ascii=False, indent=1))
print(f"{len(crowd)} stations at {AT} | Bercy {bercy['ratio_to_normal']} {bercy['entries_hour']} | {len(proposals)} proposals")
