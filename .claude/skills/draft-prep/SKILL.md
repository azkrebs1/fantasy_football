---
name: draft-prep
description: The recurring pre-draft research pass. Refreshes data, dispatches scouts, updates the draft plan, and reports what changed since last time. Run this every day or two in the week before the draft.
---

# Draft prep

A single pass of the pre-draft loop. Designed to be run repeatedly — most of the
value is in the diff between runs, not any single report.

## 1. Check the ground is solid

```bash
uv run ffh doctor
```

If it fails, fix that first and stop. Every downstream number depends on it.
Common causes: expired ESPN cookies, `league.id` unset, `draft.my_slot` unset.

Also confirm `config/keepers.yaml` has been filled in. If it's still the
template, the board is wrong — keepers are off the board and the engine doesn't
know it. Tell the user this is the highest-value thing they can do, and what
exactly to enter (player, round drafted last year, per team).

## 2. Refresh the data

```bash
uv run ffh cache clear
uv run ffh board --top 150 --fresh
uv run ffh draft keepers
```

## 3. Dispatch research

Run these in parallel — they don't depend on each other:

- **player-scout** — on the 25-40 players most likely to be live at our picks.
  Get those from `ffh draft mock --runs 60`, not from the overall top 40; a
  player who'll never reach our slot isn't worth researching. Also scout anyone
  whose ESPN projection looks stale versus current news.
- **league-scout** — refresh `research/league-book.md` from the keeper
  declarations and rosters.

Wait for both, then:

- **draft-strategist** — rebuild `research/draft-plan.md` using their output.

## 4. Verify the research actually landed

```bash
uv run ffh board --top 40
```

Adjustments only count if they moved the board. If a scout's entry didn't take,
the player name probably doesn't match ESPN's spelling — fix it.

## 5. Report

Tell the user, briefly:

- **What changed since the last run** — this is the main thing. New injuries,
  tier reshapes, players who moved more than a round.
- **Anything that needs a human decision** — a keeper that's genuinely a
  toss-up, a config value you couldn't verify, conflicting reports.
- **What you'd do differently at the draft** versus the last run.

Keep it short. If nothing meaningful changed, say that in one line — a quiet
report is a real result, not a failure.

## Notes

- Never edit `config/league.yaml` scoring values without asking. The user is
  unsure about the PPR setting; if you find evidence of the real value (e.g. in
  the ESPN settings that `ffh league scoring` prints), surface it and let them
  decide.
- Append a dated entry to `research/log.md` each run so the loop has memory.
