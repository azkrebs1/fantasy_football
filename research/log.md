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

---

## 2026-08-28 — draft-prep, and an intensive validation pass

Two days out (draft is **2026-08-30 16:00**, per ESPN `draftSettings.date` —
`research/draft-plan.md` still says the 29th and is wrong). The prep half found
that the keeper picture had moved a long way; the validation half found two
real model defects and measured, for the first time, where the edge actually
comes from.

### Keepers moved, and one of them is the biggest board change of the preseason

ESPN now reserves **seven** keeper picks, up from four on 8/26. ESPN never says
*who*, but it says which round, and that plus the team's roster plus the 2025
draft rounds pins the player: filter each roster to players whose derived cost
round equals the reserved round. That left **exactly one candidate for five of
the seven**, and the surplus-maximising choice of two for a sixth.

| team | reserved | keeper | how |
|---|---|---|---|
| Njigba's in Paris | R2 (20) | **Jaxon Smith-Njigba** | unique |
| Lickin' Pickens | R3 (35) | George Pickens | unique, already known |
| Cock and ball Torture | R4 (46) | **Rashee Rice** | 2 candidates, Rice by ~40 pts |
| The Juice is in WWE boy | R7 (78) | Cam Skattebo | unique, already known |
| Njigba's Kryptonite | R7 (80) | **Jameson Williams** | unique |
| hAberZ (us) | R8 (93) | Travis Etienne Jr. | unique on value |
| Jeanty in a Bottle | R13 (145) | **Bucky Irving** | unique, and forecast agreed |

Two things matter here far more than the rest:

- **Smith-Njigba is board rank #4 (VORP 112.8) and is off the board from pick
  1.** A genuine first-round talent leaves the pool entirely, which pulls the
  top of our range up.
- **Quinshon Judkins is NOT a keeper.** Cock and ball Torture's reservation
  moved from R9 to R4, so the player we had recorded at a 9th is back in the
  pool at board rank 38 and is live at our picks.

`ffh draft forecast-keepers` named the **wrong player for three of these
teams**. It ranks by surplus and ignores the reserved round; the reserved round
is the stronger evidence and it wins. That is now written into
`config/keepers.yaml` so nobody re-derives it the lazy way.

**The keeper deadline is 2026-08-29 12:00 — the day before the draft**, and
ESPN says `keeperCount: 1`, so there are no multi-keeper exceptions. Four teams
had still not declared. **The plan must be rebuilt after the deadline passes.**

### Defect 1 — the survival calibration curve was non-monotone

`calibration.survival_calibration` maps raw simulated survival onto observed
rates. It is fitted by binning predictions and reading the observed rate off
each bin — and with a few hundred historical picks over ten bins, the middle
bins hold n around 60. That is easily enough noise to invert two neighbours,
and it had:

```
raw 0.140 -> reported 0.446
raw 0.353 -> reported 0.284     <- lower, from a higher raw probability
```

Over raw 0.15–0.35 the reported survival **fell as raw survival rose**, 21
inversions across the range. A player the simulation thought 2.5x more likely
to last was reported 16 points *less* likely to. `recommend()` accumulates
`remaining * survival * marginal` down each position to work out what it
expects to still be there next turn, so this mis-ranked the alternatives and
corrupted VONA — in exactly the band where "reach now or wait?" is a live
question rather than an obvious one.

Same family as the `_risk_sign` cliff: a monotone relationship stored in a form
that let noise reverse it. Fixed with **isotonic regression** (pool adjacent
violators, weighted by bin count), applied both at fit time in
`history/report.py` and on read in `calibration.py`, so a curve generated
before the fix cannot reintroduce it. Guarded by
`test_a_higher_raw_survival_never_reports_a_lower_one`. Calibration re-fitted;
the three inverted bins now pool to 0.349, which is honest — the model has no
resolution in that band, and flat beats inverted.

### Defect 2 — the live engine was throwing away who picks next

`simulate_availability` passed `team_id=None` and a **fresh empty roster** for
every intervening pick. During a live draft we always know both: ESPN's
schedule says who owns pick 20, and the picks already made say what is on their
roster. Measured over five seasons of real drafts:

| information the model has | Brier | skill |
|---|---|---|
| team-blind (what shipped) | 0.1154 | 0.2579 |
| + knows **who** picks | 0.1153 | 0.2585 |
| + knows **what they already hold** | **0.1141** | **0.2660** |

Knowing who picks is worth **nothing** (+0.0006) — consistent with the
opponent-model sweep below. Knowing their roster is worth a real if modest
gain, and it does something the Brier number understates: it pulls the
0.25–0.55 band of the calibration curve almost exactly onto the diagonal
(predicted 0.450 → actual 0.453, against 0.446 → 0.383 before). That is the
decision-relevant band. Shipped, with the team-blind path kept as the fallback
for an ESPN outage. Guarded by
`test_survival_reads_what_the_field_already_holds`.

Keepers are seeded into team rosters too, deduped by player id so they are not
double-counted once ESPN starts publishing keepers as ordinary pick rows.

### The opponent profile layer is not earning its keep

`tune_and_evaluate` had been **raising TypeError on first call** — it swept a
`reach_weight` that `OpponentModel` no longer accepts — so this had gone
unmeasured. Fixed, and the answer is unflattering:

| model | top1 | top5 | median rank |
|---|---|---|---|
| generic (ADP only) | 0.080 | 0.271 | 10.0 |
| best calibrated (pos=6) | 0.083 | **0.280** | 10.0 |

+0.9pp of top-5 across 792 picks is well inside one standard error. The
auto-enable threshold is `improvement > 0.005`, which this clears on noise —
worth tightening, but it is a small term and I have left it alone two days out.
Predicting *which* player a manager takes is close to hopeless (top-1 8%); the
aggregate is what matters, and that is what the survival work above measures.

### Where the edge actually is — 30 paired mock drafts

The question worth answering: does tracking who is gone and shaping the roster
around what is left actually beat a printed cheat sheet? Four policies, same
board, same opponents, **paired seeds**, from our real slot with our real
traded picks. `scripts/validate_draft_day.py`.

| policy | VORP lineup | vs cheat sheet | t | realised | s/pick |
|---|---|---|---|---|---|
| cheatsheet (best available) | 271.6 | — | — | 1872 | 0.002 |
| plan (stored, filtered) | 289.4 | **+17.8** | 5.6 | 1858 | 0.008 |
| plan + live roster | 294.1 | **+22.5** | 8.4 | 1941 | 0.010 |
| live engine | 289.3 | **+17.6** | 6.8 | **2074** | 0.58 |

- **All three beat the cheat sheet decisively.** +18 to +22 starting-lineup
  points at t = 5.6–8.4. The thesis holds: the edge is not the projections, it
  is conditioning on who is gone and on the roster we hold.
- **Re-scoring the stored plan against our actual roster is worth +4.7 more**,
  and won 100% of paired worlds. The stored `mean_gain` is averaged over the
  rosters we happened to have in simulation, which is the right prior the night
  before and the wrong number on the clock. Shipped: `advise()` now takes
  `my_roster`, and `ffh draft plan --at` passes it.
- **`realised` is the honest column** — decisions still made on projections,
  but the roster scored on a *sampled* outcome, `N(blended, stdev)` per player.
  There the live engine pulls clearly ahead (+202) and the plain plan is no
  better than the cheat sheet. Its upside term is doing real work the plan's
  point estimates miss. Caveat: scoring an optimal lineup against sampled
  outcomes rewards variance more than a real season does, so read the direction
  and not the magnitude.
- Conclusion for draft day: **run both.** The plan is the fast, deep answer to
  "who helps this roster most now"; `recommend` prices fresh survival and late
  upside. They agree in rounds 1–3 (53–67% identical) and diverge later, which
  is where the disagreement is informative rather than alarming.

**What this experiment cannot tell us:** every policy decides on, and is scored
against, the same board. It measures the decision procedure, not the
projections. We are not claiming an edge over ESPN's numbers and this does not
test for one.

### Stress test — what happens when the draft does not go to plan

The head-to-head above runs opponents at their measured ADP noise, which is the
world the plan was simulated in. That flatters a precomputed plan. So the same
experiment again with **opponent noise doubled** — a league drafting far more
erratically than history says it does — over 20 paired worlds:

| policy | vs cheat sheet | t | realised |
|---|---|---|---|
| plan (stored, filtered) | +6.6 | 1.2 | 1944 |
| **plan + live roster** | **+16.2** | **3.9** | 1966 |
| live engine | +3.5 | 0.5 | 2044 |

This is the most useful result of the day. **The plain stored plan largely
stops working** when the board breaks unexpectedly (+17.8 → +6.6, no longer
distinguishable from the cheat sheet), because `mean_gain` is a frozen average
over worlds that no longer resemble this one. **Re-scoring against the roster we
actually hold is what keeps it robust** (+22.5 → +16.2, still significant): it
recomputes value from the real state instead of trusting the stored average.

The live engine degrades too (+17.6 → +3.5) — its survival model is also
mis-specified when the noise it was fitted to doubles.

So the roster-aware path is not a marginal refinement, it is the thing that
makes a precomputed plan safe to lean on. It is now the default in
`ffh draft plan --at`.

### Draft-day readiness — no simulation on the clock

Measured end to end, with five picks logged:

- `DraftPlan.advise()` lookup: **0.010 ms**. Roster-aware re-score: **0.81 ms**.
- Plan load: 0.01 s. Board build: 0.35 s (cached).
- `ffh draft recommend`: about 0.58 s a pick — the expensive thing was never
  the recommendation, it was the depth behind it, and the plan has already paid
  for that.

So nothing is simulated while the clock runs. Picks land in
`data/draft_log.json` (manual, overrides ESPN) or come from ESPN's draft
detail; everything downstream conditions on them. Verified: logging 5 picks
correctly removed them from `plan --at 6`, and `plan --at` now falls back to
the manual log if ESPN is unreachable rather than silently showing the
unconditioned prior.

**New: `ffh draft room`** — the who's-left view, pure arithmetic, no
simulation. Shows which teams pick before our next turn, what starting slots
they still have to fill, how many players remain in each tier, and whether a
run is underway. Demand above supply at a position is a run that has not
happened yet. This is the half of the edge that has nothing to do with
projections and it had no command.

**New: staleness guard.** `ffh draft plan` warns if the stored plan's keeper set
differs from the current one. Compared by player id, not file mtime, so editing
a comment in `keepers.yaml` does not cry wolf on the day it matters.

### Open

- Rebuild the plan after the keeper deadline (2026-08-29 12:00). Four teams
  undeclared; `forecast-keepers` puts Drake Maye on Chase Brown at a 4th, and
  Chase Brown is board rank 12 — the only undeclared one that would move our
  first two picks.
- The `use_profiles` auto-enable threshold (0.005 top-5) is looser than the
  measurement noise. Tighten after the draft, not before.
- `research/draft-plan.md` rebuilt for the new keeper set; its round-1 branch
  had been pointing at Smith-Njigba, who is now never available.

---

## 2026-08-28 (later) — a rename ate our own keeper, and ESPN reads go live

Two follow-ups from the user: confirming Etienne is our keeper, and asking that
every run pull fresh from ESPN. The first turned out to be a bug report.

### Our own keeper was off the board but not on our roster

Confirming Etienne surfaced that `state.my_roster` was **empty** before the
draft and team 11 was missing from `state.team_positions` entirely, while the
other seven keepers seeded fine.

Cause: **ESPN team 11 was renamed from "hAberZ" to "hAZy ipa"**, hours before
the draft. Every call site resolved keeper entries by mapping `entry.team`
through a name dictionary, so our own declaration stopped matching — silently.

The consequences were asymmetric and easy to miss. Etienne was still correctly
removed from the draft board, because that path reads keepers.yaml alone and
never needs a team id. What broke was the *other* direction: he was not counted
onto our roster, so

- `ffh draft room` reported our unfilled starting slots as **RB 2** when we
  already owned a starting back, and
- the roster-aware `plan --at` re-scoring — the thing measured yesterday as
  what makes the plan robust — was conditioning on an empty roster, biasing
  our first pick toward taking another running back.

Fixed three ways:

1. `keepers.resolve_team_ids` resolves by explicit `team_id` first, then
   `is_me` against `league.my_team_id`, and only then by name — and **logs a
   warning** for anything it cannot match instead of dropping it. All three
   name-matching call sites in `cli.py` now use it.
2. `KeeperEntry` gained a `team_id` field and every block in
   `config/keepers.yaml` now pins one. Names are display-only.
3. `_seed_keeper_rosters` appends our own keeper to `state.my_roster`. A keeper
   is a player you already own; he is not in `picks` because ESPN has reserved
   the pick rather than spent it, so the ordinary pick loop never sees him.

Verified: `my_roster: [Travis Etienne Jr. (RB)]`, all 8 teams seeded, and the
room view now reads `we hold: RB 1` / needs `RB 1`. Guarded by
`test_a_renamed_team_does_not_lose_its_keeper`.

The general lesson is already in CLAUDE.md as its own entry: **match teams by
id, never by name.** This league has renamed our team three times in a
fortnight.

### Every ESPN read is now live

`data.cache_ttl_seconds: 900` -> **0**, at the user's request, and it is clearly
right for this week: three keepers were declared, a fourth changed rounds and a
team was renamed all inside 48 hours, so a 15-minute cache meant a run could
quietly answer from before any of it.

Scope check before making the change — this TTL governs **only** the ESPN
client. nflverse history keeps its own 7-day TTL, the Sleeper player DB 24h,
preseason box scores 6h. So this does *not* re-download ~25MB of static data
every run.

Two supporting changes, because "always fresh" must not mean "breaks when the
wifi does":

- `_get` now falls back to the cached copy on a **network error only**, logging
  how old it is. Auth failures and 404s still raise — those are configuration
  faults and hiding them behind a stale board would be worse.
- Responses are now written to disk **even when `use_cache=False`**. That flag
  means "don't show me a stale answer", not "keep no copy" — and the live-draft
  poll, which passes it, is precisely the call that most needs a last-known-good
  copy if the connection drops.

Cost, measured end to end on live data: `draft status` 2.04s, `draft room`
2.39s, `plan --at 6` 2.03s, `draft recommend` 2.55s. Against a 90-second pick
clock that is free, and roughly 2s of each is Python startup rather than the
fetch.

### Two more things the keeper confirmation exposed

Chasing the rename bug turned up two related errors in how our own keeper was
modelled, both of which had been there since the plan was first built.

**We were planning a pick we never make.** ESPN reserves pick 93 for our
keeper. `picks_for(11)` returns it, so `state.own_picks` and the plan's
`my_picks` both treated it as a live selection — 17 of them, when we only make
16. That cost twice: the plan worked out a fallback ladder for a pick that will
be spent automatically on Etienne, and worse, every survival question between
picks 76 and 102 was measured against a turn at 93 that never happens. That is
the longest gap on our board (16 picks) and the engine was pricing it as two
short ones. `build_state` and `ffh draft plan --build` now subtract our own
keeper-reserved picks from the usable set.

**Every simulated draft started from an empty roster.** `build_plan` began each
of its 4000 worlds with `my_roster = []`, so `mean_gain` measured what a
candidate adds to a team owning nobody — when we actually start owning a
starting running back. That systematically overstated what another back is
worth at our early picks, which is precisely the bias the plan exists to avoid.
It now seeds `my_roster` and `pos_counts` from the `is_me` keeper verdicts.

Neither affects who is off the board — that path reads keepers.yaml directly
and never needed a team id, which is why the whole cluster stayed invisible.
What they affected was the value we placed on our own picks. Plan rebuilt at
4000 runs with both corrected.

---

## 2026-08-30 — draft day: keepers settled, and the plan turned out to be half a plan

Draft is today at 16:00. The keeper deadline passed yesterday at noon, so this
pass was meant to be a reconciliation and a rebuild. It found four things, two
of them serious.

### ESPN hands you the keepers once the deadline passes

Before the deadline, identifying keepers is inference: ESPN reserves the *pick*
a keeper costs but never names the player, so you filter each roster to the
players whose derived cost round matches the reserved round and hope it is
unique. On 08-28 that left a genuine ambiguity at one team and the
surplus-ranking forecast named the wrong player for three others.

After the deadline it is not inference at all. **ESPN clears every roster down
to the kept player.** `ffh league teams` now shows exactly one player per team,
and two teams with none. Cross-checked against the reserved rounds — a
completely separate endpoint — all twelve agree exactly: every rostered
player's derived cost round equals the round reserved, and the two teams with
no reservation have empty rosters. 12/12 across two independent sources.

Ten keepers, up from the eight we carried in. Three are new and all three
mattered:

| | player | team | cost | effect |
|---|---|---|---|---|
| NEW | Chase Brown | Drake Maye | R4 | VORP 78.1 — was our pick-19 default |
| NEW | Chris Olave | Martin Luther King Jr. | R6 | VORP 50.1 — was our pick-30 name |
| NEW | Tyler Warren | Winter Soldiers | R6 | was our pick-43 TE fallback |

And one correction: **Luther Burden III is not a keeper.** He was declared to
us verbally on 08-26, was never reserved on ESPN, and on draft day that team's
roster holds Chris Olave alone with their reservation moved to R6 — exactly
Olave's derived cost. The verbal report was simply wrong. The `cost_round: 11`
pin that had been added to protect it is gone; Olave's round derives correctly
from history and needs no override. Rashee Rice, the one real inference in the
08-28 file, is confirmed.

So the pre-deadline plan routed three separate picks at players who cannot be
drafted. `research/draft-plan.md` has been rewritten against the new board.

### Lineup gain goes flat once our starters are full

This is the important one, and it was invisible until the board got thinner.

`mean_gain` is a starting-lineup delta measured in VORP space, so a
replacement-level player adds exactly **0** by construction. Measured against
the roster we would realistically hold at each of our picks:

| our pick | roster | roster-aware gain | stored prior |
|---|---|---|---|
| 43 | 4 | **21.2** | 19.5 |
| 54 | 5 | **15.1** | 10.0 |
| 67 | 6 | 5.1 | 4.4 |
| **76** | **7** | **0.00** | **0.00** |
| **102** | **8** | **0.00** | **0.00** |

Two facts that are easy to conflate. **From 76 on nothing discriminates** — not
the stored prior and not the roster-aware path — because our starting slots are
full and everyone left is at or below replacement; the ordering is arbitrary.
But **between 43 and 67 the roster conditioning finds value the stored prior
has already zeroed** (Josh Jacobs 21.2 against a stored 0.00 at 43), and that
gap is the whole reason the two policies score so differently below.

A trap worth recording: testing this with a one-player roster makes pick 76
look like it discriminates, because most starting slots are still empty and
almost anyone scores well. Use a realistic roster.

Measured over 30 paired mock drafts against a static best-available cheat sheet,
on the final board:

| policy | nominal | noise x2 |
|---|---|---|
| stored plan | +4.6 (t=1.9) | **−4.8 (t=−1.1) — worse than a cheat sheet** |
| **roster-aware plan** | **+17.1 (t=7.7)** | **+9.3 (t=2.4) — only survivor** |
| live engine | +18.4 (t=4.4) | +7.7 (t=1.4) |

Run again with `--noise-mult 2` — opponents twice as erratic as history says —
the stored ordering does not merely degrade, it goes **negative**: following it
is worse than taking best-available. The roster-aware path is the only policy
that stays significant. On *realised* sampled outcomes the engine still leads
(2020 against 1940), so its upside term is doing real work that VORP-space
lineup points do not capture.

The headline we had been carrying — filtered plan +17.8, roster-aware +22.5 —
was measured on the 08-28 board and does not reproduce on this one. It was
never robust to a board with less value left late. **All of the edge is now in
the roster conditioning and in the engine**, which is what the war room was
rebuilt around.

`/api/draft/warroom` now reports `discriminating: false` per pick (top gain
<= 1.0 or spread <= 1.0) and the UI prints "use the engine" rather than naming
a player it has no basis for preferring. Reading row 1 off a flat column is
inventing a preference the model does not hold.

### A false lead, recorded so it is not chased again

The first suspect for the weak plan number was the benchmark: `validate_draft_day.py`
took `meta.picks_for(my_team_id)` raw, while `build_state` and `plan --build`
both subtract our keeper-reserved pick. So it simulated us selecting at 93 — a
pick the plan has no entry for, sending `_nearest(93)` to pick 102's marginals.
That is a real harness bug and it is fixed. **It was also worth almost nothing:
+5.2 -> +4.6.** The cause was the flat column above, not the bookkeeping.

### Two on-the-clock bugs in the war room itself

**`read_room` measured its window to `next_pick_for_me()`.** While you are on
the clock that IS the pick you are making, so `range(current_pick, our_next)`
is empty and the room reported "nothing pending" — no incoming demand, no
positional runs — at the one moment the question matters. It reads
`target_pick()` now, which is the same fix the survival model already carries.
Guarded by `test_the_room_reads_ahead_while_on_the_clock`.

**`p_available` was being read as "survives to your next pick".** It is
P(on the board AT that pick). Before our turn that is the right thing to plan
around, and ranking a future pick by raw gain instead headlines players who are
almost never there — at pick 6 it recommended Bijan Robinson, available in 2%
of drafts. Picks still ahead of us are ranked by `expected_gain`
(= gain × `p_available`) now. On the clock the prior is superseded by fact —
everyone still listed is demonstrably there — so the live pick ranks by raw
gain and the UI switches and relabels automatically.

Related: roster-aware re-scoring is right for the pick you are making and wrong
for every pick after it, because by your next turn the roster has grown by
exactly the pick you are about to make. Applied to pick 30 it rated Javonte
Williams 71.6 against a stored prior of 28.5, purely because it assumed we
still owned one running back. `my_roster` is passed for the live pick only.

### The war room

`ffh serve` is now the primary instrument rather than the CLI. One endpoint,
`/api/draft/warroom`, returns state + plan advice for our next three picks +
the room read in a single call with **no simulation anywhere in the path**; the
page polls it every 5 seconds by default so the answer is on screen before it
is our turn. The ~2s cost is the live ESPN read, which is why it polls in the
background instead of fetching when you land on the clock. The live engine
loads separately, never blocks the render, and only runs when it is actually
our turn — comparing its answer for the current pick against the plan's read of
a *future* pick is meaningless, and it "disagreed" by naming a 1%-available
player before this was fixed.

Also: `healthcheck` requested only `mSettings`, which carries no `teams` array,
so `ffh doctor` reported "None teams" on a perfectly healthy league. It reads
`settings.size` as a fallback now. And `config/league.yaml` had the draft a day
early (the 29th at 19:00); ESPN's own `draftSettings.date` says 2026-08-30
16:00 and is the source of truth.

---

## 2026-08-30 (afternoon) — validating against outside rankings, and the bug it found

The morning pass fixed the keepers and rebuilt the war room. This pass was
meant to be pure measurement: check the board against ESPN and against
third-party rankings, re-run the historical evals, and tidy up. The measurement
found a real defect in the projection blend, which is now fixed and the plan
rebuilt a second time.

### ADP genuinely predicts this league, and the residual has the right shape

Five seasons of real drafts joined to consensus ADP, keepers removed, 772
picks:

| season | n | spearman(ADP, actual) | MAE | sd | sd picks 1-60 | sd 61+ |
|---|---|---|---|---|---|---|
| 2021 | 148 | +0.940 | 12.8 | 18.2 | 7.9 | 22.3 |
| 2022 | 137 | +0.939 | 13.3 | 19.9 | 11.9 | 23.0 |
| 2023 | 160 | +0.944 | 15.0 | 21.6 | 11.3 | 24.1 |
| 2024 | 161 | +0.936 | 14.7 | 21.0 | 11.6 | 24.3 |
| 2025 | 166 | +0.945 | 14.4 | 19.7 | 7.9 | 23.2 |

Remarkably stable, and the residual widens from ~8-12 picks early to ~23 late,
which is the shape `calibration.adp_deviation` already stores (3.4 at pick 1,
15.1 at 48, 22.6 at 96). The survival layer's central assumption is sound. If
that correlation ever falls much below 0.9, refit before trusting anything
downstream.

Positionally this league takes **kickers ~18 picks later** than consensus
(median reach -18.2) and **QBs ~6 later** (-6.4); WR and TE go about at
consensus. The kicker number independently confirms the K/D-ST board defect.

### On real outcomes, nothing clearly beats best-available

`ffh research backtest`, 40 runs a side from slot 6 over 2021-2025, scored on
what players actually did rather than on the projections they were drafted
from: vorp 1485 (+1.7% vs bpa), bpa 1459, need 1450 (-0.6%), vona 1444 (-1.1%).
Season spread is ~100 points, so everything under ~3% is noise, and all four
are inside it.

Worth keeping in proportion rather than explaining away. The harness's
opponents follow ADP, which structurally favours best-available, so this is
"VONA is not proven better", not "VONA is worse". But it does bound the
headline: **+17 VORP-space lineup points against projections is not +17 real
points.** The projections are the binding constraint.

### The prior season was being read as a total, and it buried the injured

Comparing our board to ESPN's own rank and to a third-party consensus top 50
turned up a class of players we had 50+ ranks too low, all receivers and
quarterbacks. The adjustments were not the cause — they are bounded 0.9-1.12
and Nabers even carried an *upgrade*. Nor was half-PPR: rebuilding at 1.0 PPR
moved the affected receivers by only +1 to +9, and some moved down.

The cause was `prior_points` being a season TOTAL:

| player | 2025 games | 2025 pts | per game | ESPN 2026 proj |
|---|---|---|---|---|
| Malik Nabers | **4** | 48.1 | **12.0** | 202.7 |
| Garrett Wilson | 7 | 81.5 | 11.6 | 199.4 |
| Rashee Rice | 8 | 121.6 | 15.2 | 214.2 |
| Justin Jefferson | 17 | 159.5 | 9.4 | 238.3 |

Blending a total scores *availability*, not production — and ESPN's projection
has already priced the injury, so it was a double count. Nabers at his 2025
rate over a full season is ~204, almost exactly what ESPN projects; the raw
total dragged his blend to 159.8, VORP to -0.5, and his board rank to 87
against ESPN 33, consensus 27, ADP 34.

Jefferson is the control that proves it is not simply "boost injured players":
17 games at 9.4/gm, low on *rate*, and he does not move.

Fixed in `_prior_rate_adjusted` behind `model.prior_season_rate_adjusted`:
extrapolate the rate to a full season, and shrink the weight by games played
(`games / (games + 6)`) so four games cannot carry a season's authority. Games
come from ESPN's own `statId 210`, already on every stat line — verified
against nflverse for 2025 (Nabers 4, Wilson 8, Nacua 16, Jefferson 17).

Measured against two yardsticks it was **not** tuned on, 10 of 11 improved and
one was flat:

| | before | after |
|---|---|---|
| ESPN WR top 40 spearman | 0.883 | **0.940** |
| ESPN QB top 40 spearman | 0.897 | **0.968** |
| ESPN RB top 40 spearman | 0.930 | 0.950 |
| ESPN TE top 40 spearman | 0.958 | 0.969 |
| consensus top 50 spearman | 0.724 | **0.813** |
| consensus mean rank error | 13.1 | **9.1 ranks** |

### A methodological trap worth not repeating

The first pass measured within-position agreement with ESPN over the *whole*
list and got WR +0.959, which reads as near-perfect and is nearly meaningless:
across 257 receivers, ordering WR1 above WR200 is trivial, so a 54-rank miss on
a top-30 name barely registers. That number hid the Nabers defect completely.
Cut to ESPN's top 40 at the position, the same comparison reads 0.883. **Always
restrict a ranking comparison to the part of the board that decides picks.**

### What the fix changed about the plan

Rebuilt at 4000 runs. Two strategy changes worth knowing:

- **Quarterback moved from round 6 to round 10.** QB gain at pick 67 is now 0.0
  and 15.4 at pick 115, because repricing the QBs who missed 2025 deepened the
  pool. Five startable arms are 84-98% available at 115. The 08-28 plan said
  "take a QB at 67" and that is now wrong.
- **Malik Nabers is a live target at 19 or 30** (99% / 24% available) where he
  was previously unreachable at board rank 87.

Unchanged and still the sharpest date on the board: **George Kittle is 100%
available through pick 43, 86% at 54, and 0% by 67.**

### Two things left as findings rather than changes

- **The raw board over-ranks K and D/ST** — five in the top 50 against ESPN's
  zero, and this league drafts kickers 18 picks later than even consensus. The
  plan and engine are unaffected (they rank by lineup marginal value, and
  surface no K/D-ST before picks 187/198), so rather than special-casing VORP
  the Board tab now shows a **reach column** (ADP minus board rank, amber at
  25+) so the gap is visible where a human might act on it.
- **Javonte Williams is our biggest over-ranking**: our ~RB9 against ESPN 32
  and consensus 39 (RB14), and he faded from RB8 to RB25 across last season.
  Left alone — it is a judgement call, not a defect — but recorded in the
  war-room skill so it gets said out loud if the plan calls him at 19.

### And fixing the board exposed a second, worse bug in the engine

Re-validating after the prior-season fix, the live engine collapsed to **-45.1
against a static cheat sheet (t = -9.3, a 3% win rate)**, having been +18.4.
It was taking **Josh Allen at pick 6 in 100% of drafts.**

`recommend()` called `marginal_value(...)` with no scorer, so its marginals were
RAW lineup points — the only place in the codebase still doing that, while the
mock, the plan and the scenario engine all pass `VORP_SCORER`. Raw totals are
dominated by the ~110-point spread between quarterbacks, which every team pays
regardless and no draft decision controls. `VORP_SCORER` exists for exactly this
failure and its docstring already named the symptom: raw scoring "made the
greedy take Josh Allen (368 raw, 67 over replacement) ahead of Bijan Robinson
(320 raw, 133 over replacement) at every single pick 6". The mock was fixed at
the time. The engine was not.

Why it stayed latent for so long is the interesting part. `next_best[pos]` is
computed over the top `pool_size` of the board only. While several quarterbacks
sat inside that window they cancelled each other out and no single one looked
scarce. The moment exactly ONE did, his VONA collapsed to
`(1 - survival) * marginal` — and on a raw marginal of ~368, even a 2% chance of
losing him is worth 7.7 points, which is enough to buy a quarterback in the
first round.

What pushed the other quarterbacks out of that window was the prior-season fix
itself, which lifted the QBs who had missed 2025 and compressed QB VORP. **A
correct change exposed a latent bug in a different module.** That is the
argument for re-running `scripts/validate_draft_day.py` after any board change,
not only after plan changes — and for reading the `live` row, not just the plan
rows.

Fixed by passing `VORP_SCORER`, guarded by
`test_the_engine_scores_over_replacement_not_raw`, which pins both the scorer
(marginals must equal the VORP-space lineup delta) and the consequence (the top
recommendation from an empty roster must not be a quarterback).

### Final validated state

| policy | vs cheat sheet | t | win rate |
|---|---|---|---|
| stored plan | +10.9 | 3.5 | 80% |
| **roster-aware plan** | **+16.8** | **7.6** | **93%** |
| live engine | +11.3 | 3.1 | 67% |

The stored plan went +4.6 -> +10.9 on the prior-season fix; the engine went
-45.1 -> +11.3 on the scorer fix. All three now clear the baseline, and the
roster-aware read — which is what the war room serves — is the best of them.
