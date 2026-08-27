# Draft research — measured from league history
_2026-08-26 23:48 · seasons [2021, 2022, 2023, 2024, 2025] · scoring[espn] ppr=0.5 pass_td=4.0 rush_yd=0.1 overrides=none_

Every number below is measured from this league's own drafts joined to actual production from nflverse, scored under the league's real rules. Consensus ADP comes from FantasyFootballCalculator's 12-team PPR aggregate for each season.

Calibration written to `config\calibration.yaml`.

## Positional volatility — the risk model was badly wrong

`cv_residual` is the spread of outcomes *after* accounting for where a player was drafted — the surprise left once you know the market's opinion. That is what belongs in a risk model.

| pos | n | mean pts | measured CV | prior CV | change |
|---|---|---|---|---|---|
| QB | 61 | 258 | 0.370 | 0.220 | 1.7x |
| RB | 176 | 169 | 0.430 | 0.350 | 1.2x |
| WR | 213 | 159 | 0.382 | 0.320 | 1.2x |
| TE | 60 | 127 | 0.359 | 0.350 | 1.0x |

## How far this league strays from consensus

Fitted on 766 picks with a consensus ADP, picks 1-126. Prior was `noise = 1.5 + 0.12 × pick`; measured is `noise(pick) = 5.65 + 0.1612 * pick`.

| pick | measured sd | prior sd |
|---|---|---|
| 6 | 3.4 | 2.2 |
| 18 | 6.6 | 3.7 |
| 30 | 9.6 | 5.1 |
| 42 | 14.1 | 6.5 |
| 54 | 16.0 | 8.0 |
| 66 | 17.7 | 9.4 |
| 78 | 22.7 | 10.9 |
| 90 | 24.8 | 12.3 |
| 102 | 20.5 | 13.7 |
| 114 | 24.1 | 15.2 |
| 126 | 19.8 | 16.6 |

### Manager tendencies

`mean reach` = consensus ADP minus actual pick. **Positive means they take players earlier than consensus**; negative means they let value come to them. Grouped by team id, because managers rename their teams most seasons.

> The whole column skews negative because this is a keeper league and the consensus ADP is not: roughly a dozen elite players are off the board before pick 1, so everyone appears to get value. Read the *differences* between managers, not the absolute level.

| manager | picks | mean reach | sd |
|---|---|---|---|
| Jeanty in a Bottle | 66 | -9.33 | 32.5 |
| Cock and ball Torture | 64 | -9.12 | 33.2 |
| The Juice is in WWE boy | 67 | -9.06 | 24.0 |
| Poo on ur face | 66 | -5.61 | 25.6 |
| Winter Soldiers | 69 | -5.27 | 27.7 |
| Njigba's Kryptonite | 69 | -5.21 | 24.3 |
| Njigba's in Paris | 67 | -3.92 | 20.8 |
| Drake Maye | 65 | -3.90 | 18.8 |
| ChatGPT | 49 | -3.36 | 20.3 |
| Lickin' Pickens | 67 | -2.81 | 26.8 |
| Rohnny Football | 49 | -1.52 | 22.3 |
| Doctor Eleven | 68 | -0.34 | 26.5 |

## What a pick is actually worth

| pick | expected points |
|---|---|
| 1 | 237 |
| 6 | 233 |
| 12 | 213 |
| 19 | 200 |
| 24 | 191 |
| 36 | 174 |
| 42 | 180 |
| 54 | 156 |
| 72 | 148 |
| 96 | 139 |
| 120 | 124 |
| 156 | 122 |
| 190 | 106 |

## Hit rate by round

A 'hit' is a pick that finished the season inside the number of players actually started at that position in a 12-team league (QB12, RB30, WR30, TE13).

| round | hit rate | mean points | n |
|---|---|---|---|
| 1 | 90% | 224 | 58 |
| 2 | 79% | 209 | 58 |
| 3 | 66% | 177 | 58 |
| 4 | 55% | 172 | 58 |
| 5 | 57% | 157 | 56 |
| 6 | 55% | 162 | 58 |
| 7 | 40% | 154 | 58 |
| 8 | 46% | 147 | 57 |
| 9 | 31% | 115 | 58 |
| 10 | 29% | 131 | 51 |
| 11 | 28% | 104 | 50 |
| 12 | 32% | 125 | 44 |
| 13 | 18% | 104 | 44 |
| 14 | 27% | 122 | 37 |
| 15 | 17% | 108 | 35 |
| 16 | 19% | 103 | 37 |
| 17 | 19% | 81 | 31 |

## Replacement level, measured

| pos | rank | actual points |
|---|---|---|
| QB | 12 | 268 |
| RB | 29 | 145 |
| TE | 13 | 118 |
| WR | 29 | 156 |

## Opponent model, fitted against observed survival

Survival probability is what every draft recommendation rests on, so it is fitted directly against how often players actually survived past drafts, not inherited from a proxy statistic.

- Fitted `noise_scale` = **3.5**. The raw measured ADP deviation is a marginal statistic; used directly inside an argmin it concentrates removal far too tightly and the engine claimed ~3% survival for players who really survived about a third of the time.
- Brier score 0.1184, skill **+0.2383** against always predicting the base rate.
- Reported probabilities are then mapped through a fitted correction (10 points), so a displayed 20% means 20%.

| noise scale | survival-curve RMSE |
|---|---|
| 1 | 0.2368 |
| 2 | 0.1294 |
| 3 | 0.0903 |
| 3.5 | 0.0846 |
| 4 | 0.0885 |
| 5 | 0.1133 |

## Caveats

- Kickers and defenses are excluded: nflverse keeps their production in separate datasets, so including them would score every kicker as a zero-point bust.
- ESPN does not retain preseason projections for past seasons, so this grades the *market* (where players were actually drafted), not ESPN's projections specifically.
- Consensus ADP covers roughly the top 250 players. Past pick ~130 the only picks with an ADP are ones that fell a long way, so the noise curve is held flat beyond that rather than extrapolated.
- Per-manager tendencies rest on ~65 picks each and are weak evidence individually; use them as a tiebreaker, not a prediction.
- Team *ids* are stable across seasons but team *names* are not, so managers are tracked by id and labelled with their current name.
- Reach is measured against redraft ADP while this is a keeper league, so the level is offset; only relative differences and spread are used.
