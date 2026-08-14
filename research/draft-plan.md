# Draft plan — 2026-08-29 19:00 ET

_Baseline (first run). League 45629683 · 12 teams · 17 rounds · snake · slot 6 (team 11) · **0.5 PPR**
· QB/RB2/WR2/TE1/FLEX/D-ST/K, 8 bench._
_Our picks: **6, 19, 30, 43, 54, 67, 78, ~~91~~, 102, 115, 126, 139, 150, 163, 174, 187, 198**_
_All values are risk-adjusted VORP from `ffh board` (fresh, 2026-08-14). Availability % = `ffh draft
scenarios`, 400 drafts with keepers sampled; Brier skill +0.24, so 40% means 40%._

---

## 1. Keeper: KEEP TRAVIS ETIENNE JR. — not close

| option | cost | his VORP | value of the pick we burn | **surplus** |
|---|---|---|---|---|
| **Travis Etienne Jr.** | R8 (pick 91) | 42.1 | −5.5 | **+47.6** |
| Breece Hall | R2 (pick 19) | 61.2 | 51.8 | +9.4 |
| Zach Ertz | R8 (pick 91) | 5.5 | −5.5 | +5.5 |

`ffh draft forecast-keepers` gives Etienne 91% of our keeper weight. Etienne's 42.1 **already
carries** the scouting haircut (`adjustments.yaml`: ×0.93, "co-RB1 with Kamara on the first
unofficial depth chart", SI/Saints On SI 2026-08-13). Even halving him to ~21 leaves surplus ≈ +26.
He is on our do-not-draft list *at ADP 50* — that is a different question from owning him at pick 91.

Keeping him is worth **+15.9 lineup VORP** on its own: 250 sampled drafts through the same engine
score 388.5 with Etienne credited to our roster vs 372.6 without. **Do not keep Hall** — he survives
to pick 19 in 85% of drafts and to pick 30 in 51%, so we can often just re-draft him.

**Action before the draft:** put Etienne in `config/keepers.yaml` under ChatGPT (`keeps: []` today) or
the live engine will keep recommending a player we already own.

---

## 2. Tier cliffs — where the board actually breaks

**RB** — 133 → 121 → 89 is three separate cliffs in the first 9 names.
`T1 Gibbs 142.7 | T2 Bijan 133.4 | T3 Taylor 120.8 | T4 Achane 89.0 / Cook 88.7 / Henry 86.6 |`
`T5 (six) C.Brown 66.1 / Barkley 64.7 / Jeanty 63.6 / Hall 61.2 / Javonte 60.2 / Walker 56.3 |`
`T6 Kyren 50.1 / CMC 48.5 / Swift 38.4 | T7 Love 47.4 / Etienne 42.1 | then Hampton 30.1, Judkins 23.7`
→ **The T4→T5 cliff (−20) lands at picks 19–24.** The T6→below cliff (Swift 38.4 → Hampton 30.1 →
a 10-VORP tail of Dowdle/J.Warren) lands around pick 54.

**WR** — one man, then a gap, then a plateau.
`T1 JSN 118.2 | T2 Chase 96.5 / St.Brown 93.2 | T3 Nacua 53.7 / Lamb 52.4 | T4 Pickens 46.7 |`
`T5 plateau (8): London 38.7, A.J.Brown 37.1, Jefferson 37.0, Collins 36.6, Flowers 34.1,`
`Adams 32.8, McMillan 30.6, McConkey 20.7 | T6: Rice 25.6, Ja.Williams 25.0, Higgins 19.4, DJ Moore 16.9`
→ **The −40 cliff is JSN/Chase/St.Brown → Nacua, and it clears before pick 12.** After that WR is
a 12-deep commodity plateau. Supply, not quality, is the constraint: startable WRs still on the board
at **pick 30 ≈ 7.7 → pick 43 ≈ 3.7 → pick 54 ≈ 1.6 → pick 67 ≈ 0.35.**
**The WR cliff is between our pick 54 and our pick 67.** Both WR starters must be in hand by 54.

**TE** — `McBride 66.0 | Bowers 34.8 · Warren 30.7 | Loveland 22.8 | Pitts 11.6, Fannin 7.9`.
McBride is +31 clear of TE2. **Tyler Warren is kept 89% of the time (Winter Soldiers, R6)** — cross
him off; he is only available at our pick 6 in 11%. A late TE returns 76% of an early one (measured).

**QB** — `Allen 50.9 | Maye 15.9 | Hurts 3.3 | Stafford −0.5, Lawrence −7.4, Nix −11.2, Dak −14.2`.
The board says Allen is +35 on QB2. History says the opposite: pick-80 QBs returned 84% of pick-5
QBs, and QB has the highest measured residual CV of any position (0.37, 1.7× the old prior). Where
they disagree, buy the cheap one — but Allen at pick 30 (19% he's there) is a real bargain.

---

## 3. Pick 6 — the branch

**Rule: take the top of the board. Do not force a position.** Measured over 250 sampled drafts (same
seeds, keeper credited, R8 forfeited):

| pick-6 policy | mean lineup VORP |
|---|---|
| A. best available (greedy) | **388.5** |
| B. JSN if he's there, else greedy | **388.7** |
| D. force best RB (Bijan/Taylor) | 385.8 |
| C. force best WR of the top three | 379.9 |

A and B are a dead heat (+0.2). Forcing a WR costs 8.6. **So: JSN is a free swap for the top RB, and
nothing else at WR is.**

> **P6 → take the first name still on the board from:**
> **Gibbs (142.7, there 25%) → Bijan (133.4, 32%) → JSN (118.2, 30%) → Taylor (120.8, 42%) →
> Chase (96.5, 53%) → St. Brown (93.2, 70%) → Achane (89.0, 78%) / Cook (88.7, 79%).**
> JSN ahead of Taylor is deliberate: 2.6 VORP given up now, and the best RB expected back at pick 19
> is ~74 VORP against ~37 for the best WR.
>
> **Traps that will be sitting there:** McCaffrey (52% available, our rank 21, ADP 7) and Jefferson
> (83% available, our rank 28, ADP 12). Both are on the fade list. Do not take either at 6.

**If JSN is kept** (he is kept 45–47% of the time; only 30% available to us at 6): nothing else
changes. Take the best RB, and picks 43/54 become *mandatory* WR picks rather than merely preferred —
we will have no receiver with more than plateau value, so we need two of the plateau.
**If JSN is available at 6: take him**, and pick 19 becomes RB-first.

---

## 4. Branches, picks 19–78

> **P19 (R2, hit rate 79%).** Tier-4 RB there → take it: **Henry 86.6 (42%)**, Achane (12%), Cook (16%).
> Else **McBride 66.0 (62%)** — the only TE that beats the tier-5 RBs.
> Else best tier-5 RB: **Hall 61.2 (85%) / Walker 56.3 (60%) / Javonte 60.2 (49%)**.
> If we took a WR at 6, **do not take a second WR here** — the plateau (Adams 96%, Flowers 94%,
> McMillan 92%, Higgins 99%, McConkey 98%) is all still there at 30 and mostly at 43.

> **P30 (R3, 66%).** **Hall 61.2 (51%)** or **Kyren 50.1 (62%)** if RB is still open.
> **Josh Allen 50.9 (19%)** — take him here if he somehow lasts; that is the only QB reach worth making.
> **McBride (11%) / Bowers 34.8 (22%)** if we have no TE and neither RB is there.
> **Loveland 22.8 (74%)** is the TE safety valve and it survives to 43 in 28% — don't burn 30 on him.

> **P43 (R4, 55%). This is a WR pick unless a ≥50-VORP RB fell.**
> **Swift 38.4 (63%)** is the exception — ADP 72, our RB17, the widest price-to-value gap on the board.
> WR order: **Ja.Williams 25.0 (51%) → Higgins 19.4 (46%) → McConkey 20.7 (34%) → DJ Moore 16.9 (72%)
> → Odunze 11.3 (38%) → Tate 9.2 (66%)**. Adams 32.8 (22%) and Flowers 34.1 (17%) are the upside hits.
> Last realistic TE window: Loveland (28%), Pitts 11.6 (53%).

> **P54 (R5). Last call on WR — ~1.6 startable receivers left, ~0.35 by pick 67.**
> **DJ Moore (41%) / Tate (37%) / Odunze (22%) / Ja.Williams (21%) / Higgins (18%) / McConkey (11%)**.
> If both WR slots are already filled: **Swift (22%)** or **Henderson 17.9 (43%)**, or QB (Maye 9%,
> Hurts 14%).

> **P67 (R6). QB or TE — WR is gone (0.35 expected).** This league's median first QB and first TE are
> both round 6. Kelce 5.6 (60%) / Goedert 6.6 (40%) if TE is still empty; Stafford / Lawrence / Nix
> (ADP 79/96/91) all live here. RB tail: Dowdle 10.3 (66%), J.Warren 8.7 (69%).

> **P78 (R7, 40%). Depth + the RB tail:** Dowdle (35%), J.Warren (48%), Henderson (6%), Pittman (28%).
> **P91 is gone** if we keep Etienne. Next pick is 102 — bench upside only from here (R9+ hit rate 30%).
> **K and D/ST in the last two rounds only.** Texans D/ST (32.9, ADP 90) and Aubrey (22.6, ADP 85) are
> the board's top options if either is somehow still there at 174/187.

---

## 5. Roster shape

**Measured shape out of slot 6 (400 drafts): RB 6.7 / WR 5.9 / TE 1.4 / QB 1.1 / D-ST 1.0 / K 0.85,
mean lineup VORP 371.** Per-pick shape the sim actually produces: **RB, RB, RB, WR, WR, TE, RB.**

**Steer toward:** RB or elite-WR at 6 → RB/TE at 19 → RB at 30 → **WR at 43 and 54** → QB/TE at 67 →
RB depth at 78+. With Etienne that is 2 RB starters + FLEX covered by pick 30 and both WRs by 54.

**Avoid:** three RBs at 6/19/30 *and* nothing at WR until 54. The sim's per-pick preferences **do not
know we already own Etienne** — crediting him is worth +15.9 lineup VORP and it should convert one of
picks 30/43 from RB into WR or TE. Landing at pick 54 with zero receivers puts us into the 1.6-player
tail of the WR plateau with two slots to fill.

---

## 6. Where this diverges from generic rankings — because of 0.5 PPR

`config/league.yaml` is `scoring.mode: espn` with `scoring.overrides.receptions: 0.5`; the override is
inert under `espn` mode, and ESPN's own table (statId 53) is also 0.5 — verified, they agree.
Measured replacement level: **RB 145, WR 142** (board); historical RB29 145, WR29 156.

- **Early-down / committee RBs are underpriced here.** D'Andre Swift is our RB17 (38.4) at ADP 72.
  Rico Dowdle (10.3) at ADP 111 and Jaylen Warren (8.7) at ADP 105 are real FLEX bodies late.
- **Possession receivers are overpriced here.** Our board has DeVonta Smith at **−7.0** (ADP 39),
  Emeka Egbuka **−6.4** (ADP 45), Terry McLaurin **−4.2** (ADP 62), Michael Pittman **−3.9** (ADP 91) —
  all below replacement. In full PPR every one of them is a top-40 pick. Let other teams have them.
- **Only 3 WRs clear the top RB tiers**, which is why "take the best RB" survives despite receiver
  being the position that runs out first.

> **If the PPR value ever changes, this entire plan is void.** Every tier, cliff and branch above is
> derived from 0.5. Change `receptions` and re-run `/draft-prep` from scratch.

---

## 7. Do not draft

| player | why |
|---|---|
| **Christian McCaffrey** | Our rank 21 (48.5) at ADP 7 — available at our pick 6 52% of the time. Managed soreness, four SF backs hurt. The most likely trap of the night. |
| **Justin Jefferson** | 37.0 (rank 28) at ADP 12. Minnesota still has no named QB. Risk band widened, not points slashed. |
| **Jeremiyah Love** | 47.4 at ADP 19 — our exact pick. Allgeier took most first-team carries through eight practices; Hackett: "he's definitely a rookie." |
| **Josh Jacobs** | Board rank 81, VORP **−2.8**, ADP 29. Groin; out through at least preseason week 1. |
| **Chris Olave** | 22.3 at ADP 35. Contract hold-in; the Saints spent No. 8 overall on his replacement. |
| **Lamar Jackson** | **−17.6**, our QB10, at ADP 39. Any of Stafford/Lawrence/Nix at pick 67–78 is better value. |
| **Sam LaPorta** | **−6.4** at ADP 66, with Loveland (22.8) and Pitts (11.6) cheaper. |
| **Darren Waller** | Now in ESPN's pool: TE rank 224, VORP **−51.0**, ADP 170. Stream him in-season if at all. |
| **Jordyn Tyson** | Scouted +10% on 8/13, but the board still has him **−22.2** (rank 154). Pick-102-or-later flier only, not a target. |
| **Tyler Warren** | Not a fade — **89% kept**. Delete him from the mental list so he doesn't anchor the TE plan. |

---

## 8. Pre-draft checklist — last 48 hours (2026-08-27/28)

1. **Re-verify the seven expiring scouting calls.** All written 2026-08-13, ~16 days stale:
   **Nacua** (exp 9/8, groin — did he play preseason?), **Jacobs** (9/20, groin), **McCaffrey** (9/15,
   "tightness"), **Love** (9/15, Allgeier snap share), **Jefferson** (9/15, MIN starting QB named?),
   **Tyson** (9/15, Olave holdout status), **Olave** (9/30, extension signed?). Then `uv run ffh board`
   again — several of these move a full tier.
2. **`uv run ffh draft keepers` on declaration day.** Ten of twelve are still forecast, not declared.
   Every availability % above is conditional on that forecast. Highest-leverage unknowns: **JSN 45–47%**,
   **Chase Brown 56%**, **Javonte 45%**, **Odunze 45%**, **Olave 34%**.
3. **Declare Etienne in `config/keepers.yaml`** under ChatGPT.
4. **Re-run `ffh draft scenarios --runs 400`** after 1–3. Do not draft off these numbers if any keeper
   declaration or injury call has changed.
5. Note: the scenario engine does **not** forfeit keeper-cost picks, so late-round availability above
   is mildly pessimistic. Early-round numbers are unaffected.
6. Confirm `ffh doctor` is green and cookies are fresh before 19:00 ET.

---

## What this run establishes (baseline — no prior plan to diff against)

- **Keep Etienne at R8: +47.6 surplus, 91% of our keeper weight.** Holding him is worth +15.9 lineup
  VORP and covers RB2/FLEX before we pick.
- **Pick 6 is best-available, not position-driven.** Forcing a WR costs 8.6 lineup VORP; JSN specifically
  is a free swap (+0.2). Bijan/Gibbs/Taylor/JSN in board order.
- **Jahmyr Gibbs is now board rank 1 (142.7)** on a projection refresh pulled today — he was rank 9
  (70.7) on this morning's cached board. He reaches us at 6 only 25% of the time, but the whole top of
  the board moved; re-check this number before the draft.
- **Tyler Warren, a target on the 8/13 list, is 89% kept.** The TE plan is McBride at 19 → Bowers at
  30 → Loveland at 30/43, and nothing else clears 12 VORP.
- **The WR cliff is between picks 54 and 67** (1.6 → 0.35 startable receivers). Both WR starters by 54.
- **Darren Waller has appeared in ESPN's pool** (the open item from 8/13): VORP −51.0, ADP 170. Resolved
  as a non-issue.
