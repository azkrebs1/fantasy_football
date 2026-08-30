---
name: war-room
description: Live draft mode. Tracks picks as they happen, re-ranks continuously, and gives a fast call when the user is on the clock. Use during the draft itself.
---

# War room

Live draft. ESPN's clock is 90 seconds, but the user's real budget is **~20
seconds of decision time** — the rest goes on watching the board and typing.
Optimize for speed and decisiveness, not thoroughness. One call, one sentence.

**The UI is the primary instrument, not the CLI.** `uv run ffh serve` →
http://127.0.0.1:8765 polls `/api/draft/warroom` every 5 seconds by default and
keeps the answer on screen *before* it is the user's turn. Nothing in that path
simulates. Use the CLI to cross-check or when asked, not as the main loop.

**Nothing in the live loop runs a simulation.** The thinking was done before the
draft and stored; on the clock we do dictionary lookups and arithmetic.

**Every command pulls live from ESPN** (`data.cache_ttl_seconds: 0`), so you
never need to think about cache staleness — rosters, keeper reservations, pick
ownership and the draft room are all read fresh. Budget ~2-2.5s per command
against a 90-second clock. If ESPN drops, commands fall back to the last good
response and say how old it is; log picks manually until it returns.

## Before the draft starts

1. `uv run ffh doctor` — confirm ESPN is reachable and the slot is set.
2. `uv run ffh draft keepers` and `uv run ffh draft order` — cross-check that
   the keepers in config match the picks ESPN has reserved.
   **After the keeper deadline this is no longer guesswork**: ESPN clears every
   roster down to the kept player, so `uv run ffh league teams` showing exactly
   one player per team *is* the keeper list, and the reserved rounds confirm
   it. Two teams showing zero players kept nobody. If those two sources ever
   disagree, stop and reconcile before building anything.
3. `uv run ffh draft plan --build --runs 4000` — precompute the plan. Takes
   ~5 minutes. This is the only expensive step and it happens ONCE, **after**
   step 2. A plan built before the keeper deadline is answering a question
   about a board that no longer exists.
4. `uv run ffh draft reset --yes` — clear any leftover log from mock drafts.
   (The bare `reset` prompts, and the prompt fails in a non-interactive shell;
   `POST /api/draft/reset` is the other way to do it.)
5. Open the UI: `uv run ffh serve`, then http://127.0.0.1:8765. Confirm the
   freshness stamp next to the controls is ticking and says "just now".
6. Read `research/draft-plan.md` and `research/league-book.md` into context
   now. Don't read them mid-draft.

Carry these into the draft so you're not deriving them under a clock:

- **Our 16 selections are 6, 19, 30, 43, 54, 67, 76, 102, 115, 126, 139, 150,
  163, 174, 187, 198.** Note 76 and 102, NOT the 78 and 91 snake math gives —
  we traded picks, and **93 is our keeper-reserved pick, which we hold but do
  not select at** (Etienne is assigned there). That is why 76 → 102 is our
  longest gap by far, 25 opponent picks. It is where tier cliffs bite; the
  plan's `pick 102` preview is the one to look at early.
- **WR starters are exhausted by round 5, RB by round 6.** If you're choosing
  between comparable RB and WR early, the receiver is the scarcer asset here.
- **Quarterback is a round-10 pick this year, not a round-6 one.** The plan
  scores QB gain at 0.0 at pick 67 and 15.4 at pick 115, and five startable arms
  (Daniel Jones, Goff, Mayfield, Love, Murray) are 84-98% available at 115. This
  REVERSED on draft day — the 08-28 plan said take one at 67. Do not spend a
  mid-round pick on a QB.
- TE is the opposite: **George Kittle is the sharpest date on the board**, 100%
  available through pick 43, 86% at 54, and **0% by 67**.
- **TEN keepers are off the board from pick 1** (final, verified 2026-08-30):
  Jaxon Smith-Njigba, Chase Brown, Chris Olave, Travis Etienne Jr. (ours),
  George Pickens, Rashee Rice, Tyler Warren, Cam Skattebo, Jameson Williams,
  Bucky Irving. Smith-Njigba is the big one — board rank 4, gone before anyone
  picks. Chase Brown (VORP 78.1) and Olave (50.1) were both live in our first
  three picks a day ago and are not any more, so **the top of our range is
  thinner than the pre-deadline plan assumed.**
- **Two players people expect to be kept are NOT**: Quinshon Judkins (board
  rank 38) and Luther Burden III both go back into the pool. Burden was
  verbally declared to us and it turned out to be wrong. Don't carry either
  assumption in.
- **We already own Travis Etienne Jr. (RB).** He counts as a starting running
  back from pick 1 — `ffh draft room` shows `we hold: RB 1`. If it ever shows
  an empty roster before we've picked, the keeper-to-team matching has broken;
  say so rather than drafting off it.
- **Our team is `hAZy ipa` (id 11).** The league itself is now called "Kid
  Laroi's Left Testicle". Names churn constantly here; ids do not. A keeper
  warning about an unmatched team name is a rename — fix `team_id` in
  `config/keepers.yaml`, don't ignore it.

## Where we disagree with the market, and why

Validated 2026-08-30 against ESPN's own rank and a third-party consensus top 50.
These are the live disagreements. Know which side of each you are on BEFORE the
clock, because each one is a pick you will either make or pass on.

**We are HIGHER than the market on:**

- **Javonte Williams — our ~RB9, ESPN 32, consensus 39 (RB14).** The biggest
  single over-ranking in our first two rounds, and the plan targets him. The
  case for: lead back by a comfortable margin, career-high 1,201 yards and 13
  TDs in 2025, three-year $24M extension, no real backup threat. The case
  against: he **faded hard** — RB8 in points/game over weeks 1-8, **RB25 over
  weeks 9-17** — and consensus thinks he cannot beat his ADP. The plan has him
  ~99% available at pick 19 and ~20% by pick 30, so the honest read is: he is
  a reach at 19 and a value at 30, and the decision is whether you believe our
  number or the market's. **Say this out loud if the plan calls him at 19.**
- D'Andre Swift, Kyren Williams, Kenneth Walker III — all ~10-20 ranks above
  consensus, none as stark as Javonte.

**We were LOWER than the market on a whole class of players, and that was a
bug — now fixed.** The prior season was being read as a raw total, which scored
availability rather than production and buried anyone who missed 2025 games.
`model.prior_season_rate_adjusted` corrects it. The players it moved are now
live targets rather than permanent fades:

- **Malik Nabers: was our 87, now ~35** (ESPN 33, consensus 27, ADP 34). He
  played 4 games at 12.0/gm; the old board read "48 points" as "he is bad".
  **He is a genuine target in the 30s now.**
- Garrett Wilson (was 61, now ~30), Jayden Daniels, Joe Burrow, Kyler Murray —
  same mechanism, all QBs/WRs who missed time.
- **Justin Jefferson did NOT move** and that is correct: 17 games at 9.4/gm, so
  his low prior is rate, which is real signal. If someone asks why he is at 20
  and not 12, that is the answer.

**Do not quote the old numbers.** If a note or an older doc says Nabers is
board rank 87, it predates 2026-08-30.

## Two things the board tab will lie to you about

- **K and D/ST are ranked far too high on the raw board.** Five sit in our top
  50 (Texans D/ST #38, Aubrey #45) against ESPN's zero and a market ADP near 90
  — and this league historically drafts kickers ~18 picks LATER than even
  consensus. VORP does this because they are mandatory single slots with a high
  replacement level. **The plan and the engine are not affected** — they rank by
  lineup marginal value and surface no kicker or defence until picks 187/198.
  The Board tab now shows a **reach column** (ADP minus board rank, amber at
  25+) so the gap is visible; Texans D/ST reads +52, Fairbairn +79. Never quote
  a K/D-ST board rank as a reason to draft one early; quote the plan.
- Otherwise we agree with ESPN closely on players. Within position, restricted
  to ESPN's top 40 — the part that decides picks — Spearman is RB 0.95, WR 0.94,
  TE 0.97, QB 0.97. **Do not quote the whole-tail number** (WR reads 0.959 over
  all 257 receivers and is nearly meaningless; it hid a 54-rank error on Nabers
  completely). If the user asks why we differ from ESPN's list, the honest
  answer is "we don't, much; we differ on *position order*, because we price
  scarcity against this roster and they rank players flat."

## The loop

Pick tracking is automatic if ESPN's draft room is live. It lags a few seconds,
so if the user tells you a pick before ESPN reports it, log it manually — the
manual log overrides ESPN, and it is also the fallback if ESPN's draft room
falls over mid-draft:

```bash
uv run ffh draft pick "Player Name" --team other
uv run ffh draft pick "Player Name" --team me
```

Between picks, read the room. This is arithmetic, not simulation — instant:

```bash
uv run ffh draft room
```

That is the half of the edge that isn't projections: it shows which teams pick
before our next turn, what starting slots they still have to fill, how many
players are left in each tier, and whether a run is already underway. **Demand
above supply at a position is a run that hasn't happened yet.**

## When the user is on the clock

**The answer is already on screen.** The UI has been polling
`/api/draft/warroom` every 5 seconds and the big amber card is the call. Read it
to them. Only reach for a command if they ask for something it doesn't show, or
if you need to sanity-check it.

If you do need it from the CLI, it is the same lookup:

```bash
uv run ffh draft plan --at <our pick number> --json
```

Filtered by exactly who is gone and re-scored against the roster we actually
hold; returns in well under a second. `mean_gain` is the starting-lineup
improvement in VORP space.

**Read `p_available` correctly — it is P(on the board AT that pick), not
"survives to your next pick".** Before our turn it is the right thing to plan
around, and the UI ranks upcoming picks by `expected_gain` (= gain ×
`p_available`) for exactly that reason: ranking a *future* pick by raw gain
headlines players who are almost never there. At pick 6 that meant recommending
Bijan Robinson, who is available 2% of the time. **Once we are on the clock the
prior is superseded by fact** — everyone still listed is demonstrably there, so
the live list ranks by raw gain and `expected_gain` is meaningless. The UI
switches between the two automatically and labels which it is using; if you
quote a number from the JSON, quote the one that matches the case.

Then, on the same clock, run the live engine too:

```bash
uv run ffh draft recommend --json --top 8
```

It is about half a second a pick — the expensive thing was never the
recommendation, it was the *depth* behind it, and that is what the plan already
paid for. **Run both and reconcile.** They optimise different things and the
difference is informative:

- The plan maximises immediate starting-lineup gain, measured over thousands of
  worlds. It is the better answer to "who helps this roster most right now."
- `recommend` prices two things the plan cannot: a *fresh* survival probability
  for this exact board, and late-round upside (it deliberately buys variance
  after the starters are filled).

Measured on this exact board over 30 paired mock drafts against a static cheat
sheet, after the two model fixes that landed on draft day:

| policy | nominal | noise x2 |
|---|---|---|
| stored plan | +10.9 (t=3.5) | +10.6 (t=3.3) |
| **roster-aware plan** | **+16.8 (t=7.6)** | **+15.4 (t=5.9)** |
| live engine | +11.3 (t=3.1) | +14.8 (t=4.0) |

All three clear the baseline. **The roster-aware read — what the UI shows — is
the best of them.** The two fixes: the prior season is now read as a rate
rather than a raw total, and the engine now scores over replacement rather than
raw — it had been buying Josh Allen at pick 6 and scoring -45.1. So:

> **Do not test the flat-pick behaviour before the draft.** Run
> `ffh draft plan --at 76` right now, with only our keeper on the roster, and it
> shows healthy gains (13.1, 10.0, 7.1…) — because six empty starting slots make
> almost anyone look valuable. By pick 76 we will hold seven players and the
> same command correctly reports every candidate at 0.0. The `discriminating`
> flag is computed from the roster we actually have, so it is right live and
> misleading in a dry run.

**From pick 76 the plan stops having an opinion, and you must switch.**
`mean_gain` is a starting-lineup delta in VORP space, so a replacement-level
player adds exactly 0 by construction. Once our starting slots are full,
everyone left is at or below replacement and the column goes flat — at picks
**76 and 102 every candidate scores 0.0**, on the roster-aware path too, not
just the stored prior. The ordering there is arbitrary and reading row 1 off it
is inventing a preference the model does not have. Both the UI and
`ffh draft plan --at` detect this (`discriminating: false`) and refuse to name
a player; believe them.

So the real division of labour is:

- **Picks 6 through 67: the plan, roster-aware.** It discriminates the whole
  way (32.5 at pick 30, 21.2 at 43, 15.1 at 54, 5.1 at 67), and between 43 and
  67 the roster conditioning finds value the stored prior has already zeroed —
  Josh Jacobs 21.2 against a stored 0.00. That is where the edge lives.
- **Picks 76 and 102: `ffh draft recommend`, full stop.** Its upside term is
  the only thing left that separates candidates once VORP has bottomed out.
- **115 onward** the plan comes back, because the late-round ceiling bonus
  starts pricing bench upside.

- **Rounds 1-5, the two usually agree.** Take the plan's answer. The UI says
  "engine agrees: <name>" when they match — that line is your confirmation, and
  it costs the user nothing to wait for.
- **When they disagree, say so in a clause** and lean live if the gap is small
  and the round is late. The upside term is why. The UI shows the split in
  amber rather than picking a winner, deliberately.
- Use `recommend`'s survival number as the *argument* either way — the plan's
  `p_available` is a pre-draft prior, not a live probability.

Give **one recommendation and one sentence**, plus a fallback:

> **Take Bijan Robinson.** Last of the tier-2 RBs and only 18% likely to last to
> your pick at 41. If you'd rather have the WR, Nabers is the alternative but
> three comparable WRs should still be there next round.

That's the whole answer. Do not list eight players with analysis — the user has
a UI showing that. Your job is the call.

Rules for the call:

- **Lead with the pick.** Never open with reasoning.
- **The survival number is the argument.** "Won't last" beats "is good."
- **Say when it doesn't matter.** If the top three are within a point of each
  other, say "any of these three, take who you like" — that's faster and more
  honest than manufacturing a tiebreak.
- **Flag reaches.** If the engine's pick is 20+ spots above ADP, say so; the
  user may be able to wait a round and get them anyway.
- **Deviations are the user's call.** If they want a player the engine ranks
  lower, log it and move on. Don't relitigate. Do note in one clause if it
  creates a hole ("fine — that leaves you thin at TE, worth addressing by R9").

## Between picks

Use the gap productively, but stay ready:

- `ffh draft room` after every few picks. Watch the incoming-demand line: if
  the teams ahead of us need four receivers and three are left in the tier,
  say so before our turn, not after.
- Track our roster shape against the plan's target.
- If a top-30 player is falling well past ADP, flag it early so the user is
  ready when their turn comes.

Don't start long research tasks mid-draft. If something needs investigation,
note it and move on.

## If something breaks

- **The freshness stamp in the UI goes amber or red.** That is the first thing
  to watch — it means the last successful poll is >15s / >45s old, so the board
  on screen may be behind the room. Hit "Refresh now"; if it stays red, ESPN is
  down and you should fall back to the manual log.
- **ESPN draft room unreachable:** log every pick manually. `ffh draft room`,
  `ffh draft plan --at` and `ffh draft recommend` all read the manual log when
  ESPN is down. Nothing needs re-running.
- **The UI shows a "Plan is stale" banner.** It fires when the keeper set or an
  adjustments/calibration file changed after the plan was built. Before the
  draft, that means rebuild. **Mid-draft, do not rebuild** — note it and lean
  on `ffh draft recommend`, which needs no plan.
- **The plan file is missing or stale:** `ffh draft recommend` is fully
  self-contained and needs no plan. It is slower (~2s) but it is the same
  engine. Do not try to rebuild the plan mid-draft.
- **A keeper we didn't know about comes off the board:** just log the pick.
  Everything downstream conditions on who is actually gone.

## After the draft

Run `/weekly-review` for the first week, and ask the user to confirm the final
roster looks right in `ffh league teams`.
