# Hackathon rules, scoring and demo

Source: organizers' slides and resource pack (Ahead of Time, 5 Dec 2026, Albert School, Paris).

## Theme
"Build agents that act before the problem shows up." Every project must **forecast, then prescribe**:

| | Forecast | Prescribe |
|---|---|---|
| Question | What happens next, and how sure are we? | So what should we do about it? |
| Output | A range for every future step | A recommended action, with reasoning and trade-off |
| Who | Timestral | Agents led by Mistral Large 4 |
| Proof | Backtest on unseen data | A call a domain expert would sign off on |

The sentence judges want an agent to write: *"Order 4,800 for the stores near the stadium because there's a game
on Saturday, and 4,200 everywhere else."*

## Scoring (100 points) — "evidence beats polish"
| Points | Criterion | What gets you there |
|---|---|---|
| 25 | Forecast and prescription quality | Held-out backtest, recommendations an expert would sign off on, honesty about misses |
| 25 | Multi-agent design | Clear roles and handoffs, agents that stop and ask before anything risky |
| 20 | Observability and evaluation | Every run traced, at least one scored evaluation, cost per run |
| 15 | Using ClickHouse at scale | SQL doing the heavy lifting, plenty of series, forecasts stored for later |
| 15 | Decision and impact | An action a real operator would take, with the uncertainty right next to it |

"A plain UI with a measured backtest beats a slick demo with no numbers, every time."
In every demo the jury checks that forecasts come from Timestral and that every agent run is in Langfuse.

## Demo (3 min in the slides, 5 min in the PDF — prepare a 3-min version)
1. A question, or a live trigger (judges may inject an incident)
2. The orchestrator's plan and which agent takes each step
3. The SQL and the forecast call that produced the numbers
4. The decision with its range ("cover the q90 with X, or Y at the median")
5. The Langfuse trace for that exact run, with latency and cost

## Schedule
- 12:30 team registration deadline (team name + members → team number)
- 16:00 hard stop: repo + short demo video + Langfuse project link
- 17:00 round one (parallel rooms), 19:30 finalists, 20:00 final, 20:30–21:00 awards

## Mentors
Mistral, ClickHouse and Langfuse engineers on the floor all day (Timestral, SQL/MCP, tracing/evals).
Optional: LibreChat chat UI already wired to ClickHouse + Langfuse.
