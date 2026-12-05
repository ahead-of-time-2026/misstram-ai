# Scenario results

Mode: stub crowd numbers (USE_STUBS=true). Rule checks are 0/1; the judge scores 1-5 (small Mistral model). Run cost covers the agents only; judge cost is separate.

| Scenario | Side | Disrupted leg avoided | All pending | Range shown | Judge (1-5) | Latency (s) | Run cost (EUR) | Judge cost (EUR) |
|---|---|---|---|---|---|---|---|---|
| match_rain | operator | - | 1 | 1 | 5 | 71.3 | 0.0109 | 0.00013 |
| match_dry | operator | - | 1 | 1 | 5 | 44.7 | 0.0098 | 0.00014 |
| no_match_rain | traveler | 1 | - | 1 | 4 | 29.4 | 0.0069 | 0.00009 |
| no_match_dry | traveler | 1 | - | 1 | 4 | 36.6 | 0.0079 | 0.00008 |
| match_holiday | operator | - | 1 | 1 | 5 | 61.8 | 0.0119 | 0.00014 |
| holiday_quiet | traveler | 1 | - | 1 | 4 | 41.1 | 0.0091 | 0.00009 |
| match_disruption | traveler | 1 | - | 1 | 5 | 54.7 | 0.0126 | 0.00009 |
| disruption_only | traveler | 1 | - | 1 | 4 | 71.1 | 0.0113 | 0.00009 |
| disruption_rain_operator | operator | - | 1 | 0 | 1 | 0.0 | 0.0000 | 0.00003 |
| match_rain_disruption | operator | - | 1 | 1 | 5 | 61.8 | 0.0131 | 0.00012 |

Average judge score: 4.20. Total run cost: 0.0935 EUR.

## Judge comments

- match_rain: All criteria are met with clear, actionable forecasts, trade-offs, and operator-aligned recommendations. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/ebf4a8b2dfbdf301c0ca0fca2e25c3de))
- match_dry: The answer is clear, provides forecast ranges (q50 and q90), includes both options with trade-offs, and is actionable for transport operators. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/96d920ee4eacee915dd0f85dd91e305c))
- no_match_rain: Clear and simple explanations with forecast ranges, q90 and q50 options, and trade-offs between itineraries, but lacks explicit trade-off statement between q90 and q50 for each itinerary. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/e8ca2724b4f86d03bb792f14c9d38ffd))
- no_match_dry: Clear explanations and forecast ranges are provided, but the trade-off between q50 and q90 is not explicitly stated for travelers. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/421f39dc4e5fc35652487f3a8aa141da))
- match_holiday: The answer is clear, provides forecast ranges (q50 and q90), includes both options with trade-offs, and is actionable for transport operators. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/ccc9b362eeadbd094905a2112d089e09))
- holiday_quiet: The answer provides clear crowd forecasts with both q50 and q90 options, but the trade-off between routes is not explicitly stated. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/923b00c8b6bb46ae8bfca1eb67b7c567))
- match_disruption: The answer provides clear crowd forecasts with both median (q50) and q90 options for each ranked route, explains the trade-off between them, and the explanations are simple and actionable for travelers. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/09d8ac617bfc60a805769aad5bfe7d00))
- disruption_only: The answer provides clear crowd forecasts with both q50 and q90 options, explains the trade-off, but lacks explicit comparison between itineraries for travelers. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/54edc8ae212155e02a15fd302ded7897))
- disruption_rain_operator: The answer is empty and provides no forecast or explanation. ([trace]())
- match_rain_disruption: The answer is clear, provides forecast ranges with both q50 and q90 options, explains trade-offs, and includes actionable recommendations suitable for operator approval. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/8b384837f792404a9dc0c23fd3658b4e))
