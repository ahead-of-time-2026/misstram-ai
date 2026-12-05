# Disruption impact study: does the redistribution rule match real closures?

There is no open dataset of incidents, so we built a small, sourced list of past **planned** closures inside the
ridership window (2022-01-01 to 2026-06-30) and measured how daily entries moved.
Reproduce: `uv run python -m backtest.disruption_impact` (loads `data/closures_history.csv` into the ClickHouse table
`closures_history`, the view `closure_station_impact` in `sql/030_closures.sql` does the comparison).
Langfuse: trace `disruption_impact_study` with the score `disruption_transfer_share_600m`.

## Closures used

| closure_id | Line, section | Dates | Source | Confidence |
|---|---|---|---|---|
| m14_2023_summer | Metro 14, whole line (Mairie de Saint-Ouen - Olympiades) | 2023-07-29 to 2023-08-11 | [sortiraparis](https://www.sortiraparis.com/en/news/in-paris/articles/292887-metro-line-14-completely-closed-for-14-days-this-summer) | sourced |
| m14_2023_toussaint | Metro 14, whole line | 2023-10-22 to 2023-11-05 | [lebonbon](https://www.lebonbon.fr/paris/news/metro-fermetures-ligne-14-continuer-2023/) | to verify |
| m14_2024_winter | Metro 14, whole line | 2024-02-11 to 2024-02-25 | [L'Echo touristique](https://www.lechotouristique.com/article/acces-gares-et-aeroports-voyageurs-attention-la-ligne-14-totalement-fermee-jusquau-25-fevrier) | sourced |
| m14_2024_april | Metro 14, whole line | 2024-04-07 to 2024-04-14 | [sortiraparis](https://sortiraparis.com/en/news/in-paris/articles/308216-paris-total-closure-of-metro-line-14-11-more-days-in-april-and-may-2024) | sourced |
| m14_2024_may | Metro 14, whole line | 2024-05-08 to 2024-05-12 | [sortiraparis](https://sortiraparis.com/en/news/in-paris/articles/308216-paris-total-closure-of-metro-line-14-11-more-days-in-april-and-may-2024) | sourced |
| rerb_2023_north | RER B north, Gare du Nord - Mitry-Claye / Aulnay | 2023-08-12 to 2023-08-14 | [IDFM](https://www.iledefrance-mobilites.fr/en/actualites/travaux-fermeture-axe-nord-rer-b-12-au-14-aout) | sourced (CDG branch left out) |

Line 14 stations are the pre-June-2024 line (13 stations); only Olympiades and Cour Saint-Emilion are served by
line 14 alone. The RER B section has 10 single-line stations.

## Method

- **Baseline**: for each station and weekday, mean daily entries on the same weekday in the 4 weeks before and after
  the closure, bank holidays and strike days removed (`calendar_daily`). Expected = that mean summed over the closure days.
- **Network trend correction** (difference-in-differences): every closure falls in or near school holidays, so all
  stations farther than 2 km from the closed line serve as a control. Their observed/expected ratio
  (-8 % to -28 %) rescales every expected value.
- **Groups**: (a) stations served only by the closed line; transfer stations (closed line + others);
  (b) other-line stations within a radius of any closed station (300 m to 2 km).
- **Transfer share** = extra entries at (b) / entries lost at (a). Our rule (sql/004) moves 100 % of (a) to stations
  within 600 m, so it assumes a share of 1.0.

## Results (after network trend correction)

| closure_id | Network trend | Drop at (a) | Change at transfer stations | Change at (b) 600 m | Transfer share 600 m | Share 1 km |
|---|---|---|---|---|---|---|
| m14_2023_summer | -18.7 % | -99.9 % | -14.8 % | +12.3 % (19 st.) | 0.89 | 2.26 |
| m14_2023_toussaint | -13.2 % | -99.9 % | -12.3 % | +16.8 % | 1.26 | 2.76 |
| m14_2024_winter | -11.5 % | -99.9 % | -8.0 % | +14.6 % | 1.39 | 2.78 |
| m14_2024_april | -7.7 % | -99.9 % | -9.5 % | +16.6 % | 1.68 | 2.77 |
| m14_2024_may | -17.7 % | -99.9 % | -7.5 % | +9.2 % | 1.05 | 1.45 |
| rerb_2023_north | -28.2 % | -84.8 % | -29.8 % | no station in 600 m | 0 (0.45 at 1.5 km, 0.84 at 2 km) | 0.35 |

Median transfer share: **1.16 at 600 m** (0.14 at 300 m, 2.5 at 1 km).

![Line 14 closure, summer 2023](disruption_impact.png)

## What it says about the rule

1. **Pro rata to stations within 600 m holds for dense Paris metro.** Line 14 closures: single-line stations fall to 0,
   other-line stations within 600 m gain +9 % to +17 %, and the extra entries match the lost ones
   (median share 1.16, range 0.89-1.68). Recommended parameter: **keep `radius_m = 600`, share 1.0** (no change).
2. **Beyond 600 m the share exceeds 1**, which is impossible for pure transfers: the 1-2 km ring also catches
   other effects (central stations gaining more than the outskirts control during holidays). We would not widen the
   radius in Paris.
3. **Transfer stations do not stay flat**: they lost 7-15 % of entries (rule 3 keeps them unchanged).
   A possible refinement: remove the closed line's share (1 / number of lines) at an interchange too, as for
   single-line stations, and send it to the other lines of the same station. Not applied: sql/004 and forecast/
   belong to the integration and are left as they are.
4. **Suburban sections need a fallback.** On the RER B north section no other-line station is within 600 m, so the
   rule would move nothing; observed share was 0.45 within 1.5 km and 0.84 within 2 km (replacement buses and
   trips not taken are invisible). Suggested: when no target lies within 600 m, retry with 1500 m.

## Limits

- Daily entries only: no hourly profile, no exits, no on-board load. A traveler who walks to a station still enters
  once, but a traveler who changes route mid-trip is invisible.
- Six closures, five on the same line; one with dates to verify. Planned works only, announced in advance: travelers
  adapt better than to a sudden incident.
- Confounders: school holidays (corrected with the far-station control, imperfectly), weather, events, other works
  in the same weeks (for example, the line 14 weekend closures on 15-16 July 2023 sit in the baseline of the summer
  closure and slightly lower it).
- Replacement buses and cancelled trips are not in the data.
- Timestral with a `closure` covariate was not tried (time box).
