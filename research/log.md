# Research log

Append-only. Every `/draft-prep` and `/weekly-review` run adds a dated entry so
the loop has memory across sessions and bad calls stay reviewable.

Format:

```
## 2026-08-14 — draft-prep
- what changed since last run
- decisions taken, and why
- open questions for the user
```

---

## 2026-08-13 — harness built

Engine, agents and UI stood up. Nothing researched yet — the board is running on
ESPN's raw projections plus last season's production, with no adjustments
applied.

Blocked on three inputs before any research is worth doing:

- `league.id` and ESPN cookies (`.env`) — no real data until these are set
- `draft.my_slot` — the VONA engine and every branch in the draft plan depend on it
- `config/keepers.yaml` — keepers are off the board and the engine can't know it

## 2026-08-13 — research program executed

**Scoring correction.** The league is **0.5 PPR**, not 0.2 as assumed. Verified
against ESPN's settings page and its raw scoring table (statId 53 = 0.5). Config
switched to `scoring.mode: espn` so the league's own table is authoritative, and
`ffh doctor` now fails loudly if an override ever contradicts ESPN again.

**League shape corrected** from ESPN: 12 teams (not 10), 17 rounds (not 15),
8 bench, slot 6 (team id 11), snake confirmed by round 2 reversing round 1.

**Historical data layer built.** Five seasons (2021-2025) of this league's real
drafts — 766 picks with a consensus ADP — joined on `espn_id` to nflverse
production and rescored under the league's actual rules. Consensus ADP from
FantasyFootballCalculator's 12-team PPR aggregate.

**Measured constants now in `config/calibration.yaml`:**

- Positional volatility was badly understated. QB CV 0.22 → 0.37 (1.7x), RB
  0.35 → 0.43, WR 0.32 → 0.38. The risk model was treating quarterbacks as far
  safer than they are.
- ADP-deviation noise: measured curve replaces `1.5 + 0.12 × pick`. Real spread
  is ~3.4 picks in round 1 rising to ~25 by pick 90, then flat.
- Hit rate by round: R1 90%, R2 79%, R3 66%, R4-6 ~55%, R7-8 ~43%, R9+ ~30%,
  R13+ under 20%.
- Expected points by ADP are now fitted **per position**. QB expectation is
  nearly flat across ADP (225 at pick 5 vs 252 at pick 80) while RB collapses
  (291 → 118). That is the quantitative case for waiting on QB in this format.

**Strategy backtest — negative result, recorded honestly.** Replaying 2021-2025
from slot 6 against ADP-following opponents: VORP +0.8%, BPA baseline, VONA
-1.9%, need -2.4%. Season sd is ~100 pts (7%), so nothing here is significant.
**The backtest does not show VONA beating best-player-available.** Caveat: the
opponent model follows ADP, which structurally favours BPA. Treat VONA's
scarcity adjustment as a tiebreaker rather than an override until there's
better evidence.

Two bugs found and fixed in the backtest itself before trusting any of it:
hindsight leaking into decisions (roster stored realised points while candidates
were scored on expectations), and a position-blind expectation curve that made
VORP degenerate into "always draft the lowest-replacement position".

**Open:** 10 of 12 keepers still undeclared. Draft date still unscheduled.

## 2026-08-13 (later) — league book built

Both research subagents hit the session limit and terminated before writing
anything; working tree was clean, nothing to recover. Rebuilt the league-scout
half directly instead, as `ffh research league-book` — it needs no web access,
only the already-cached draft history, so it costs nothing to re-run.

**The headline finding is counterintuitive: receiver is the tightest position
in this league, not running back.** Starter supply exhausts at WR by round 5,
RB round 6, QB round 8, TE round 9. Combined with 0.5 PPR, the WR2 slot is
harder to fill late than RB2. That argues against the reflexive
running-back-early plan from slot 6.

Also measured: median round of each manager's first pick per position (this
league waits on QB and TE — both round 6 on median), and reach relative to the
league mean, which removes the keeper-vs-redraft-ADP offset. The spread between
the most eager and most patient manager is only ~9 picks, so manager tendency
is a genuine tiebreaker and nothing more.

Two errors caught in the generated prose before it shipped:
- It asserted a "flat expected-points curve at TE" by copying the QB reasoning.
  TE actually decays to 76% and QB to 84%, so both are real trade-offs, not
  free waits. The text now computes the decay ratio per position instead of
  asserting it.
- "Most aggressive: Doctor Eleven (-0.3)" was nonsense when every raw value is
  negative. Now centred on the league mean so the sign means something.

**Still outstanding:** player scouting (needs web research, so it waits for the
limit reset), ten undeclared keepers, and no draft date on ESPN.
