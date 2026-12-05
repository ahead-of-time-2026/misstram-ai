"""Offline tests for the live sources: parsing of Navitia payloads and the demo fallback."""
from datetime import datetime

import httpx

from sources import disruptions, itineraries


def _place(name, area_id, lat=48.85, lon=2.35):
    area = {"id": area_id, "name": name, "coord": {"lat": str(lat), "lon": str(lon)}}
    return {"name": name, "embedded_type": "stop_point", "stop_point": {"id": "sp", "stop_area": area}}


def _section(code, a, b):
    return {"type": "public_transport", "display_informations": {"code": code, "physical_mode": "Métro"},
            "from": _place(*a), "to": _place(*b),
            "departure_date_time": "20261205T225500", "arrival_date_time": "20261205T231400"}


def test_parse_journeys_maps_station_ids(monkeypatch):
    monkeypatch.setattr(itineraries, "_stations", lambda: [("71084", 48.85, 2.35)])
    payload = {"journeys": [
        {"arrival_date_time": "20261205T232800", "departure_date_time": "20261205T225000", "duration": 100,
         "nb_transfers": 0, "sections": [{"type": "street_network"},
                                         _section("9", ("A", "stop_area:IDFM:71084"), ("B", "stop_area:IDFM:99999"))]},
        {"arrival_date_time": "20261205T233000", "departure_date_time": "20261205T225000", "duration": 100,
         "nb_transfers": 0, "sections": [{"type": "street_network"}]}]}
    candidates = itineraries.parse_journeys(payload)
    assert len(candidates) == 1  # the walking-only journey is dropped
    leg = candidates[0]["legs"][0]
    assert (leg["mode"], leg["line"], leg["from_station_id"]) == ("metro", "9", "71084")
    assert candidates[0]["arrival_scheduled"] == "23:28"
    assert leg["match"] == {"from": "exact", "to": "nearest"}


def test_fallback_when_call_fails(monkeypatch):
    def boom(*args, **kwargs):
        raise httpx.ConnectError("down")

    monkeypatch.setattr(itineraries.httpx, "get", boom)
    result = itineraries.candidate_itineraries({"lat": 48.83, "lon": 2.25}, {"lat": 48.85, "lon": 2.34},
                                               datetime(2026, 12, 5, 22, 50))
    assert len(result) == 3 and all(c["source"] == "fallback" for c in result)
    assert all(leg["from_station_id"] for c in result for leg in c["legs"])


def _impact(effect, begin, end, obj, tags=("Actualité",), title="Métro 13 : test"):
    return {"application_periods": [{"begin": begin, "end": end}], "tags": list(tags),
            "severity": {"effect": effect}, "impacted_objects": [obj],
            "messages": [{"text": title, "channel": {"types": ["title"]}}]}


def test_parse_line_reports():
    line = {"pt_object": {"embedded_type": "line", "name": "M13", "line": {"code": "13"}},
            "impacted_section": {"from": {"stop_area": {"id": "stop_area:IDFM:1", "name": "Chatillon"}},
                                 "to": {"stop_area": {"id": "stop_area:IDFM:2", "name": "Saint-Lazare"}}}}
    stop = {"pt_object": {"embedded_type": "stop_point", "name": "Saint-Michel (Paris)", "stop_point": {}}}
    payload = {"disruptions": [
        _impact("NO_SERVICE", "20261205T100000", "20261205T230000", line),
        _impact("NO_SERVICE", "20261205T100000", "20261205T230000", stop, title="Métro 4 : travaux"),
        _impact("SIGNIFICANT_DELAYS", "20261205T100000", "20261205T230000", line, tags=("Ascenseur",)),
        _impact("NO_SERVICE", "20261101T100000", "20261102T230000", line)]}
    rows = disruptions.parse_line_reports(payload, datetime(2026, 12, 5, 15, 0))
    assert [(r["line"], r["from_station"], r["severity"]) for r in rows] == [
        ("13", "Chatillon", "no_service"), ("4", "Saint-Michel (Paris)", "no_service")]
    assert rows[0]["from_station_id"] == "1" and rows[0]["source"] == "prim"
