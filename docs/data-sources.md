# Data sources (checked live on 5 Dec 2026)

## ✅ IDFM ridership — rail network (metro, RER, Transilien), our main series
Portal: https://data.iledefrance-mobilites.fr (Opendatasoft, API v2.1, no key needed).

**Daily entries per station** (validations = entries only, not exits, not on-board load):
- Quarterly datasets via API, latest = Q2 2026 (2026-04-01 → 2026-06-30), ~460k rows per quarter, **767 stations**:
  - `validations-reseau-ferre-nombre-validations-par-jour-2eme-trimestre` (Q2 2026)
  - `validations-reseau-ferre-nombre-validations-par-jour-1er-trimestre` (Q1 2026)
  - `...-4eme-trimestre` (Q4 2025), `...-3eme-trimestre` (Q3 2025)
- Fields: `jour, code_stif_trns, code_stif_res, code_stif_arret, id_zdc (or ida), libelle_arret, categorie_titre, nb_vald`
  → sum `nb_vald` over `categorie_titre` to get total entries per station per day.
- **History 2015–2025**: dataset `histo-validations-reseau-ferre`, one zip per year
  (`data-rf-2015.zip` … `data-rf-2025.zip`). List file URLs with:
  `curl "https://data.iledefrance-mobilites.fr/api/explore/v2.1/catalog/datasets/histo-validations-reseau-ferre/records?limit=20"`
- Export a quarter as CSV:
  `https://data.iledefrance-mobilites.fr/api/explore/v2.1/catalog/datasets/<dataset_id>/exports/csv`
- Updated end of February and end of August. Documentation PDF:
  https://eu.ftp.opendatasoft.com/stif/Validations/Donnees_de_validation.pdf
- Exclude or flag 2020–2021 (Covid) when backtesting.

**Hourly profiles — NOT per date**:
- `validations-reseau-ferre-profils-horaires-par-jour-type-<n>-trimestre`
- Fields: `..., libelle_arret, cat_jour, trnc_horr_60, pourcentage_validations`
- `cat_jour` ∈ `JOHV` (weekday, school term), `JOVS` (weekday, holidays), `SAHV`, `SAVS` (Saturday), `DIJFP` (Sunday/bank holiday)
- Use: hourly estimate = daily forecast × hourly share for that day type. Limitation to state openly:
  the profile is an average, so an event-night peak is under-estimated.

Surface network (bus/tram) also exists per line (not per stop): `validations-reseau-surface-*`.

## ✅ Vélib' — real time only
- GBFS status: https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_status.json
  (1,525 stations; `num_bikes_available`, `num_docks_available`, `num_bikes_available_types`, `is_renting`, `is_returning`)
- Station info (names, coords, capacity): same base URL, `station_information.json`
- ❌ **No official history** (checked data.gouv.fr, opendata.paris.fr, IDFM, PRIM).
- ⚠️ **Community archive**: https://github.com/lovasoa/historique-velib-opendata — every 15 min, all stations,
  **Dec 2019 → 9 Apr 2021 only** (collector stopped), `stations.zip` 236 MB in the release "new".
  Columns: `date, capacity, available_mechanical, available_electrical, station_name, station_geo, operative`.
  Covid years (lockdowns, curfews, few events) → usable to validate a Vélib forecasting method, not as recent context.
- Live option: snapshot GBFS into ClickHouse every minute from now on (cheap) for short-horizon forecasts.
- Previous note: Use it only as "availability now" at origin/destination,
  or snapshot it into ClickHouse every minute from now on.

## ✅ Paris events — future only
- Dataset `que-faire-a-paris-` on https://opendata.paris.fr (API v2.1, no key):
  `.../catalog/datasets/que-faire-a-paris-/records?where=date_end>="2026-12-05"`
  Fields used: `title, date_start, date_end, address_name, lat_lon, price_type`.
- ❌ **Past events are removed** (0 events ending before Nov 2026) and big venues are sparse.
  → For the backtest we build `events_history` **by hand**: ~50 big events 2024–2025 at Accor Arena (Bercy),
  Stade de France, Parc des Princes, Paris La Défense Arena, with date, end time, venue, nearest stations.

## ✅ PRIM (IDFM) — journeys (Navitia) and traffic info
The team token is held by Lenny: ask him for `PRIM_API_KEY` and put it in your local `.env` only.
- Portal: https://prim.iledefrance-mobilites.fr — free account, then generate a token in your account space.
- Requests need header `apikey: <token>`; without it the API returns 401 (checked).
- Journey planner: `https://prim.iledefrance-mobilites.fr/marketplace/v2/navitia/journeys?from=<lon>;<lat>&to=<lon>;<lat>`
- Station join key to check: IDFM `id_zdc` (e.g. 71135) probably matches Navitia `stop_area:IDFM:71135`.
- Fallback if no token in time: hard-code 3 A→B itineraries for the demo scenario.

## Datasets preloaded on the hackathon ClickHouse cluster (backup / validation)
`mexico_city_bikes` (494 stations, 2011–2022) can validate a bike-availability method.
Others: M5, ClickStack telemetry, ercot, solar_1h, wind_farms_hourly, electricity_15min, weatherbench_hourly,
taxi_1h, uber_tlc_hourly, exchange_rate, ClickPy (sql-clickhouse.clickhouse.com, user `demo`).
