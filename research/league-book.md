# League book
_2026-08-26 21:05 · seasons [2021, 2022, 2023, 2024, 2025] · scoring[espn] ppr=0.5 pass_td=4.0 rush_yd=0.1 overrides=none_

Measured from this league's own drafts, joined to actual production and rescored under the league's real rules. Managers are tracked by team id because names change most years.

## The scarcity clock

Average number of each position drafted by the end of each round, across all twelve teams. This is when waiting stops being an option.

| round | QB | RB | WR | TE |
|---|---|---|---|---|
| 1 | – | 7 | 4 | 1 |
| 2 | 2 | 12 | 9 | 2 |
| 3 | 4 | 16 | 14 | 4 |
| 4 | 6 | 20 | 19 | 5 |
| 5 | 7 | 22 | 25 | 7 |
| 6 | 9 | 26 | 31 | 8 |
| 8 | 13 | 31 | 41 | 12 |
| 10 | 17 | 38 | 51 | 14 |

Starter supply exhausted: **QB**: 12 gone by end of round 8; **RB**: 24 gone by end of round 6; **WR**: 24 gone by end of round 5; **TE**: 12 gone by end of round 9.

## Managers

`first QB/RB/WR/TE` is the median round in which that manager takes their first player at the position. `reach` is consensus ADP minus actual pick, so positive means they draft earlier than consensus — read the differences between managers, not the level (this is a keeper league measured against redraft ADP, so everyone skews negative).

| manager | slot | keeper costs | first QB | first RB | first WR | first TE | reach |
|---|---|---|---|---|---|---|---|
| Cock and ball Torture | 9 | R9 | 5 | 1 | 2 | 11 | -9.1 |
| Drake Maye | 12 | none declared | 7 | 1 | 3 | 3 | -3.9 |
| Jeanty in a Bottle | 1 | none declared | 6 | 1 | 2 | 6 | -9.3 |
| Lickin' Pickens | 11 | R3 | 10 | 1 | 2 | 5 | -2.8 |
| Martin Luther King Jr.  | 3 | none declared | 8 | 2 | 1 | 7 | -0.3 |
| Njigba's Kryptonite | 8 | none declared | 7 | 1 | 3 | 5 | -5.2 |
| Njigba's in Paris | 5 | none declared | 7 | 1 | 3 | 6 | -3.9 |
| Poo on ur face | 2 | none declared | 4 | 2 | 1 | 8 | -5.6 |
| Rohnny Football | 7 | none declared | 3 | 3 | 1 | 6 | -1.5 |
| The Juice is in WWE boy | 4 | R7 | 5 | 1 | 2 | 6 | -9.1 |
| Winter Soldiers | 10 | none declared | 6 | 1 | 2 | 8 | -5.3 |
| hAberZ **(you)** | 6 | R8 | 5 | 2 | 2 | 5 | -3.4 |

## Implications for our draft

- **WR starters gone by round 5, RB starters gone by round 6, QB starters gone by round 8, TE starters gone by round 9.** WR is the tightest position in this league, not whichever one generic rankings say — plan the first 5 rounds around it.
- **Receiver runs out before running back here** (round 5 vs 6), which is the opposite of the usual advice. At 0.5 PPR that gap matters: the WR2 slot is harder to fill late than the RB2 slot.
- **First QB goes in round 6 on median.** This league waits on QB. But QB value does decline with ADP (a late one returns only 84% of an early one), so this is a real trade-off, not a free wait.
- **First TE goes in round 6 on median.** This league waits on TE. But TE value does decline with ADP (a late one returns only 76% of an early one), so this is a real trade-off, not a free wait.
- **4 keepers declared so far**, burning picks in rounds 3, 7, 8, 9. Those teams have no pick in those rounds, which slightly accelerates the picks around them. 8 keepers are still unknown — the board is optimistic until they land.
- **From slot 6 we pick 6, 19, 30…** — a 12-pick gap between our first and second selections, then a 10-pick gap. The long gap is where tier cliffs hurt most; the short one is where we can afford to wait.
- **Relative to the league average (-5.0), the managers who reach earliest are:** Martin Luther King Jr.  (+4.6), Rohnny Football (+3.4), Lickin' Pickens (+2.1); **the most patient are:** Jeanty in a Bottle (-4.4), Cock and ball Torture (-4.2), The Juice is in WWE boy (-4.1). The spread is only 9 picks across the whole league, so this is a tiebreaker at best — but if one of the eager three picks immediately before us, assume the board is a player shorter than it looks.

## How to read this

- Per-manager rows rest on roughly 65 picks each. That is enough to see a strong habit and not enough to predict a single pick. Use them as tiebreakers.
- 4 of 12 keepers are declared so far. Until the rest arrive, the board assumes players who will actually be kept are still available.
- Kickers and defenses are excluded throughout; their production lives in a separate dataset.
