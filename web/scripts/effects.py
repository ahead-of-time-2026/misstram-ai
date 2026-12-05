"""What rain, heat and bank holidays did to each station, measured on the year of real data. Run after build_data.py.

    uv run --project ~/Projects/ahead-of-time-demo python app/scripts/effects.py

For each station and each factor: the median, over the days the factor happened, of entries divided by the median of
the same weekday. Weather is Paris's real daily weather (Open-Meteo archive). Fewer than 3 days: no effect is claimed.
"""

import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

APP = Path(__file__).resolve().parent.parent
RAW = Path.home() / "Projects" / "misstram" / "data" / "raw"
path = APP / "public" / "data" / "stations.json"
stations = json.loads(path.read_text())


def easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    return date(y, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)


holidays = set()
for y in (2025, 2026):
    e = easter(y)
    holidays |= {date(y, 1, 1), e + timedelta(1), date(y, 5, 1), date(y, 5, 8), e + timedelta(39), e + timedelta(50),
                 date(y, 7, 14), date(y, 8, 15), date(y, 11, 1), date(y, 11, 11), date(y, 12, 25)}
w = json.loads((RAW / "meteo-paris.json").read_text())["daily"]
meteo = pd.DataFrame({"jour": pd.to_datetime(w["time"]), "pluie": w["precipitation_sum"], "tmax": w["temperature_2m_max"]})

frames = []
for f in sorted(RAW.glob("validations-*.csv")):
    d = pd.read_csv(f, sep=";", encoding="utf-8-sig", dtype=str).rename(columns={"ida": "id_zdc"})
    d = d[["jour", "id_zdc", "nb_vald"]].dropna(subset=["id_zdc"])
    d["id_zdc"] = d.id_zdc.str.replace(r"\.0$", "", regex=True)
    d["nb_vald"] = pd.to_numeric(d.nb_vald, errors="coerce").fillna(2)
    frames.append(d)
v = pd.concat(frames)
v["jour"] = pd.to_datetime(v.jour)
daily = v.groupby(["id_zdc", "jour"]).nb_vald.sum().reset_index().merge(meteo, on="jour", how="left")
daily["dow"] = daily.jour.dt.dayofweek
daily["ferie"] = daily.jour.dt.date.isin(holidays)
# the usual level of a weekday, on ordinary days only, so that holidays do not lower it
plain = daily[~daily.ferie]
usual = plain.groupby(["id_zdc", "dow"]).nb_vald.median().rename("usual")
daily = daily.join(usual, on=["id_zdc", "dow"])
daily["ratio"] = daily.nb_vald / daily.usual
weekday = daily.dow < 5
masks = {
    "ferie": daily.ferie & weekday,  # a bank holiday on a weekday, compared with that weekday
    "pluie": (daily.pluie >= 5) & ~daily.ferie,
    "chaleur": (daily.tmax >= 30) & ~daily.ferie,
}
out = {}
for name, m in masks.items():
    g = daily[m & daily.ratio.notna()].groupby("id_zdc").ratio.agg(["median", "size"])
    out[name] = g
    print(f"{name}: {int(m.groupby(daily.jour).any().sum())} days, network median x{daily[m].ratio.median():.2f}")
for s in stations:
    s["effects"] = {}
    for name, g in out.items():
        if s["id"] in g.index and g.loc[s["id"], "size"] >= 3 and g.loc[s["id"], "median"] <= 1.8:  # above x1.8 it is a counting gap, not weather
            s["effects"][name] = {"ratio": round(float(g.loc[s["id"], "median"]), 3), "days": int(g.loc[s["id"], "size"])}
path.write_text(json.dumps(stations, ensure_ascii=False, separators=(",", ":")))
summary_path = APP / "public" / "data" / "summary.json"
summary = json.loads(summary_path.read_text())
summary["factors"] = {name: {"days": int(m.groupby(daily.jour).any().sum()), "network": round(float(daily[m].ratio.median()), 3)} for name, m in masks.items()}
summary["meteo_source"] = "Open-Meteo, archive quotidienne, Paris"
summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1))
