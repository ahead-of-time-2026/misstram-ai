"""Journey candidates from the PRIM (IDFM) Navitia journey planner.

Each candidate keeps only its public-transport legs. Leg stops are mapped to our
`stations` ids: Navitia `stop_area:IDFM:<id>` equals the IDFM `id_zdc` used as `station_id`.
When a stop area is unknown we fall back to the nearest station within a few hundred
metres, and flag the leg so the match rate stays honest. If the call fails we replay
a real Navitia answer saved for the demo pair (Porte de Saint-Cloud -> Châtelet).
"""
import json
import math
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import httpx

from common import config
from common.tracing import span

NAVITIA_URL = "https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia/journeys"
MAX_NEAREST_M = 400
MODE_BY_PHYSICAL = {  # keys are the French names Navitia puts in display_informations
    "métro": "metro", "rer": "rer", "train": "train", "train de banlieue": "train",
    "tramway": "tram", "bus": "bus",
}


def _coords(place) -> tuple[float, float]:
    """Accepts a Point-like object or a dict with lat/lon."""
    if isinstance(place, dict):
        return float(place["lat"]), float(place["lon"])
    return float(place.lat), float(place.lon)


@lru_cache(maxsize=1)
def _stations() -> list[tuple[str, float, float]]:
    """All (station_id, lat, lon) rows; empty when ClickHouse is unreachable."""
    try:
        from common.clickhouse import query_df

        df = query_df("SELECT station_id, lat, lon FROM stations")
    except Exception:
        return []
    return [(str(r.station_id), float(r.lat), float(r.lon)) for r in df.itertuples()]


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    dy = (lat2 - lat1) * 111_320
    dx = (lon2 - lon1) * 111_320 * math.cos(math.radians(lat1))
    return math.hypot(dx, dy)


def map_stop_area(stop_area_id: str, lat: float, lon: float) -> tuple[str | None, str]:
    """Return (station_id, how) with how in exact | nearest | none."""
    stations = _stations()
    raw_id = stop_area_id.rsplit(":", 1)[-1]
    if any(sid == raw_id for sid, _, _ in stations):
        return raw_id, "exact"
    best = min(((_distance_m(lat, lon, slat, slon), sid) for sid, slat, slon in stations), default=None)
    if best and best[0] <= MAX_NEAREST_M:
        return best[1], "nearest"
    return None, "none"


def _stop_info(place: dict) -> tuple[str, str, float, float]:
    """(name, stop_area_id, lat, lon) of a Navitia stop_point place."""
    stop_point = place["stop_point"]
    area = stop_point.get("stop_area", {})
    coord = area.get("coord") or stop_point.get("coord") or {}
    name = area.get("name") or place["name"]
    return name, area.get("id", stop_point["id"]), float(coord.get("lat", 0)), float(coord.get("lon", 0))


def _leg(section: dict) -> dict:
    info = section["display_informations"]
    from_name, from_area, from_lat, from_lon = _stop_info(section["from"])
    to_name, to_area, to_lat, to_lon = _stop_info(section["to"])
    from_id, from_how = map_stop_area(from_area, from_lat, from_lon)
    to_id, to_how = map_stop_area(to_area, to_lat, to_lon)
    physical = info.get("physical_mode", "")
    return {
        "mode": MODE_BY_PHYSICAL.get(physical.lower(), physical.lower() or "transit"),
        "line": info.get("code", ""),
        "from": from_name, "to": to_name,
        "from_station_id": from_id, "to_station_id": to_id,
        "from_stop_area": from_area, "to_stop_area": to_area,
        "match": {"from": from_how, "to": to_how},
        "departure": section["departure_date_time"], "arrival": section["arrival_date_time"],
    }


def _summary(legs: list[dict]) -> str:
    if not legs:
        return "Walking"
    parts = [f"{leg['mode'].capitalize()} {leg['line']}".strip() for leg in legs]
    return " then ".join(parts)


def parse_journeys(payload: dict) -> list[dict]:
    """Turn a Navitia journeys response into our candidate dicts."""
    candidates = []
    for journey in payload.get("journeys", []):
        legs = [_leg(s) for s in journey["sections"] if s["type"] == "public_transport"]
        if not legs:
            continue  # walking only
        arrival = datetime.strptime(journey["arrival_date_time"], "%Y%m%dT%H%M%S")
        candidates.append({
            "summary": _summary(legs),
            "arrival_scheduled": arrival.strftime("%H:%M"),
            "departure_scheduled": datetime.strptime(journey["departure_date_time"], "%Y%m%dT%H%M%S").strftime("%H:%M"),
            "duration_s": journey["duration"],
            "transfers": journey["nb_transfers"],
            "source": "navitia",
            "legs": legs,
        })
    return candidates


def match_rate(candidates: list[dict]) -> dict:
    """Share of leg endpoints mapped to a station id (exact id, or nearest within 400 m)."""
    hows = [h for c in candidates for leg in c["legs"] for h in leg.get("match", {}).values()]
    total = len(hows) or 1
    return {"endpoints": len(hows), "exact": hows.count("exact") / total,
            "matched": (hows.count("exact") + hows.count("nearest")) / total}


FALLBACK_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "navitia_demo_journeys.json"


def _fallback(depart_at: datetime) -> list[dict]:
    """Demo pair only: a real Navitia answer for Porte de Saint-Cloud -> Châtelet at 22:50 (5 Dec 2026), replayed."""
    candidates = parse_journeys(json.loads(FALLBACK_FIXTURE.read_text()))[:3]
    for candidate in candidates:
        candidate["source"] = "fallback"
    return candidates


def candidate_itineraries(origin, destination, depart_at: datetime) -> list[dict]:
    """Returns up to 3 candidate itineraries with legs and station ids (PRIM Navitia)."""
    (olat, olon), (dlat, dlon) = _coords(origin), _coords(destination)
    params = {"from": f"{olon};{olat}", "to": f"{dlon};{dlat}",
              "datetime": depart_at.strftime("%Y%m%dT%H%M%S"), "count": 3}
    with span("sources.candidate_itineraries", input=params) as obs:
        try:
            response = httpx.get(NAVITIA_URL, params=params, headers={"apikey": config.PRIM_API_KEY}, timeout=15)
            response.raise_for_status()
            candidates = parse_journeys(response.json())[:3]
            if not candidates:
                raise ValueError("no journey returned")
        except Exception as error:
            candidates = _fallback(depart_at)
            if obs is not None:
                obs.update(level="WARNING", status_message=f"fallback: {error}")
        if obs is not None:
            obs.update(output={"count": len(candidates), "source": candidates[0]["source"],
                               "match": match_rate(candidates)})
    return candidates
