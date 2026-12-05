# Team, deliverables and ownership

App name: **MissTram**. Everyone vibecodes, so each person **owns one folder** and only touches the others through the
contracts in `docs/contracts.md`. This keeps pull requests small and conflict-free.

## App format
**Mobile-first web app**, one URL for the jury:
- `/` — traveler view, designed for a phone (shown in a phone frame during the demo)
- `/operator` — operator dashboard, desktop
Stack: Vite + React + TypeScript + Tailwind, MapLibre (or Leaflet) for the station map. Backend: FastAPI (Python).
No native app: nothing to install, nothing to review on a store, and the jury can open the link.

## Deliverables
| # | Deliverable | Owner | Done when |
|---|---|---|---|
| D1 | Team registered, questions to organizers (holdout, Timestral in SQL) | Noah | Answers written in `docs/plan.md` |
| D2 | Ridership, hourly profiles, weather, calendar, upcoming events in ClickHouse | Greg | Tables in `docs/architecture.md` filled, row counts in PR |
| D3 | `events_history` (~50 big events 2024–2025, nearest stations) | Noah | Table in ClickHouse |
| D4 | Timestral forecasts stored (`forecasts` table, model size, created_at) | Derek | Forecast for every station near the demo venues |
| D5 | Backtest: Timestral with vs without event covariate vs seasonal-naive, scores in Langfuse | Derek | Table + chart + listed misses |
| D6 | Orchestrator + agents with typed handoffs, all traced, cost per run | Lenny | One full run visible in Langfuse |
| D7 | FastAPI endpoints from `docs/contracts.md` | Lenny | Front works on real data instead of mocks |
| D8 | Itineraries: Navitia call through PRIM (token held by Lenny, shared privately as `PRIM_API_KEY` in `.env`), or hard-coded fallback; real-time disruptions | Noah | `itineraries` tool returns 3 candidates |
| D9 | MissTram brand (name, logo, colors, type) | Guillaume | `web/` theme + logo |
| D10 | Traveler view + operator view (approve / edit / reject) | Guillaume | Both views on real API |
| D11 | Sandbox for approved broadcasts + `operator_decisions` | Lenny | Approved action logged, never sent for real |
| D12 | Scored evals (rule check 0/1, LLM-as-judge) in Langfuse | Derek | Scores visible on traces |
| D13 | README (setup, architecture, results, "what we built during the event") | Noah | Merged |
| D14 | Pitch (3-min version) + demo script | Noah | Rehearsed once |
| D15 | Demo video + submission (repo public, Langfuse access for judges) | Noah | Submitted by 15:45 |

## Folder ownership
| Folder | Owner |
|---|---|
| `ingest/`, `sql/` | Greg |
| `forecast/`, `backtest/`, `evals/` | Derek |
| `agents/`, `api/` | Lenny |
| `web/` | Guillaume |
| `sources/` (events, itineraries, disruptions), `docs/` README/pitch | Noah |

Lenny also reviews and merges pull requests.

## Timeline (hard stop 16:00)
| Time | Greg | Derek | Lenny | Guillaume | Noah |
|---|---|---|---|---|---|
| → 13:45 | Ingest 2024–2026 daily ridership | Timestral running on 1 station | Agent skeleton + Langfuse tracing | Brand + views on mock JSON | Organizers' questions, events_history, get `PRIM_API_KEY` from Lenny |
| → 14:45 | Profiles, weather, calendar, upcoming events, SQL views (redistribution) | Batch forecasts + backtest | Orchestrator end to end, API | Map + operator approve flow | Itineraries tool, README draft |
| → 15:15 | Help Derek/Lenny | Evals in Langfuse | Integration, sandbox | Plug real API, polish | Pitch + demo script |
| 15:15–15:45 | Freeze | Freeze | Merge last PRs | Screenshots | Video, submission |
