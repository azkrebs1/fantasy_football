# ffh — fantasy football harness

Draft and run an ESPN keeper league with an agent crew and a live war-room UI.

Two halves that need each other:

- **A deterministic engine** that re-scores every player under *your* exact
  scoring rules, values them against positional replacement, and answers "who do
  I take right now" with the probability they'll still be there next turn.
- **An agent crew** that researches what the projections don't know — camp
  reports, depth charts, injuries, your leaguemates' tendencies — and writes it
  back as bounded, sourced numbers the engine actually uses.

Neither is useful alone. Agents that make up projections are worse than no
agents; a model that can't read a beat report is stuck with stale ESPN numbers.

---

## Quick start

```bash
uv sync
uv run ffh demo            # see the whole engine work on synthetic data
```

Then point it at your league:

1. **League id** — from your ESPN URL: `fantasy.espn.com/football/league?leagueId=XXXXXXX`.
   Put it in `config/league.yaml` under `league.id`.
2. **Cookies** (private leagues) — `cp .env.example .env`, then paste `ESPN_S2`
   and `SWID` from Chrome DevTools → Application → Cookies → fantasy.espn.com.
3. **Check it**:
   ```bash
   uv run ffh doctor
   uv run ffh league teams     # find your team id
   uv run ffh draft order      # draft order + your slot, straight from ESPN
   ```

   You don't enter the draft order by hand. ESPN publishes the whole pick
   schedule before the draft starts, so `ffh draft order` reads the slot order,
   the round count, whether it snakes, and which picks are reserved for
   keepers.
4. **Fill in `config/keepers.yaml`** — ESPN exposes which *picks* are reserved
   for keepers, but not which player, so the names are yours to enter.
   `ffh draft keepers` cross-checks your entries against ESPN's reserved rounds.
5. **Open the war room**:
   ```bash
   uv run ffh serve           # http://127.0.0.1:8765
   ```

## The week before the draft

```
/draft-prep
```

Refreshes data, sends scouts at the players actually likely to reach your pick,
rebuilds `research/draft-plan.md`, and reports **what changed since last run**.
Run it every day or two — the diff is the point.

To have it run itself, `/loop 12h /draft-prep`, or `/schedule` for a cron-style
cloud routine.

## During the draft

```
/war-room
```

Picks are tracked from ESPN's draft room automatically (or logged manually, which
overrides ESPN when they disagree). When you're on the clock you get one call and
one sentence, because you have ninety seconds:

> **Take Bijan Robinson.** Last of the tier-2 RBs and only 18% likely to last to
> your pick at 41.

## Every week

```
/weekly-review
```

Start/sit with matchup and injury context, waiver claims ranked by what they do
to *your* lineup, and trades framed as messages you can actually send.

---

## What makes the numbers different

**Scoring is exact, not assumed.** ffh pulls your league's real `statId → points`
table out of ESPN and re-scores raw projected stat lines itself. ESPN's displayed
points are ignored. So `scoring.overrides.receptions: 0.2` genuinely re-values
every player — try `ffh demo --ppr 0` against `ffh demo --ppr 1` and watch the
board reorder. You said you weren't certain about the PPR value; change that one
line and everything downstream re-derives.

**Value is starting-lineup improvement, not projected points.** Adding a player
is worth whatever he adds to your *optimal starting lineup*. This is why the
engine knows your fourth running back is nearly worthless to you and possibly an
RB1 to someone else — which is exactly what makes a trade get accepted.

**Draft advice is VONA, not ranking.** What matters at pick 37 isn't who's best,
it's who won't be there at pick 56. ffh simulates the opponents' picks between
now and your next turn a few hundred times and prices each player by what you'd
lose by waiting.

**Keepers are surplus, not vibes.** A keeper is worth keeping if the player beats
what that round's pick would normally buy you. This league charges a pick two
rounds earlier than where the player went last year (drafted 11th → forfeits the
9th), and each keeper is priced against the pick its owner actually holds.

---

## Commands

| | |
|---|---|
| `ffh doctor` | config, credentials, connectivity |
| `ffh demo` | full engine on synthetic data |
| `ffh board --pos RB --top 40` | ranked, tiered, risk-adjusted board |
| `ffh draft order` | draft order, your slot, keeper-reserved picks |
| `ffh draft keepers` | keeper surplus for every declared keeper |
| `ffh prep` | one-shot refresh + what changed since last run |
| `ffh draft forecast-keepers` | predict the keepers nobody has declared |
| `ffh draft scenarios --runs 500` | drafts sampled over keeper uncertainty |
| `ffh draft mock --runs 60` | what actually falls to your slot |
| `ffh draft recommend` | live pick recommendation |
| `ffh draft pick "Name" --team me` | log a pick |
| `ffh weekly report --week 3` | full briefing |
| `ffh weekly trades` | mutually beneficial trades |
| `ffh news trending` / `news injuries` | Sleeper feed |
| `ffh research run` | measure the model's constants from league history |
| `ffh research show` | which constants are in force, measured vs prior |
| `ffh research backtest` | replay past drafts under different strategies |
| `ffh research league-book` | profile the other managers from their real drafts |
| `ffh serve` | the UI |

Add `--json` to anything an agent needs to parse.

## Configuration

`config/league.yaml` is the single source of truth — scoring, roster, draft,
keeper rules, model weights, risk aversion. `config/keepers.yaml` is the
hand-entered keeper list. `config/adjustments.yaml` is where the agents write
research findings; every entry carries a note, a source and a date so you can
audit why a player is ranked where they are.

## Research

The model ships with reasoned priors for positional volatility, ADP deviation
and replacement level. `ffh research run` replaces them with values measured
from this league's own history — five seasons of real drafts joined on
`espn_id` to nflverse production, rescored under the league's actual rules,
with consensus ADP from FantasyFootballCalculator.

Measured values land in `config/calibration.yaml`, which records the seasons
and timestamp they were fitted on. Everything downstream prefers the measured
value and falls back to the prior when no calibration exists, so the provenance
of every number stays visible.

`ffh research backtest` replays past drafts from your slot under
best-player-available, VORP, positional-need and VONA, scored on what players
actually did. Read the caveats it prints: the opponent model follows ADP, which
structurally favours best-player-available.

### Survival probability is fitted, not assumed

The number the engine leans on hardest is "will he still be there at my next
pick", and it was checked against five seasons of real drafts. It was badly
wrong: worse than a constant guess, claiming ~1% survival for players who
actually survived half the time. Two causes, both since fixed — keepers were
treated as available when they are off the board from pick 1, and a marginal
statistic was being used as a process parameter inside an argmin.

The noise scale is now fitted directly against the observed survival curve, and
reported probabilities are mapped through a fitted correction. Brier skill went
from -0.04 to +0.24. A displayed 40% means 40%.

One consequence worth knowing: highly-ranked players fall further in a keeper
league than intuition suggests, because consensus ADP comes from redraft
leagues while a dozen elite players are already off your board.

### Predicting the keepers nobody has declared

Undeclared keepers dominate everything else — a kept player is simply gone. A
team keeps whoever gives them the most surplus, and both inputs are available:
ESPN gives the rosters, and the league's own draft history gives the round each
player cost. `ffh draft forecast-keepers` turns that into a probability per
team, and `ffh draft scenarios` samples from it so availability at your picks
integrates over the uncertainty instead of assuming one version of the world.

## Data sources

- **ESPN v3** (read-only) — league settings, scoring, rosters, projections, ADP,
  live draft. Private leagues need cookies.
- **nflverse** (public) — historical player production, for measuring the
  model's constants rather than guessing them.
- **FantasyFootballCalculator** (public) — historical consensus ADP, the
  benchmark for how far this league strays from the market.
- **Sleeper** (public, no key) — injury designations with body part and practice
  participation, depth-chart order, and league-wide trending adds/drops. Used
  because ESPN's injury status is often stale; when they disagree, Sleeper wins.

ffh never writes to your ESPN league.

## Tests

```bash
uv run pytest tests/ -q
```

24 tests, fully offline against a synthetic league. They cover the things that
break quietly: PPR overrides actually propagating, the lineup optimizer matching
brute force, survival probability falling with draft distance, keeper surplus
having the right sign, VONA surviving the on-the-clock case, and ESPN's
placeholder pick rows not being mistaken for a completed draft.
