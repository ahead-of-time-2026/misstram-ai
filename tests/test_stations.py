"""ingest/stations.py: record building and name normalisation fallback."""
import pandas as pd

from ingest import stations


def test_name_key_strips_accents_case_punctuation():
    assert stations.name_key("Châtelet - Les Halles") == "chateletleshalles"
    assert stations.name_key("Saint-Lazare (M)") == "saintlazarem"


def _stations():
    return pd.DataFrame([
        {"station_id": 1, "name": "Châtelet", "lat": 48.0, "lon": 2.0, "lines": ["METRO 1"]},
        {"station_id": 2, "name": "Gare de Lyon", "lat": 48.1, "lon": 2.1, "lines": ["RER A"]},
        {"station_id": 3, "name": "Gare de Lyon Bercy", "lat": 48.2, "lon": 2.2, "lines": ["METRO 14"]},
    ])


def _unmatched(*pairs):
    return pd.DataFrame(pairs, columns=["station_id", "station_name"])


def test_fallback_exact_normalised_name():
    out = stations.name_fallback(_unmatched((900, " CHATELET ")), _stations())
    assert out["station_id"].tolist() == [900]
    assert out.loc[0, "name"] == "CHATELET"
    assert out.loc[0, "lat"] == 48.0 and out.loc[0, "lines"] == ["METRO 1"]
    assert list(out.columns) == list(_stations().columns)


def test_fallback_unique_containment():
    out = stations.name_fallback(_unmatched((901, "Châtelet Les Halles")), _stations())
    assert out["station_id"].tolist() == [901]
    assert out.loc[0, "lat"] == 48.0


def test_fallback_exact_beats_containment_and_ambiguous_skipped():
    exact = stations.name_fallback(_unmatched((902, "Gare de Lyon")), _stations())
    assert exact.loc[0, "lat"] == 48.1
    # contained in two station names -> ambiguous; too short; unknown
    out = stations.name_fallback(_unmatched((903, "Garedely"), (904, "Zz"), (905, "Atlantis")), _stations())
    assert out.empty
    assert list(out.columns) == list(_stations().columns)


def test_build_merges_records_per_zone():
    records = [
        {"id_ref_zdc": 10, "nom_zdc": "A", "geo_point_2d": {"lat": 48.0, "lon": 2.0}, "res_com": "METRO 9"},
        {"id_ref_zdc": 10, "nom_zdc": "A", "geo_point_2d": {"lat": 50.0, "lon": 4.0}, "res_com": "TRAIN L / RER A"},
        {"id_ref_zdc": None, "nom_zdc": "skip", "geo_point_2d": {"lat": 1, "lon": 1}},
        {"id_ref_zdc": 11, "nom_zdc": "B", "geo_point_2d": None},
    ]
    df = stations.build(records)
    assert len(df) == 1
    row = df.iloc[0]
    assert row.station_id == 10 and row.lat == 49.0 and row.lon == 3.0
    assert row.lines == ["METRO 9", "RER A", "TRAIN L"]
