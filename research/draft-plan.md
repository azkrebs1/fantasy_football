# Draft plan — hAZy ipa, 2026

*Rebuilt **2026-08-30 16:16 UTC**, on draft day, after the keeper deadline AND
after a model fix (see below).
Draft: **Sunday 2026-08-30, 16:00**, 90 seconds a pick. 12 teams, 17 rounds,
snake, 0.5 PPR. We are team 11, slot 6. (The league is now called "Kid Laroi's
Left Testicle"; ids are what matter.)*

Everything below is measured, not asserted: 4000 simulated drafts
(`research/draft-day-plan.json`), this league's own 2021–2025 draft history, and
a two-week article sweep written into `config/adjustments.yaml`.

> **This supersedes the 2026-08-28 version, which is now unsafe to use.** That
> version was built before the keeper deadline and knew only eight keepers. It
> routes three separate picks to players who are now kept and cannot be
> drafted: **Chase Brown at 19**, **Chris Olave at 30**, and **Tyler Warren at
> 43**. It also lists Luther Burden III as a keeper when he is not.

> **A second, separate correction landed at 16:16 UTC and moved the board
> again.** The prior season was being read as a raw season TOTAL, which scored
> how *available* a player was last year rather than how well he played — and
> ESPN's projection already prices the injury, so it double-counted. It buried
> anyone who missed 2025 games: **Malik Nabers (4 games, 48 pts, but 12.0 per
> game) sat at board rank 87 against ESPN 33 and ADP 34.** Fixed via
> `model.prior_season_rate_adjusted`. Agreement with ESPN's own rank and with a
> third-party consensus improved on 10 of 11 measures. Nabers is now ~35 and a
> real target; Garrett Wilson, Jayden Daniels, Burrow and Kyler Murray moved
> similarly. **Justin Jefferson correctly did not move** — his low prior is
> rate, not games.

---

## Our picks — 16 selections, not 17

```
 6   19   30   43   54   67   76   [93]   102   115   126   139   150   163   174   187   198
```

**Not 78 and 91.** A trade moved our R7/R8 to 76 and 93. Twelve picks in this
league have changed hands, four of them ours — pick ownership is read from
ESPN's schedule, never from snake math off our slot.

**Keeper: Travis Etienne Jr. (RB) at R8** — surplus **+34.0**. Locked.

**Pick 93 is spent on him, so we do not choose there.** That matters more than
it sounds: our real gap is **76 → 102, twenty-five picks**, by far the longest
on our board. Anything you want after pick 76 has to get through a quarter of a
draft.

**And we start already owning a starting running back.** Every "what does this
add" number below is measured against a lineup that already contains Etienne —
which is why round 3 points at a receiver rather than a third back.

---

## The keeper board is final — ten players, and three are new today

The deadline passed at 2026-08-29 12:00 and ESPN then cleared every roster down
to the kept player. All twelve teams cross-check exactly against ESPN's
reserved picks, so this is fact rather than inference.

| player | team | cost | note |
|---|---|---|---|
| **Jaxon Smith-Njigba** | Njigba's in Paris | R2 | **board rank 4, VORP 112.8** |
| **Chase Brown** | Drake Maye | R4 | **NEW — VORP 78.1, was our pick-19 default** |
| **Chris Olave** | Martin Luther King Jr. | R6 | **NEW — VORP 50.1, was our pick-30 name** |
| **Tyler Warren** | Winter Soldiers | R6 | **NEW — was our pick-43 TE fallback** |
| George Pickens | Lickin' Pickens | R3 | |
| Rashee Rice | Cock and ball Torture | R4 | confirmed; not Brian Thomas Jr. |
| Cam Skattebo | The Juice | R7 | on the pick they took from us |
| Jameson Williams | Njigba's Kryptonite | R7 | |
| Travis Etienne Jr. | **us** | R8 | |
| Bucky Irving | Jeanty in a Bottle | R13 | |

**Two teams kept nobody** — Poo on ur face (id 6) and Rohnny Football (id 12).
They draft a full 17 rounds with nothing forfeited, which is why the field
ahead of us is hungrier than a keeper league usually is.

**Luther Burden III is NOT a keeper.** He was declared to us verbally on 8/26
and it was wrong — that team kept Chris Olave. Burden is back in the pool at
board rank ~145, which barely matters to us. **Quinshon Judkins is also not a
keeper** (board rank 38, VORP 26.4) and is live at our picks.

Three consequences that change how we draft:

1. **The top of our range is thinner than it was yesterday.** Chase Brown and
   Olave were both live in our first three picks and are simply gone. This is
   the single biggest change on the page.
2. **Jonathan Taylor's availability at 6 falls to 49%** (it was 56%). The teams
   ahead of us have fewer receivers worth taking, so they take backs. Plan for
   missing him more often than not.
3. **A starting TE left the board** (Warren), on top of McBride and Bowers
   being a two-pick window. The TE cliff below is now the sharpest it has been.

---

## The one decision that shapes everything

**Positional value collapses between round 2 and round 3.** Mean
starting-lineup gain from taking each position, over 4000 drafts:

| pick | RB | WR | TE | QB |
|---|---|---|---|---|
| **6** | **41.9** | 28.4 | 24.8 | 18.9 |
| **19** | **21.2** | 17.5 | 11.3 | 4.0 |
| **30** | 1.9 | **10.1** | 4.3 | 0.5 |
| **43** | 0.0 | **3.5** | 2.7 | 0.1 |
| **54** | 0.0 | 0.0 | **2.1** | 0.0 |
| **67** | 0.0 | 0.0 | 0.0 | 0.0 |
| **115** | 0.0 | 5.7 | 2.3 | **15.4** |

Backs in the first two rounds, then stop: **RB falls 21.2 -> 1.9 between 19 and
30** and never recovers. Round 3-4 is receivers, round 5 is the tight end, and
**quarterback is a round-10 problem, not a round-6 one** — see below, this
reversed.

## Tier cliffs — when each tier is typically gone

| | tier | gone by pick | (p10 – p90) |
|---|---|---|---|
| RB | 4 | **14** | 12 – 18 |
| RB | 5 | 19 | 19 – 19 |
| WR | 4 | 9 | 7 – 12 |
| WR | 5 | **30** | 27 – 33 |
| TE | 2 | 35 | 28 – 41 |
| **TE** | **1** | **54** | **52 – 54** |
| QB | 1 | 17 | 13 – 22 |
| QB | 3 | 42 | 35 – 49 |
| QB | 4 | 94 | 86 – 105 |

TE tier 1 emptying at 54 is George Kittle, and it is the sharpest single date on
the board: he is there **100% through pick 43, 86% at 54, and 0% by 67.**

---

## ⚠ From pick 67 the plan has no opinion — switch to the engine

`mean_gain` is a starting-lineup delta in VORP space, so a replacement-level
player adds exactly **0** by construction. Once our starting slots are full,
everyone left is at or below replacement and the column goes flat:

| our pick | 6 | 19 | 30 | 43 | 54 | **67** | **76** | **102** | 115 |
|---|---|---|---|---|---|---|---|---|---|
| best gain | 119 | 70 | 35 | 22 | 19 | **0.0** | **0.0** | **0.0** | 21 |

At **67, 76 and 102** every candidate scores 0.0 and the ordering is arbitrary.
The war room detects this and prints "use the engine" instead of naming a
player — believe it, and run `ffh draft recommend`, whose upside term is the
only thing that still discriminates. Value returns at **115**, where the
late-round ceiling bonus starts pricing bench upside — and this year that is
where the quarterbacks are.

---

## Round by round

### Pick 6 — take Taylor if he is there, otherwise any of three backs

| player | there | gain |
|---|---|---|
| **Jonathan Taylor** | **50%** | **119.3** |
| Christian McCaffrey | 60% | 92.4 |
| Ja'Marr Chase | 11% | 92.5 |
| Puka Nacua | 24% | 85.2 |
| **De'Von Achane** | **96%** | 84.9 |
| **James Cook III** | **94%** | 81.0 |
| Amon-Ra St. Brown | 71% | 84.8 |
| **Derrick Henry** | **100%** | 79.8 |

**Taylor is a coin flip at 50%.** He is the highest-gain player who realistically
falls — two-year $47M extension, RB4 on both ESPN ranking sets, no injury flag.

- **Taylor gone → McCaffrey (60%)** if you will accept the risk (eased-but-not-
  cleared "tightness", 450-touch prior season), **or Achane / Cook / Henry**,
  who are 94-100% certain and within 5 points of each other. The floor here is
  unusually flat: the difference between the best realistic outcome and the
  safest is small, so do not agonise.
- **Amon-Ra St. Brown at 71%** is the receiver branch if you would rather start
  WR. Nacua is now 24% and Chase 11% — do not plan on either.

### Pick 19 — the pivot of the whole draft

| player | there | gain |
|---|---|---|
| **Javonte Williams** | **99%** | **69.5** |
| Brock Bowers | 64% | 50.0 |
| Trey McBride | 41% | 48.5 |
| Kyren Williams | 100% | 42.9 |
| Breece Hall | 99% | 40.6 |
| D'Andre Swift | 100% | 39.1 |
| **Garrett Wilson** | **100%** | 35.9 |
| **Malik Nabers** | **99%** | 34.2 |

Three live branches, and the survival numbers decide between them:

1. **Javonte Williams (99% here, 2% by pick 30).** Highest gain on the board and
   he will not last. **But this is our biggest disagreement with the market** —
   ESPN has him 32, consensus 39 (RB14), and he faded from RB8 to RB25 across
   last season. Taking him at 19 is a ~20-pick reach on the market's view and a
   value on ours. Know which you believe.
2. **Elite TE — Bowers (64%) or McBride (41%).** Between them that is a TE1 79%
   of the time, and **both are 0% by pick 30.** TE tier 2 empties at 35.
3. **Nabers (99%) or Garrett Wilson (100%)** — both were buried on the old board
   by the prior-season bug and are now correctly priced. Nabers is 24% by pick
   30 and 0% by 43, so he is a 19-or-30 decision.

### Pick 30 — receivers, and the last of them

| player | there | gain |
|---|---|---|
| **Davante Adams** | **90%** | **34.5** |
| Tetairoa McMillan | 74% | 28.9 |
| Zay Flowers | 79% | 22.9 |
| Rome Odunze | 100% | 22.0 |
| Malik Nabers | 24% | 34.2 |
| Ladd McConkey | 93% | 19.5 |
| George Kittle | 100% | 18.7 |

WR gain 10.1 against RB 1.9 — a third back is worth nothing here. **Davante
Adams (90%)** is the pick, McMillan (74%) the alternative. **WR tier 5 empties
at exactly 30**, so this is the cliff.

### Pick 43 — Odunze, or start the tight end

| player | there | gain |
|---|---|---|
| **Rome Odunze** | **88%** | **22.0** |
| George Kittle | 100% | 18.6 |
| DJ Moore | 83% | 13.5 |
| Tee Higgins | 42% | 19.4 |
| Jaylen Waddle | 46% | 12.5 |

Kittle is 100% here and 86% at 54, so **take the receiver now and Kittle next** —
that ordering is worth more than the reverse.

### Pick 54 — the Kittle window, and it is the only one

| player | there | gain |
|---|---|---|
| **George Kittle** | **86%** | **18.6** |
| Dallas Goedert | 100% | 6.0 |
| Kyle Pitts Sr. | 34% | 4.1 |

**TE tier 1 empties at 54 and Kittle is 0% by 67.** He is worth 3x the next tight
end. He came off PUP on 8/25 ahead of schedule, and Pearsall's season-ending PCL
concentrates San Francisco's targets. ADP 92 still prices a lost season.

### Picks 67, 76, 102 — the plan is blind here

All three are `discriminating: false`, every candidate 0.0. **Run
`ffh draft recommend` and take its answer.** Note our next selection after 76 is
**102, twenty-five picks later** — take the best remaining starter, not a flier.

### Pick 115 — this is where the quarterbacks are

| player | there | gain |
|---|---|---|
| **Daniel Jones** | **98%** | **20.7** |
| Jared Goff | 70% | 15.3 |
| Baker Mayfield | 91% | 14.8 |
| Jordan Love | 97% | 14.5 |
| Kyler Murray | 84% | 14.0 |

**This reversed from the 08-28 plan, which said take a QB at 67.** QB gain at 67
is now 0.0 and 15.4 here, because the prior-season fix repriced the
quarterbacks who missed 2025 games (Daniels, Burrow, Murray) and deepened the
pool. QB tier 4 does not empty until 94, and five startable arms are 84-98%
available at 115. **Do not spend a mid-round pick on a quarterback.**

---

## On the clock

The plan above is the prior. On the day, read it conditioned on what has
actually happened. **The UI does this for you** — it polls every 5 seconds and
the answer is on screen before it is your turn:

```bash
uv run ffh serve                  # http://127.0.0.1:8765 — the war room
```

The equivalent commands, if you need them:

```bash
uv run ffh draft plan --at 43     # the plan, filtered by who is gone,
                                  # re-scored against the roster we hold
uv run ffh draft room             # who is left, and what the field still needs
uv run ffh draft recommend --json # fresh survival + late-round upside (~0.6s)
```

Validation over 30 paired mock drafts against a static best-available cheat
sheet, on this exact board — nominal, then with opponent noise doubled (a draft
that breaks in ways the plan never simulated):

| policy | nominal | noise x2 (an erratic draft) |
|---|---|---|
| stored plan | +10.9 (t=3.5) | +10.6 (t=3.3) |
| **roster-aware plan** | **+16.8 (t=7.6)** | **+15.4 (t=5.9)** |
| live engine | +11.3 (t=3.1) | +14.8 (t=4.0) |

All three clear the baseline convincingly. **The roster-aware read — what the
UI shows — is the best of them**, and it is what to lean on. Two model fixes
landed today to get here: the prior season is now read as a rate (which lifted
the stored plan from +4.6 to +10.9) and the live engine now scores over
replacement rather than raw (which lifted it from **−45.1**, where it was
buying a quarterback at pick 6, to +11.3).

---

## Handcuffs worth owning

Refreshed 2026-08-30 11:50 from `ffh research preseason` — carries and targets
the coaching staff actually assigned in August, joined to live nflverse depth
charts. Ranked on the depth-chart slot, not raw volume (August volume is mostly
garbage time).

**The one that matters to us: Travis Etienne Jr. → Alvin Kamara** (board #229).
We already own Etienne, so this is the only handcuff on the page that protects
a player we are certain to roster. Zero preseason opportunities, which is
normal for an established back — the depth-chart slot is the signal, not the
volume.

| if we draft | handcuff | board | preseason opps |
|---|---|---|---|
| **Travis Etienne Jr. (ours)** | **Alvin Kamara** | #229 | 0 |
| Javonte Williams | **Jaydon Blue** | #341 | **25** (RB2, 2.1x norm) |
| Ashton Jeanty | **Mike Washington Jr.** | #288 | 19 (RB2, 1.6x) |
| Josh Jacobs | MarShawn Lloyd | #243 | 12 (RB2) |
| Tony Pollard | Tyjae Spears | #198 | 10 |
| Kenneth Walker III | Emari Demercado | #302 | 9 |
| Breece Hall | Braelon Allen | #310 | 8 |
| Quinshon Judkins | Dylan Sampson | #262 | 6 |
| Jaylen Warren | Rico Dowdle | #59 | 6 |
| D'Andre Swift | Kyle Monangai | #165 | 0 |
| Kyren Williams | Blake Corum | #140 | 0 |

> **Changed since 08-28:** Cam Skattebo's handcuff is now **Najee Harris**
> (#309, 0 opps), not Tyrone Tracy Jr. Immaterial to us — Skattebo is another
> team's keeper.

## Late-round darts with a real role

From the same study. These are backups whose *depth-chart slot* says they have a
job, which is the population the board prices worst. Useful from pick 150 on.

| player | pos | board | adp | why |
|---|---|---|---|---|
| **De'Zhaun Stribling** | WR SF | #188 | 145 | **2.6x the WR norm**, WR3 and **climbed 2 spots** in the last month; 13 targets |
| Kaytron Allen | RB WSH | #462 | 170 | 18.0/gm, **3.0x the RB norm** |
| Jaydon Blue | RB DAL | #341 | 170 | 12.5/gm, 2.1x — also the Javonte handcuff |
| Emmett Johnson | RB KC | #339 | 170 | 12.0/gm, 2.0x (slipped 1 on the chart) |
| Roschon Johnson | RB CHI | #568 | 170 | 11.5/gm, 1.9x |
| Demond Claiborne | RB MIN | #461 | 170 | 10.5/gm, 1.8x |
| Mike Washington Jr. | RB LV | #288 | 163 | 9.5/gm, 1.6x, RB2 |

Stribling is the standout: the only receiver on the list, and the only name
with upward chart movement.
