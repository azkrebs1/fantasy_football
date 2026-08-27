# Two-week article sweep — 2026-08-13 to 2026-08-27

*Draft is 2026-08-29 19:00 ET. Sources: ESPN, Yahoo Sports, CBS (Eisenberg),
PFF, FantasyPros, Footballguys, Draft Sharks, NBC Sports, team beat coverage
(Bears, Browns, Cowboys, Cardinals, Packers, Panthers, Ravens, Colts).*

37 adjustments written to `config/adjustments.yaml` — 13 new players, 24
revisions. Targets refreshed to 27, avoid to 17. Every entry is dated, sourced,
and carries an expiry.

## The five that matter most

**1. Harold Fannin Jr. — the costliest correction (TE 47 → 85).**
Our board had him as a top-50 asset and the mock was handing him to us at picks
54 and 67. Four ESPN analysts independently list him a bust, and the substance
holds up: he missed most of the offseason program recovering from **groin
surgery**, was only cleared in mid-July, failed to catch his only target against
the Bears, and Deshaun Watson appears to be winning the Week 1 job over Shedeur
Sanders — the quarterback he actually had rapport with. The board was pricing
the David Njoku vacancy and nothing else. Marked to 0.86.

**2. George Kittle — the biggest miss on the buy side (TE 86 → 55).**
Activated off PUP on 8/25, described as **ahead of schedule** with a legitimate
Week 1 chance, at an ADP of 92 that still prices a lost season. Ricky Pearsall
is out for the year after PCL surgery, which concentrates targets rather than
splitting them. He now lands squarely in the pick 54–67 window Fannin just
vacated — the single cleanest swap this sweep produced.

**3. Puka Nacua got worse, and he is live at our pick 6.**
The sources split and the split is ordered by date: FantasyPros on 8/13 called
the groin mild and said "treat as healthy"; **PFF's 8/27 week-3 report has him
still out of practice with Week 1 unclear.** Two weeks of "mild" that has
produced no practice by the final preseason week is not mild. The separate
conduct review has not resolved either. Marked to 0.90, risk high.

**4. Josh Jacobs — the team said it out loud.**
GM Brian Gutekunst said on **8/26** that Green Bay has "obviously been
preparing" for a suspension and is confident it can sustain one. No charges
filed by the Brown County DA as of 8/21 and no NFL ruling issued, but the
conduct policy permits discipline independent of the criminal case and its
baseline for this category is **six games**. Marked to 0.78. The mirror trade is
MarShawn Lloyd as an explicit lottery ticket.

**5. Jahmyr Gibbs is holding in.**
A consensus top-2 overall pick who is still missing practices awaiting an
extension, and was held out of the preseason opener. Bijan Robinson's identical
hold-in resolved with a three-year, $51M guaranteed deal — that is the template,
but it has not happened yet. No points change; risk raised to high, tier shifted.

## Everything else that moved

| up | | down | |
|---|---|---|---|
| George Kittle | +31 | Kyle Monangai | −41 |
| Jordan Mason | +14 | Harold Fannin Jr. | −38 |
| Stefon Diggs | +8 | Carnell Tate | −24 |
| J.K. Dobbins | +8 | Terry McLaurin | −22 |
| Deebo Samuel Sr. | +8 | Mike Evans | −21 |
| Kenny Gainwell | +7 | Chuba Hubbard | −19 |
| Bhayshul Tuten | +7 | Emeka Egbuka | −18 |
| Rashid Shaheed | +7 | TreVeyon Henderson | −17 |
| Jaylen Warren | +5 | Luther Burden III | −16 |
| Jonathon Brooks | +5 | Tyler Warren | −14 |

34 draftable players moved 4+ ranks.

**Reallocations seen from both ends** (the strongest evidence available, since
each side independently corroborates the other):

- **Stefon Diggs up / Terry McLaurin down** — Diggs to Washington, "clearly a
  problem" for McLaurin, drawing plenty of attention from Jayden Daniels.
- **Chris Olave up / Jordyn Tyson down** — Tyson's hamstring worsened to a
  ~2-month absence with a possible IR stint. Eisenberg listed Olave a riser
  *explicitly* on this. Confirms the 8/26 avoid→target reversal.
- **D'Andre Swift up / Kyle Monangai down** — Monangai hyperextended his knee,
  multiple weeks, Week 1 in doubt.
- **Jonathon Brooks up / Chuba Hubbard down** — Hubbard's hamstring, Brooks took
  the goal-line score in week 3.
- **Rome Odunze + Colston Loveland up / Luther Burden III down** — Burden out for
  the rest of the preseason with a groin.

## Season-ending, so worth knowing

- **Ricky Pearsall** (SF) — PCL surgery. Lifts Deebo Samuel, Kittle, Mike Evans.
- **Jayden Higgins** (HOU) — torn ACL. Lifts Jaylin Noel, Tank Dell, Dalton Schultz.
- **Chris Brazzell II** (CAR) — LCL tear. Lifts Xavier Legette.

## Where we deliberately did *not* move

**Trey McBride.** Four ESPN analysts (Bowen, Clay, Fulghum, Karabell) call him a
bust on regression from a historic 2025 — 126 receptions, 25.4% target share,
first in red-zone targets among 59 qualifying TEs. Against that, Footballguys has
him consistently leading Arizona in practice targets through week 3, and Yahoo
argues he is worth a first-round pick. Regression from an all-time season is not
decline, and this league's measured 76% late-TE decay is exactly what makes an
elite TE valuable *here*. Held flat, risk raised to medium.

**Malik Nabers.** Five ESPN analysts list him a bust, all citing the knee — which
is the thing that just cleared. He practiced without restrictions on 8/25 and is
on track for Week 1. Upgraded rather than faded.

## A bug this sweep exposed

Half the sweep initially came out **backwards**: Jordan Mason, whom I had marked
*up* 12%, fell 46 ranks; Terry McLaurin, marked *down* 10%, rose 27.

The cause was in `valuation.py`. The risk penalty was gated by
`_risk_sign(vorp) = 1.0 if vorp > 0 else 0.25` — a **step function at exactly
replacement level**. Crossing it quadrupled the volatility charge, a
discontinuity of `risk_aversion * stdev * 0.75` ≈ **14 points** for a typical
back. Either side of that line the model ran backwards: improving a
near-replacement player's projection *lowered* his board value, and marking one
down *raised* it. Since most of the board sits within a few points of
replacement — and after round 5 that is nearly the whole board — the cliff was
silently reversing the sign of real research.

Replaced with a logistic ramp over ±25 points that preserves the intent (0.25
floor at replacement level, 1.0 for a clear starter) and restores the invariant
that a better projection can never produce a worse board value. Guarded by
`test_a_better_projection_never_lowers_board_value`, which was confirmed to fail
against the old step function before the fix went in. 38 tests pass.

## Reproduce

```bash
uv run ffh board --top 60          # the swept board
uv run ffh draft plan --at 54      # what this changes at the pick that matters
```
