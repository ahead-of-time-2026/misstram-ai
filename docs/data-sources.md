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

## ✅ Weather (Open-Meteo, no key)
- History: `https://archive-api.open-meteo.com/v1/archive?latitude=48.8566&longitude=2.3522&start_date=2015-01-01&end_date=2026-06-30&daily=precipitation_sum,temperature_2m_max,temperature_2m_min&timezone=Europe%2FParis`
- Forecast (next days): `https://api.open-meteo.com/v1/forecast?latitude=48.8566&longitude=2.3522&daily=precipitation_sum,temperature_2m_max&forecast_days=7&timezone=Europe%2FParis`
- Hourly variables also available (`hourly=precipitation`). One point for Paris is enough for a daily covariate.

## ✅ Calendar (no key)
- Bank holidays: `https://calendrier.api.gouv.fr/jours-feries/metropole/<year>.json`
- School holidays, Paris = zone C: dataset `fr-en-calendrier-scolaire` on https://data.education.gouv.fr
  (`where=zones="Zone C" and location="Paris"`, fields `description, start_date, end_date`).

## ❌ Vélib' — out of scope
We decided to work with IDFM public transport only. (No official Vélib history exists anyway; the only archive,
github.com/lovasoa/historique-velib-opendata, covers Dec 2019 → Apr 2021.)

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
- Traffic info (disruptions) is **real time only**: no history, so disruptions are handled by redistribution, not by Timestral (see `docs/architecture.md`).

## Our ClickHouse Cloud service
- Use **port 443** (HTTPS): the venue Wi-Fi blocks 8443 and 9440. Checked: `SELECT version()` → 26.6.
- No Timestral function exists in `system.functions` of our service → forecasting runs in the Python service,
  which reads from and writes to ClickHouse.
- Mistral SDK v3: import with `from mistralai.client import Mistral` (`from mistralai import Mistral` fails).

## Datasets preloaded on the hackathon ClickHouse cluster (backup / validation)
Preloaded: M5, ClickStack telemetry, ercot, solar_1h, wind_farms_hourly, electricity_15min, weatherbench_hourly,
taxi_1h, uber_tlc_hourly, exchange_rate, ClickPy (sql-clickhouse.clickhouse.com, user `demo`).
