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

## 2026-08-13 (evening) — scouting landed, two model defects fixed

Player scout wrote **26 sourced entries** to `config/adjustments.yaml`, all 26
names matching ESPN's spelling on first verify. Themes: four receivers whose
situations changed and whose projections haven't caught up (Garrett Wilson
healthy after a lost 2025; DJ Moore traded to Buffalo; Ladd McConkey with a new
LAC OC and Keenan Allen gone; Rome Odunze inheriting Moore's Chicago targets) —
all at ADP 36-73, exactly the window where the league book says WR has already
run dry. Plus Tyler Warren (Indy without its top two 2025 WRs) and a fade on
Jeremiyah Love at ADP 19, where Allgeier has taken most first-team carries.

**The scout caught two real defects in the model. Both verified before fixing.**

1. **Research adjustments were nearly inert.** `projection_sources.research`
   was 0.15 and the multiplier applied only to that slice, so a scout writing
   +12% moved the blended projection by **1.8%**. Confirmed arithmetically.
   Research is not a "projection source" — it's an adjustment, and shrinking it
   is right in principle but must be visible. Replaced with an explicit
   `model.research_confidence` (default 0.6): a stated +12% now lands as +7.2%,
   and the knob says exactly what it does. Test pins the relationship.

2. **The mock drafted Josh Allen at pick 6 in 100% of runs**, contradicting the
   league's own history (first QB round 6 on median) and the flat QB curve.
   Cause: the mock's greedy optimized *raw* lineup points, where Allen's 368
   beats Bijan's 320 — but every team starts a QB, so what matters is value
   over replacement (Allen 67, Bijan 133). Now optimizes in VORP space.
   Fixing that exposed a second bug: with skill slots full, a bench player adds
   exactly zero to the optimal *starting* lineup, so the greedy took a D/ST in
   round 4 and a kicker in round 5. Constrained K/D-ST to the final two rounds,
   matching what this league actually does.

Mock from slot 6 now reads RB-RB-RB, WR, WR, TE, depth, QB in round 11.

**Open decision for the user:** the mock's round-1 preference is Jonathan
Taylor (80%) over JSN; the scout's view is JSN. Both are defensible and the gap
is small. Also: Darren Waller signed with Carolina 2026-08-12 and is the top
trending add league-wide by an order of magnitude, but he is **not in ESPN's
player pool at all**, so he cannot be drafted through the tool — re-check
nearer the draft.

Seven adjustments carry `expires` dates (Nacua 9/8, Jacobs 9/20,
McCaffrey/Love/Jefferson/Tyson 9/15, Olave 9/30) and must be re-verified in the
final 48 hours rather than trusted stale.

## 2026-08-14 — draft date set; survival model rebuilt on measurement

Draft confirmed for **2026-08-29 19:00 ET**, 15 days out. Set in league.yaml.

### The survival model was worse than a coin flip

Checked the engine's core output — "will he still be there at my next pick" —
against five seasons of real drafts for the first time. Brier skill **-0.042**:
worse than always guessing the base rate. Players it gave a 1.4% survival
chance survived **50%** of the time.

Two independent causes, both measured before being fixed:

1. **Keepers were treated as available.** They appear in the pick log at the
   round they cost their owner, but are off the board from pick 1. Leaving them
   in made the best available player appear to survive half of all 12-pick
   windows, which masked the real shape of the curve.
2. **A marginal statistic used as a process parameter.** The calibration
   measures sd(consensus ADP − actual pick); fed straight into an argmin over
   candidates it concentrates removal onto the top of the board far more
   tightly than real drafts do. Fitting the scale against the observed survival
   curve gives **3.5**, cutting curve RMSE from 0.237 to 0.085.

Brier skill now **+0.239**, and reported probabilities pass through a fitted
correction, so a displayed 40% means 40%.

A test asserting the 1.01 "almost never" lasts to pick 10 turned out to encode
intuition rather than data — this league's real rate is near 40%, because
consensus ADP is redraft-based while keepers scramble the top of the board.

### Opponent model — honest negative result

Built `draft/opponents.py` fitting each manager's positional timing. On
next-pick prediction it beats generic ADP by 0.9pp against a 1.6pp standard
error: **noise, not signal**. It earns its place through survival calibration,
not pick prediction. Its per-manager reach term was removed after measuring as
exactly inert — a scalar bias shifts every candidate equally inside one pick and
cannot change which player is taken.

### Keeper forecasting

Ten of twelve keepers remain undeclared, and they matter more than anything
else. But they are predictable: a team keeps whoever gives the most surplus, and
we have both the rosters (ESPN) and the round each player cost (league history).

**Our own keeper: Travis Etienne Jr., round-8 cost, surplus +47.6 (91%).**
Highest-value single decision on the board.

Also predicted: Jaxon Smith-Njigba kept ~52% by "Njigba's in Paris" — he is one
of our scouted targets, so the pick-6 plan must branch on it.

`ffh draft scenarios` now samples keeper sets across hundreds of drafts so
availability integrates over that uncertainty rather than assuming one world.

### Three simulator bugs found building the scenario engine

- Truncating the candidate window before filtering it. Late in a draft the top
  of the board by VORP is entirely kickers and defenses, so the window filtered
  to nothing and the fallback drafted them anyway — rosters with 4.5 defenses.
- Once starting slots fill, every pick scores a flat zero gain, so ties broke
  toward raw VORP, which is always a streamer. Now broken by upside weighted by
  how many of the position you start.
- Position limits allowed 3 QB and 3 TE in a league that starts one of each.

Roster shape now comes out RB 6.7 / WR 5.9 / TE 1.4 / QB 1.2 / D/ST 1.0 / K 0.8.

### Live draft path verified

Dry-ran the war-room flow: logged five opponent picks, got a recommendation on
the clock at pick 6, logged our pick, confirmed roster tracking and next-pick
arithmetic, then undid it and confirmed state restored. Works.

**Open:** ten undeclared keepers. The 26 research entries were written
2026-08-13, ~16 days before the draft — camp injury calls that old must be
re-verified in the final 48 hours. `ffh prep` now flags them by age.

---

## 2026-08-27 — article sweep, and two model bugs it exposed

Draft is 2026-08-29 19:00 ET. Full data refresh first: cache cleared, `ffh prep`,
`ffh research run` (calibration regenerated — noise now `5.65 + 0.1612 * pick`,
measured on 766 picks).

### The sweep

Two weeks of coverage (8/13–8/27) across ESPN, Yahoo, CBS/Eisenberg, PFF,
FantasyPros, Footballguys, Draft Sharks, NBC and team beats → 37 adjustments,
13 new players and 24 revisions, all dated, sourced and expiring. Targets to 27,
avoid to 17. Written up in `research/2026-08-27-article-sweep.md`.

Biggest single correction: **Harold Fannin Jr. TE47 → TE85**. Our mock had been
handing him to us at picks 54 and 67; he missed the offseason to groin surgery,
was cleared only mid-July, and Watson is beating out the QB he had rapport with.
Mirror of it: **George Kittle TE86 → TE55**, off PUP 8/25 ahead of schedule with
Pearsall out for the year. The pick-54 slot swapped occupants cleanly.

Also: **Puka Nacua got worse** (PFF 8/27 — still not practising, Week 1 unclear)
and he is live at our pick 6. **Josh Jacobs** — Packers GM said 8/26 they are
"preparing" for a suspension. **Jahmyr Gibbs is holding in** and was held out of
the preseason opener.

### Two bugs

**1. `_risk_sign` was a step function at replacement level.** Half the sweep
came out backwards — Jordan Mason marked *up* 12% fell 46 ranks; McLaurin marked
*down* 10% rose 27. `1.0 if vorp > 0 else 0.25` quadrupled the volatility charge
the instant a player crossed zero, a ~14-point discontinuity. Most of the board
sits within a few points of replacement, so the cliff was reversing the sign of
real research at scale. Replaced with a logistic ramp over ±25 points.
`test_a_better_projection_never_lowers_board_value` was confirmed to fail
against the old code before the fix landed.

**2. Three bugs in `simulate.py`, found via a pick-cost curve that inverted**
(a 13th-rounder priced above an 8th). K and D/ST are mandatory *starting* slots
but were drafted in only 17%/42% of runs; the `0.15 * stdev` bench bonus was
ungated and bought 2.7 QBs a draft in a one-QB league; and the candidate window
was truncated before it was filtered. Fixing them cut the standard error 5x
(2.5 → 0.5) and made the curve monotonic. The measured result — **picks after
round 5 are worth ~nothing to a starting lineup** — is now trustworthy and is
the most reusable number we have for in-season trades.

### Pick ownership

`DraftState.my_pick_numbers()` derived our picks from our draft *slot* by snake
math, so any traded pick silently mismeasured every survival probability for the
whole draft. Now read from `DraftMeta.pick_owner` off every ESPN schedule row.
It proved itself within hours: ESPN now shows **12 picks have changed hands, four
of them ours** — we swapped R7/R8 with The Juice is in WWE boy and pick at 76
and 93, not 78 and 91.

### The trade

Give R2 (19) + R5 (54), get R1 (9) + R9 (99). **Counter to keep pick 54.**
As offered +4.6 ± 0.8 VORP pts (55% of worlds); keeping 54 and sending any late
pick instead, +16.6 ± 0.9 (72%), with the independent historical value curve
agreeing at +20.0. Verdict unchanged before and after the sweep.
`research/2026-08-26-trade-eval.md`.

### New tooling

`ffh draft trade --give/--get` prices a pick trade two independent ways.
`ffh draft plan --build` precomputes 1500 drafts into
`research/draft-day-plan.json`; `--at <pick>` filters it by who is actually gone
and ranks the rest in **0.02 ms**, so draft-day advice is a lookup rather than a
simulation. `ffh draft recommend` measured at 2.0s, fast enough on the clock.

**Open:** `research/draft-plan.md` still needs rebuilding against the swept board.
