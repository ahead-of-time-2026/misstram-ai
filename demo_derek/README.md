# MissTram control room: who does what (`demo_derek/`)

Owner: Derek. Built during the event (5 Dec 2026), on top of `forecast_derek/`.

**The jury's five questions (data and accuracy, agent and human, Langfuse, ClickHouse in real time, results) are
answered with our numbers in [FIVE_QUESTIONS.md](FIVE_QUESTIONS.md).**

Something happens (a big event, a weather change, an accident). **The agent** decides what to forecast and runs
**Timestral**, compares the forecast with a normal day and drafts actions. **A human operator** approves, edits or
rejects each action, and the screen shows **how each decision changes the crowd** at every station. Approved actions
only reach **the sandbox**. Every step lands in ClickHouse, and every run is one Langfuse trace.

```bash
# from the repository root
../ahead-of-time-setup/.venv/bin/streamlit run demo_derek/app.py --server.port 8601 --server.fileWatcherType none \
  --theme.base light --theme.primaryColor "#FA500F" --theme.backgroundColor "#FFFAF0" \
  --theme.secondaryBackgroundColor "#FFF0D6" --theme.textColor "#1A1A1A" --theme.baseRadius none \
  --theme.borderColor "#D9CCB4" --theme.linkColor "#E10500"
```
(`--server.fileWatcherType none`: Streamlit's file watcher trips over torch. The theme flags give Streamlit's widgets
the control room's palette: warm paper, black ink, a red → yellow heat scale, inspired by Mistral AI's colours; the
five-colour stripe is our own motif, no third-party logo. Without them the page still works, with default widgets.)

## Who decides what, on one screen

The top of the screen is four columns, each with a badge used everywhere else (steps, proposals, journal):

| Badge | Decides | For this run, the screen shows |
|---|---|---|
| **TIMESTRAL COMPUTES** | Nothing: it produces the numbers (q01 … q99) | Station-days forecast, without and with the signal |
| **AGENT DECIDES** | Alone: stations, days, covariates, how the signal enters, the crowd level, which actions to propose and their sizes, to monitor | Stations, days, the worst station and level, the number of proposals |
| **YOU DECIDE** | Every outward action: approve, edit or reject; the size (median or q90); the words; the assumptions | Actions decided out of those waiting |
| **SANDBOX SENDS** | Nothing: logs what you approved | Messages logged in `sandbox_messages` |

The *You decide → the crowd* tab puts the proposals next to their effect. Each card says **"If you approve"** with the
crowd level before → after at each station it touches, for the size you picked. The chart on the right shows every
station-day before (faded bar: the agent's forecast) and after your decisions (solid bar), against the watch, high and
critical lines, and updates with each click. A **decision journal** lists, per proposal, what the agent proposed,
what you decided and what the sandbox logged.

## What your decisions change ([`effects.py`](effects.py))

Timestral's forecast never changes. Decisions change where travelers go and what a station can absorb:

| Decision | Effect on the crowd (operator assumptions, example values) |
|---|---|
| Broadcast approved | 15% of the extra crowd (above a normal day) at the advised stations follows the advice (a slider: your assumption). It moves to nearby stations that are not advised, pro rata of their normal day, or to another time when all of them are advised |
| Extra trains approved | Each train absorbs 4,000 entries (the rule that sized the action) |
| Extra staff approved | Each agent absorbs 1,500 entries |
| Crowd control approved | The entrances absorb 20% of a normal day more |
| Rejected, or monitor | Nothing changes |

**Crowd level after = (risk entries − moved away + moved in) ÷ (normal day + capacity added)**, with the same
thresholds as the agent. An option sized at the q90 brings the q90 back to a normal day's load; the median-sized
option does not. A broadcast can push a station that was fine into *high*: in the Stade de France replay, advising
Stade de France–Saint-Denis and La Plaine–Stade de France moves travelers to Saint-Denis–Porte de Paris, which goes
from 1.37× (normal) to 2.08× (high). The operator sees it before clicking.

```mermaid
flowchart LR
    S["① Signal<br/>event · weather · accident"] --> A["② Agent<br/>Mistral Large 4 + tools"]
    A -- SQL --> CH[("ClickHouse")]
    A -- "history + covariates" --> T["Timestral<br/>q01 … q99"]
    T -- quantiles --> A
    A -- "proposals sized at q50 and q90" --> H{"③ Operator<br/>approve · edit · reject"}
    H -- approved --> SB["④ Sandbox<br/>sandbox_messages"]
    H -- every decision --> CH
    A -. "trace + policy_check" .-> LF["Langfuse"]
    H -. "human_decision score" .-> LF
```

## The four actors

| Actor | Does | Cannot |
|---|---|---|
| 📈 **Timestral** | Forecasts daily entries per station with a range (21 quantiles) | Decide, explain or act |
| 🤖 **Agent** (Mistral Large 4 + tools) | Picks stations, days and covariates; runs Timestral; builds the what-if; rates the crowd; drafts actions; monitors | Send anything outside MissTram |
| 🧑‍✈️ **Operator** (human) | Approves, edits or rejects each action; picks the size (median or q90); sets the scenario assumptions and the planning rules | Change the forecast numbers |
| 📦 **Sandbox** | Logs what would have been sent | Reach real screens, apps, trains or staff |

| Capability | Timestral | Agent | Operator | Sandbox |
|---|---|---|---|---|
| Report a signal | | reads feeds | types one in | |
| Read ridership and covariates in ClickHouse | | does | | |
| Decide what to forecast | | does | can override | |
| Produce a forecast (quantiles) | **does** | | | |
| Build a what-if scenario | | does | sets the assumptions | |
| Rate the crowd against a normal day | | does | | |
| Draft actions at the median and at the q90 | | does | | |
| Monitor and re-forecast | | does | | |
| Approve, edit or reject an action | | | **does** | |
| Broadcast, staff, trains, crowd control | | | approves | sends (sandbox only) |
| Log in ClickHouse, trace in Langfuse | | does | does (scores the agent) | |

The same table lives in [`roles.py`](roles.py): the screen renders it, and the agent's checks use it.

## Three signals, three ways into the forecast

| Signal | Default in the demo | Known ahead | Enters the forecast as | What the demo shows |
|---|---|---|---|---|
| 🎤 Big event | Stade de France, Sat 23 + Sun 24 May 2026 (a replay) | weeks | Timestral covariate `event_flag` = 1 on the event days | Baseline without the flag, scenario with it, and what really happened |
| 🌧️ Weather change | 25 mm of rain, 12 °C, Bercy area, Tue 23 June 2026 | 1–7 days | Timestral covariates `rain_mm`, `temp_max` (Open-Meteo, Paris) | The agent checks the effect and decides there is nothing to do |
| 🚨 Accident | Porte de Saint-Cloud closed, 30% of the day's entries displaced | no (live) | A rule on top of Timestral: the closed station's forecast volume moves to nearby stations, pro rata of their normal day; the band widens to q05–q95 | Nearby stations go up, so the agent proposes a broadcast |

- **Past event days** come from the data itself: a day counts as an event day when one of the venue's stations has
  more than 1.5× its usual entries (median of the 8 previous same weekdays). Timestral sees those flags in the history
  and learns the uplift in context. The upcoming event comes from the calendar (here: the sidebar).
- **An accident is not a covariate**: there is no history of accidents. So no number is invented: only Timestral's own
  forecast volume moves (as in `docs/architecture.md`). "Nearby" means the other stations of the same venue area that
  we forecast.

Results from the test runs (Timestral-209M, the same numbers on every run):

| Signal | Station, day | Normal day | Median without → with the signal | Risk quantile | What really happened | Level |
|---|---|---|---|---|---|---|
| Event | Stade de France–Saint-Denis, 23 May | 3,202 | 2,385 → 5,865 | q90 17,571 | 20,719 | 🔴 critical |
| Event | Stade de France–Saint-Denis, 24 May | 1,792 | 1,471 → 3,317 | q90 17,757 | 15,243 | 🔴 critical |
| Weather | Bercy, 23 June | 19,832 | 24,695 → 23,313 (−6%) | q90 35,098 | 17,186 (no heavy rain that day) | 🟢 monitor |
| Weather | Cour Saint-Émilion, 23 June | 17,134 | 18,889 → 15,490 (−18%) | q90 20,426 | 16,954 | 🟢 monitor |
| Accident | Exelmans, 23 June | 7,316 | 7,212 → 9,133 (+27%) | q95 10,270 | 6,141 (no accident that day) | 🟡 watch |

On the event, the q90-sized option covers what happened on 24 May. On 23 May the actual (20,719) is above even the
q90 (17,571): sizing to the median (5,865) would have been far short. That is why every proposal offers both sizes.

## How the agent decides (rules in [`roles.py`](roles.py))

1. **Crowd level** = risk quantile ÷ normal day (q90; q95 for an accident). Normal day = median of the last 8 same
   weekdays. 🟢 normal < 1.3× ≤ 🟡 watch < 1.6× ≤ 🟠 high < 2.5× ≤ 🔴 critical.
2. **The signal must matter**: it must move the median by at least 5% (scenario vs baseline). Otherwise the level stays
   normal: a wide band on an ordinary day is not a reason to act.
3. **The agent picks only from the action catalogue**, and only what the level allows:

| Action | Executed by | Needs the operator | From level |
|---|---|---|---|
| Monitor and re-forecast | Agent | no (internal, reversible) | normal |
| Broadcast travel advice | Comms team (screens, app) | yes | watch |
| Extra station staff | Station manager | yes | high |
| Request extra trains | Line traffic control | yes | high |
| Crowd control at the entrances | Station manager + security | yes | critical |

4. **Sizing**: every staff or train action is sized to cover the risk quantile *and* the median, as in
   `docs/contracts.md`. The operator picks one. The planning rules (1 extra agent per 1,500 extra entries, 1 extra train
   per 4,000) are example values: the operator owns them.

**Mistral Large 4 writes the drafts** (`MISTRAL_MODEL`, about 40 s with its thinking). It gets the facts as JSON and
answers with JSON. Code then keeps only drafts whose kind is allowed for every station they name and whose numbers all
appear in the facts. The sizes are computed by code, never by the model. If Mistral is unavailable, or no draft passes,
the rule drafts are used and the screen says so.

## What lands where

| Where | What |
|---|---|
| ClickHouse `forecasts` | Baseline and scenario rows, `purpose` = `baseline:<signal>`, `scenario:<signal>` or `scenario_rule:accident` |
| ClickHouse `agent_outputs` | `signal`, `plan`, `steps`, `impact`, `proposals`, `run_summary` (JSON payloads) |
| ClickHouse `operator_decisions` | Every approve, edit or reject, with the chosen size and the edited text |
| ClickHouse `sandbox_messages` | Approved actions, `status = 'sandbox_only'` |
| Langfuse | One `agent.run` trace: `clickhouse.query`, `open_meteo.daily`, `forecast.frame` → `timestral.forecast` (×2), `mistral.draft`; scores `policy_check` (agent) and `human_decision` (approved 1, edited 0.5, rejected 0) |

The three tables have the same columns as the team's `sql/010_api_tables.sql`
([`sql_derek/control_room.sql`](../sql_derek/control_room.sql)), so the team's API and operator view read the same
rows. Over time, the `human_decision` scores give the agent's approval rate, which is an evaluation of the agent.

## Demo script (3 minutes)

1. **Who decides what**: the four columns at the top: Timestral computes, the agent decides alone, you decide every
   outward action, the sandbox only logs.
2. **Big event**: Stade de France, 23 May, 2 days, Mistral on, then *Run the agent*. The columns fill in for this run.
   *2 · Agent decides*: each step has its badge (agent, Timestral, Mistral Large 4, data); the chart (grey = without
   the event, orange = with it, crosses = what really happened) and the levels: Stade de France–Saint-Denis is
   critical.
3. **You decide → the crowd**: if the agent proposed a broadcast (Mistral Large 4 picks the actions, so the list
   varies), read its *If you approve*: it helps the advised stations but pushes Saint-Denis–Porte de Paris from normal
   to high. Approve the 4 extra trains sized at the q90: Stade de
   France–Saint-Denis on 24 May goes from 9.91× (critical) to 1.00× (normal) in the chart. Pick the q50 size on
   another card and see it is not enough. Reject crowd control: nothing changes. The journal shows agent → you →
   sandbox for each proposal.
4. **Sandbox**: the rows come back from ClickHouse `sandbox_messages` and `operator_decisions`.
5. **Weather**: rain at Bercy. The rain moves the median by under 5%, so the agent only monitors: nothing waits for
   you, nothing changes.
6. **Accident**: Porte de Saint-Cloud closed. The volume moves to Exelmans, Porte d'Auteuil and Michel-Ange–Molitor;
   the agent drafts a broadcast, and you see where the crowd would go if you approve it.
7. **Trace**: *Open this run in Langfuse* shows the spans and the scores, including your decisions.

## Limits

- IDFM daily data stops on 30 June 2026, so the demo replays past days (a day in December would be 158 days ahead).
- Past event days come from spikes in the data, not from a hand-built calendar. La Plaine–Stade de France reports
  3 entries on 23 May 2026 and nothing on 24 May: a gap in the open data, shown as is.
- Weather is one point for Paris (Open-Meteo archive), used as a perfect forecast in the replay.
- Daily totals only: the accident's displaced share is the operator's assumption (no hourly profile here).
- The planning rules and level thresholds are example values for the demo.

## Files

| File | Role |
|---|---|
| [`roles.py`](roles.py) | Actors, capability matrix, crowd levels, action catalogue, planning rules |
| [`signals.py`](signals.py) | The three signals, past event days, Open-Meteo weather, nearby stations |
| [`agent.py`](agent.py) | The agent run: plan → data → Timestral ×2 (or the accident rule) → impact → drafts → store |
| [`decisions.py`](decisions.py) | Operator decisions → `operator_decisions`, `sandbox_messages`, Langfuse score |
| [`effects.py`](effects.py) | What the operator's decisions do to the crowd: people moved, capacity added, level after |
| [`style.py`](style.py) | The look: palette, badges, level chips, chart layout |
| [`realtime.py`](realtime.py) | Live check: replay a real day into ClickHouse, compare the day so far with the band ([`sql_derek/realtime.sql`](../sql_derek/realtime.sql)) |
| [`scorecard.py`](scorecard.py) | Langfuse scores read back from the API, operator decisions per action from ClickHouse |
| [`app.py`](app.py) | The Streamlit control room |

`forecast_derek.run.forecast_frame` gained `extra_known` (extra numeric covariates, such as the weather or event
flags of a scenario). Without it, nothing changes.
