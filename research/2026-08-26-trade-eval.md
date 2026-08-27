# Trade evaluation — give R2 (19) + R5 (54), get R1 (9) + R9 (99)

*Run 2026-08-26, **corrected and re-run 2026-08-27** against live ESPN pick
ownership after the simulator was found to be wrong. Draft is 2026-08-29 19:00 ET. We are hAberZ, team 11, slot 6.*

> **This report reversed.** The first version said *decline*. It was built on a
> mock draft with three bugs that made every pick after round 5 mis-priced and
> inflated the run-to-run spread by 5x. Fixed, the trade prices out **slightly
> positive**, and the counter-offer is worth three times the trade as offered.
> The bugs and the fix are in "What was wrong with the model" below.

## Verdict

**Counter first. Accept as offered if they refuse.**

| | | VORP pts | raw pts | league history | better in |
|---|---|---|---|---|---|
| **Counter** | keep 54, send a late pick instead | **+18.6 ± 0.7** | +31.8 ± 1.2 | **+20.0** | **78%** of worlds |
| **As offered** | give 19 + 54, get 9 + 99 | **+6.2 ± 0.7** | −10.4 ± 1.2 | −5.4 | 58% of worlds |

On the counter the simulation (+18.6) and the independent historical value curve
(+20.0) agree closely — two methods that share no code and no assumptions. On
the trade as offered they straddle zero (+6.2 against −5.4), which is what a
genuine coin flip looks like.

The counter is worth about **three times** the trade as offered, and it is
positive on *both* measures. As offered, the two measures disagree in sign,
which is the honest signal that it is close to a coin flip.

## What to say

> Happy to do it — but I need to keep my 5th. Take my 13th (150) in its place
> and it's done.

It does not matter which late pick you offer. Measured separately, sending the
8th (91), the 9th (102) or the 13th (150) are worth +19.4, +19.0 and +18.9 —
all identical inside the error bars, because **picks after round 5 contribute
essentially nothing to a starting lineup.** Offer the latest one they'll take.

| counter | VORP pts | raw pts |
|---|---|---|
| give 19 + **150** (R13), get 9 + 99 | +18.9 ± 0.5 | +32.3 ± 0.9 |
| give 19 + **102** (R9), get 9 + 99 | +19.0 ± 0.5 | +29.8 ± 0.9 |
| give 19 + **91** (R8), get 9 + 99 | +19.4 ± 0.5 | +30.6 ± 0.9 |
| give 19 only, get 9 (no 9th at all) | +18.6 ± 0.5 | +29.5 ± 0.9 |

That last row is the tell: **pick 99 is worth zero to us.** Dropping it from the
return changes nothing measurable. We already pick at 102, and three picks apart
the mock returns the same players from the same pool. It is a placeholder that
keeps the pick count whole, not consideration.

## What we are actually trading

Two things, and only one of them is real:

| | | worth |
|---|---|---|
| move **19 → 9** | Chase Brown / Derrick Henry → De'Von Achane / CMC | **+19** |
| lose **54** | Jameson Williams (WR t5), our flex | **−13** |
| gain **99** | we already own 102 | **0** |
| | **net as offered** | **+6** |

Pick 54 is not filler — it is the pick that has been returning our starting WR3.
That is the entire cost of the deal, and it is why protecting it triples the
value.

**The move up is smaller than it looks.** Measured over five seasons, picks 6
and 9 in this league return *the same* expected points — 190.2 each. Keepers
strip the elite tier before pick 1 (`CLAUDE.md`: "Keepers are off the board from
pick 1"), so the board from roughly pick 4 to pick 20 is one long flat shelf.
Summing board VORP naively prices this trade at +25.2 by assuming a cliff that
is not there.

## What a pick is actually worth here

Drop exactly one pick from our set, change nothing else, 8000 paired drafts each:

| drop | round | raw cost | VORP cost |
|---|---|---|---|
| 19 | 2 | −76.6 ± 0.9 | −56.7 ± 0.4 |
| 30 | 3 | −56.9 ± 0.9 | −34.6 ± 0.5 |
| 43 | 4 | −39.4 ± 0.9 | −18.3 ± 0.5 |
| 54 | 5 | −42.9 ± 0.9 | −11.5 ± 0.4 |
| 67 | 6 | −1.1 ± 0.8 | −0.2 ± 0.5 |
| 91 | 8 | −0.4 ± 0.8 | +0.3 ± 0.5 |
| 115 | 10 | −0.0 ± 0.9 | +0.4 ± 0.5 |

**Everything after round 5 is worth approximately nothing to the starting
lineup.** That is the single most useful number in this document, and it holds
for trades all season: your rounds 6-17 are currency you can spend freely.

(Caveat: this measures *starting-lineup* value only. A round-8 pick still buys
injury insurance and a lottery ticket, which this metric cannot see. Don't read
"worth zero" as "give them all away.")

## What was wrong with the model

The first version of this report reported a pick-cost curve that inverted after
round 5 — dropping a **13th**-rounder measured as costing *more* (−22.8) than
dropping an **8th** (−14.9). That is impossible, and it was the thread that
unraveled three real bugs in `draft/simulate.py`:

1. **Mandatory starting slots went unfilled.** K and D/ST are *starting* slots,
   but the mock drafted a kicker in only 17% of runs and a defense in 42%. The
   rest scored a literal zero in those slots. Whether they got filled was close
   to a coin flip worth ~100 points — which was the *dominant* source of
   variance, swamping every real effect.
2. **The bench ceiling bonus drafted backup quarterbacks.** `gain += 0.15 *
   stdev` was applied unconditionally in the late rounds. A QB's raw spread is
   the largest on the board (~129 for Daniel Jones against ~50 for a receiver),
   so it paid ~19 points for a second and third QB whose contribution to a
   one-QB starting lineup is exactly zero. The mock rostered **2.69
   quarterbacks per draft**.
3. **The candidate window was truncated before it was filtered**, which is the
   exact failure `CLAUDE.md` already warns about for the opponent model — it had
   simply never been fixed on our own side of the draft.

Fixed: K/DST are forced when the remaining picks equal the unfilled mandatory
slots; the ceiling bonus is gated on positional depth; candidates are filtered
before truncating. Results:

- QB per draft: **2.69 → 1.68**. K and D/ST: **0.17 / 0.42 → 1.00 / 1.00**.
- Standard error per comparison: **2.5 → 0.5**, a 5x noise reduction.
- The pick-cost curve is monotonic.

Guarded by five new tests, including `test_an_early_pick_is_worth_more_than_a_
late_one`, which is the invariant that caught all three at once.

**Also fixed, and more urgent than the trade:** `DraftState.my_pick_numbers()`
derived our picks from our draft *slot* by snake math. The moment any pick
changes hands that is wrong, and every survival probability in the live engine
is measured against picks we do not own — silently, for the whole draft. Pick
ownership now comes from `DraftMeta.pick_owner`, read from every row of ESPN's
schedule. **This had to be fixed whether or not you do this trade.**

## Two measures, and why they disagree

- **VORP points** — the starting lineup scored over replacement. This is the
  objective the mock actually optimizes, so it is the honest yardstick for
  comparing two rosters.
- **Raw points** — the same lineup at face value. It is what wins games, but it
  is dominated by the ~110-point spread between quarterbacks, which every team
  pays regardless and which no decision in this trade controls.

On the counter they agree (+19 / +32). On the trade as offered they disagree in
sign (+6.0 / −11.4). Treat that disagreement as the finding: as offered, this is
close enough to even that it is not worth arguing over. The counter is not.

**Known limitation:** the greedy picks its QB on VORP, which floors at zero, so
once every remaining QB is below replacement it is nearly indifferent among
them — while the raw metric is not. That is the residue behind the sign
disagreement, and it is not yet fixed.

## Caveats

- ESPN's schedule shows **12 picks have already changed hands**, and four of
  them are ours. Between the first run of this report and the second, a trade
  landed swapping our R7 and R8 with The Juice is in WWE boy: **we now pick at
  76 and 93 instead of 78 and 91.** It is worth approximately nothing (2 picks
  earlier in round 7, 2 later in round 8, in a range where picks price at zero),
  but it is exactly the situation that used to break the live engine silently —
  and it appeared within hours of the fix landing. The numbers above are
  computed against our real pick set.
- The other eight are between Martin Luther King Jr. and Cock and ball Torture,
  who swapped R4, R5, R11 and R12 (40↔46, 51↔57, 123↔129, 136↔142). Pick 40,
  described in the offer as "CBT's 4th", is **already owned by MLK** — confirm
  who is actually sending what before accepting.
- Both picks we would receive are live: pick 9 is held by CBT (team 7), pick 99
  by MLK (team 4).
- The mock does not remove keeper-reserved picks from the draft order, so the
  board drains slightly too fast. That biases *toward* liking early picks.
- Opponents are ADP + fitted noise and we draft greedily by starting-lineup
  gain — deliberately conservative.

## Re-checked after the 2026-08-27 article sweep

The sweep moved 34 draftable players (Harold Fannin Jr. −38, George Kittle +31,
Kyle Monangai −41) and fixed a step-function bug in the risk model. The verdict
did not change:

| | before sweep | after sweep |
|---|---|---|
| As offered | +6.2 ± 0.7 | **+4.6 ± 0.8** (55% of worlds) |
| Counter (keep 54) | +18.6 ± 0.7 | **+16.6 ± 0.9** (72% of worlds) |

Pick 54 now returns Jameson Williams 43% / Kyle Pitts Sr. 20% — Fannin has
dropped out of that window entirely, which is the sweep working as intended.

## Reproduce

```bash
uv run ffh draft trade --give 19,54  --get 9,99 --runs 500          # as offered
uv run ffh draft trade --give 19,150 --get 9,99 --runs 500 --json   # the counter
```
