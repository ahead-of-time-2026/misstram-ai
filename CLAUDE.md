# Paris Crowd Forecast — shared context for every teammate's Claude

Read this file first. Details live in `docs/`:
- `docs/hackathon.md` — event rules, scoring grid, demo format, submission
- `docs/data-sources.md` — every data source, verified endpoints, what exists and what does not
- `docs/timestral.md` — Timestral API (covariates, quantiles, limits)
- `docs/architecture.md` — agents, handoffs, ClickHouse tables, Langfuse evals
- `docs/plan.md` — scope, cuts, checkpoints, open questions
- `docs/team.md` — deliverables, who owns which folder, timeline (**only edit the folders you own**)
- `docs/contracts.md` — API shapes and module interfaces between folders

## The project in three lines
App name: **MissTram** (mobile-first web app: traveler view + operator dashboard).
Before a concert or a match, our agents forecast how crowded each Paris metro/RER station will be,
using ten years of ridership data, events, weather, holidays and live disruptions. They suggest the fastest, least crowded route
to travelers, and draft crowd-control actions for operators, with the forecast range alongside — nothing
goes out until a human approves it.

## Event context
Hackathon "Ahead of Time" (Mistral AI × ClickHouse), Paris, Saturday 5 December 2026.
**Hard stop: submission at 16:00** (the slides say 16:00, the PDF says 17:00 — we target 16:00).
Submit: the repo, a short demo video, and a link to our Langfuse project (make sure judges can open it).

## Non-negotiable rules (from the organizers)
1. **Timestral produces every forecast.** Mistral Large 4 decides what to forecast and what to do with it.
   Other models only as a baseline to beat.
2. **Everything lands in ClickHouse**: raw data, every forecast (with `created_at` and model size), every agent output,
   every human decision.
3. **Everything shows up in Langfuse**: one trace per agent run, SQL queries and Timestral calls as spans.
4. **One backtest** on a window the model never saw, with the error. Judges also score a holdout at judging time.
5. **Nothing touches the real world unsupervised**: broadcasts, notifications, orders go to a sandbox and wait
   for human approval.
6. **Be upfront about what was built during the event** (README section).

## Stack (imposed)
- Timestral (forecasting, CPU, zero-shot, quantiles) — https://github.com/mistralai/timestral
- Mistral Large 4 (orchestrator); smaller Mistral models are fine for sub-agents
- ClickHouse (data, forecasts, agent outputs; SQL does the heavy lifting)
- Langfuse (traces, scored evals, cost per run)
Language/framework are free. We use Python.

## Git workflow — the jury reads this repository
The repository itself is judged, so keep it clean and professional:
- **Never push directly to `main`.** Every change goes through a branch → pull request → merge.
- Branch names: `feat/<topic>`, `fix/<topic>`, `docs/<topic>`, `chore/<topic>` (e.g. `feat/clickhouse-ingest`).
- Commits: small, one purpose each, imperative English subject under 72 chars
  (e.g. `Add daily ridership ingest from IDFM`). No "wip", "fix stuff", "update".
- PRs: clear title, short description (what, why, how it was tested), using the PR template. Merge once it runs;
  delete the branch after merging.
- **No trace of AI tools anywhere**: no "Co-Authored-By: Claude", no "Generated with Claude Code" or similar in commits,
  PR titles/bodies, issues or code comments; never add Claude or any AI account as a collaborator.
  Commits are authored only by the teammate's own git identity.
- No secrets, data dumps, notebooks outputs or large files in git (see `.gitignore`).
- `main` must always run for the demo.

## Team conventions
- Code, identifiers, comments and docstrings in **English**; keep code linear and readable.
- Secrets only in `.env` (never committed). See `.env.example`.
- If you change the plan or discover something about the data, update the matching file in `docs/`
  so everyone's Claude stays in sync.
