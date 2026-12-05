"""ingest/files.py parsing quirks and ridership id dropping."""
from datetime import date

import pandas as pd
import pytest

from ingest import files, ridership

HEADER = ["JOUR", "ID_ZDC", "CODE_STIF_RES", "CODE_STIF_ARRET", "LIBELLE_ARRET", "CATEGORIE_TITRE", "NB_VALD"]


def _write(path, rows, sep=";", encoding="utf-8", header=HEADER):
    lines = [sep.join(header)] + [sep.join(r) for r in rows]
    path.write_bytes(("\n".join(lines) + "\n").encode(encoding))
    return path


ROW = ["01/02/2023", "71379", "110", "4001", "Châtelet", "NAVIGO", "1 020"]


@pytest.mark.parametrize("sep", [";", "\t"])
def test_read_table_separator_detected_from_header(tmp_path, sep):
    df = files.read_table(_write(tmp_path / "f.txt", [ROW], sep=sep))
    assert list(df.columns)[:2] == ["jour", "id_zdc"]
    assert df.loc[0, "nb_vald"] == "1 020"


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "latin-1"])
def test_read_table_encodings(tmp_path, encoding):
    df = files.read_table(_write(tmp_path / "f.csv", [ROW], encoding=encoding))
    assert df.loc[0, "libelle_arret"] == "Châtelet"


def test_read_table_headers_lowercased_and_stripped(tmp_path):
    df = files.read_table(_write(tmp_path / "f.csv", [["a", "b"]], header=[" Jour ", "LDA"]))
    assert list(df.columns) == ["jour", "lda"]


def test_read_table_keeps_strings_and_empty_cells(tmp_path):
    df = files.read_table(_write(tmp_path / "f.csv", [["x", ""]], header=["A", "B"]))
    assert df.loc[0, "b"] == ""  # not NaN


def test_first_column_picks_first_present_and_raises():
    df = pd.DataFrame(columns=["lda", "ida"])
    assert files.first_column(df, ["id_zdc", "ida", "lda"]) == "ida"
    with pytest.raises(KeyError):
        files.first_column(df, ["id_zdc"])


def test_to_station_id():
    out = files.to_station_id(pd.Series(["71379.0", "71379", " 71379 ", "abc", "", "-5"]))
    assert out.tolist()[:3] == [71379, 71379, 71379]
    assert out.isna().tolist()[3:5] == [True, True]
    assert out.iloc[5] == -5


def test_to_date_formats():
    s = pd.Series(["2023-02-01", "2023-02-01 00:00:00", "01/02/2023", "01/02/23", "garbage", ""])
    out = files.to_date(s).tolist()
    assert out[:4] == [date(2023, 2, 1)] * 4
    assert pd.isna(out[4]) and pd.isna(out[5])


def test_quarter_from_name():
    assert files.quarter_from_name("2025_T3_PROFIL_FER.xlsx") == "2025Q3"
    assert files.quarter_from_name("other.csv") is None


class FakeClient:
    def __init__(self):
        self.commands = []

    def command(self, sql, parameters=None):
        self.commands.append((sql, parameters))


def test_load_file_drops_placeholder_and_non_positive_ids(tmp_path, monkeypatch):
    rows = [
        ["01/02/2023", "71379", "110", "4001", "Châtelet", "NAVIGO", "10"],
        ["01/02/2023", "999999", "110", "4002", "Inconnu", "NAVIGO", "5"],
        ["01/02/2023", "0", "110", "4003", "Zero", "NAVIGO", "5"],
        ["01/02/2023", "-3", "110", "4004", "Neg", "NAVIGO", "5"],
        ["01/02/2023", "abc", "110", "4005", "Bad", "NAVIGO", "5"],
        ["not a date", "71380", "110", "4006", "BadDay", "NAVIGO", "5"],
        ["02/02/2023", "71380.0", "110", "4007", " Opéra ", "NAVIGO", "251.0"],
    ]
    path = _write(tmp_path / "2023_NB_FER.txt", rows)
    inserted = {}
    client = FakeClient()
    monkeypatch.setattr(ridership, "get_client", lambda: client)
    monkeypatch.setattr(ridership, "insert_chunks", lambda t, df: inserted.update(t=t, df=df) or len(df))
    assert ridership.load_file(path) == 2
    df = inserted["df"]
    assert inserted["t"] == "ridership_raw"
    assert df["station_id"].tolist() == [71379, 71380]
    assert df["station_name"].tolist() == ["Châtelet", "Opéra"]  # stripped
    assert df["nb_vald"].tolist() == ["10", "251.0"]  # raw value kept
    assert df["source_file"].unique().tolist() == ["2023_NB_FER.txt"]
    # re-runnable: previous rows of the same file are deleted first
    assert "DELETE WHERE source_file" in client.commands[0][0]
    assert client.commands[0][1] == {"f": "2023_NB_FER.txt"}


def test_load_file_old_key_column(tmp_path, monkeypatch):
    header = ["JOUR", "LDA", "CODE_STIF_RES", "CODE_STIF_ARRET", "LIBELLE_ARRET", "CATEGORIE_TITRE", "NB_VALD"]
    path = _write(tmp_path / "x_NB_FER.txt", [["2022-03-01", "123", "1", "2", "A", "T", "3"]], header=header)
    got = {}
    monkeypatch.setattr(ridership, "get_client", lambda: FakeClient())
    monkeypatch.setattr(ridership, "insert_chunks", lambda t, df: got.update(df=df) or len(df))
    ridership.load_file(path)
    assert got["df"]["station_id"].tolist() == [123]


def _raw(client, rows):
    for r in rows:
        client.command(
            "INSERT INTO ridership_raw VALUES ({d:Date},{s:UInt32},{n:String},{r:String},{a:String},{c:String},{v:String},'f')",
            dict(zip("dsnrac", r[:6]), v=r[6]))


def test_aggregate_sql_number_formats_on_chdb(ch):
    """The real AGGREGATE_SQL: thousand separators, '.0' suffix, masked values."""
    nbsp, nnbsp = " ", " "
    rows = [
        ("2023-02-01", 1, "Gare", "R", "a1", "NAVIGO", "1 020"),
        ("2023-02-01", 1, "Gare", "R", "a1", "AMETHYSTE", f"1{nbsp}020"),
        ("2023-02-01", 1, "Gare", "R", "a2", "NAVIGO", f"2{nnbsp}500"),
        ("2023-02-01", 1, "Gare", "R", "a2", "TST", "251.0"),
        ("2023-02-01", 1, "Gare", "R", "a2", "FGT", "Moins de 5"),
        ("2023-02-01", 1, "Gare", "R", "a3", "FGT", "?"),
    ]
    _raw(ch, rows)
    ch.command(ridership.AGGREGATE_SQL)
    out = ch.rows("SELECT station_id, entries, masked_rows FROM ridership_daily")
    assert out == [(1, 1020 + 1020 + 2500 + 251, 2)]


def test_aggregate_sql_stop_keeps_newest_station_id(ch):
    _raw(ch, [("2022-01-01", 73652, "Bercy", "R", "a", "N", "10"),
              ("2023-01-01", 71607, "Bercy", "R", "a", "N", "20")])
    ch.command(ridership.AGGREGATE_SQL)
    assert ch.rows("SELECT station_id, day, entries FROM ridership_daily ORDER BY day") == [
        (71607, date(2022, 1, 1), 10), (71607, date(2023, 1, 1), 20)]
