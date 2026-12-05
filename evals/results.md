# Scenario results

Mode: live Timestral forecasts. Rule checks are 0/1; the judge scores 1-5 (small Mistral model). Run cost covers the agents only; judge cost is separate.

| Scenario | Side | Disrupted leg avoided | All pending | Range shown | Judge (1-5) | Latency (s) | Run cost (USD) | Judge cost (USD) |
|---|---|---|---|---|---|---|---|---|
| match_rain | operator | - | 1 | 1 | 5 | 56.0 | 0.0102 | 0.00015 |
| match_dry | operator | - | 1 | 1 | 5 | 49.3 | 0.0069 | 0.00014 |
| no_match_rain | traveler | 1 | - | 1 | 3 | 41.7 | 0.0068 | 0.00013 |
| no_match_dry | traveler | 1 | - | 1 | 3 | 34.9 | 0.0071 | 0.00013 |
| match_holiday | operator | - | 1 | 1 | 5 | 39.1 | 0.0085 | 0.00015 |
| holiday_quiet | traveler | 1 | - | 1 | 4 | 25.6 | 0.0052 | 0.00013 |
| match_disruption | traveler | 1 | - | 1 | 5 | 36.6 | 0.0074 | 0.00014 |
| disruption_only | traveler | 1 | - | 1 | 4 | 41.8 | 0.0078 | 0.00013 |
| disruption_rain_operator | operator | - | 1 | 1 | 5 | 33.2 | 0.0066 | 0.00011 |
| match_rain_disruption | operator | - | 1 | 1 | 5 | 39.1 | 0.0069 | 0.00022 |

Average judge score: 4.40. Total run cost: 0.0734 USD.

## Judge comments

- match_rain: The answer is clear, provides both q50 and q90 options with trade-offs, and is actionable for transport operators. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/d0d6d89c6b36b266ef5ed9603ea2242e))
- match_dry: The answer is clear, provides forecast ranges (q50 and q90), explains the trade-off between the two, and is actionable for an operator. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/a0a5db4ef80ba2edbded560385c5a9f2))
- no_match_rain: The explanation is clear but lacks a direct trade-off comparison between the two itineraries and does not explicitly state both q50 and q90 for each ranked route in a unified way. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/bcd799f64847faa6e5a29c7e66ed5fc2))
- no_match_dry: The explanation is clear but lacks the median (q50) crowd level in the itinerary summaries and does not explicitly state the trade-off between q50 and q90 options. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/025bfb55023fe03b6c2de78ffb093fe2))
- match_holiday: The answer is clear, provides forecast ranges with both q50 and q90 options, explains the trade-off, and is actionable for operators. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/64be213152ddd4db5c0943c3c802f6bc))
- holiday_quiet: The explanation is clear and both crowd levels (q50 and q90) are provided for each itinerary, but the trade-off between them is not explicitly stated. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/0b3f20ccc92d2bf3345087d71a931b0a))
- match_disruption: The answer clearly presents both median and q90 crowd levels for each ranked route, explains the trade-off between arrival time and crowd levels, and the explanation is simple and actionable for travelers. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/8089ae94308985e6cb319779f96f545f))
- disruption_only: The explanation is clear and both crowd levels (q50 and q90) are present with their trade-offs, but the q90 values are not explicitly contrasted between itineraries. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/72cbeef734026ffe30391adde25002ee))
- disruption_rain_operator: The answer is clear, provides both q50 and q90 forecasts with trade-offs, and is actionable for an operator. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/f6d48437ee1e4269f69f66aede4bd5c1))
- match_rain_disruption: All criteria are met with clear, actionable forecasts, trade-offs explained, and both q50/q90 options present for operator decision-making. ([trace](https://cloud.langfuse.com/project/cmxaf2s2l0105ad0eb2q4oldb/traces/7c73d7b3721aae0a1f0e373295b5c008))
