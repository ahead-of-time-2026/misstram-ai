"""Offline tests for the station name lookup used by forecast.disruption (agents send free-text names)."""
import pandas as pd

from forecast import disruption

STATIONS = [
    (71311, "République"),
    (73354, "République - Marx Dormoy"),
    (73658, "Michel-Ange - Molitor"),
    (71084, "Porte de Saint-Cloud"),
    (73749, "Saint-Cloud"),
    (70721, "Boulogne Pont de Saint-Cloud / Rhin et Danube"),
    (71517, "La Défense (Grande Arche)"),
    (72206, "Saint-Denis Université (Paris 8)"),
    (71264, "Gare d'Austerlitz"),
]


def test_normalize_name_drops_accents_case_and_city():
    assert disruption.normalize_name("République (Paris)") == "republique paris"
    assert disruption.normalize_name("République (Paris)", drop_parentheses=True) == "republique"
    assert disruption.normalize_name("Michel-Ange – Molitor") == "michel ange molitor"


def test_match_station_strips_parenthesised_city():
    assert disruption.match_station("République (Paris)", STATIONS) == 71311


def test_match_station_ignores_accents_and_case():
    assert disruption.match_station("REPUBLIQUE", STATIONS) == 71311
    assert disruption.match_station("gare d’austerlitz", STATIONS) == 71264
    assert disruption.match_station("michel ange molitor", STATIONS) == 73658


def test_match_station_prefers_exact_over_contained():
    assert disruption.match_station("Saint-Cloud", STATIONS) == 73749
    assert disruption.match_station("Porte de Saint-Cloud (Boulogne-Billancourt)", STATIONS) == 71084


def test_match_station_keeps_real_parentheses():
    assert disruption.match_station("La Défense (Grande Arche)", STATIONS) == 71517
    assert disruption.match_station("La Defense", STATIONS) == 71517
    assert disruption.match_station("Saint-Denis Université (Paris 8)", STATIONS) == 72206


def test_match_station_unknown_returns_none():
    assert disruption.match_station("Atlantis", STATIONS) is None
    assert disruption.match_station("(Paris)", STATIONS) is None


class _FakeClient:
    def query_df(self, sql, parameters=None):
        return pd.DataFrame(STATIONS, columns=["station_id", "name"])


def test_station_id_accepts_ids_names_and_whole_line():
    client = _FakeClient()
    assert disruption._station_id(client, 0) == 0
    assert disruption._station_id(client, "71084") == 71084
    assert disruption._station_id(client, "République (Paris)") == 71311
