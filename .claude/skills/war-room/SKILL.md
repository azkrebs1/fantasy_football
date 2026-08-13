---
name: war-room
description: Live draft mode. Tracks picks as they happen, re-ranks continuously, and gives a fast call when the user is on the clock. Use during the draft itself.
---

# War room

Live draft. The constraint is the clock: the user has ~90 seconds. Optimize for
speed and decisiveness, not thoroughness.

## Before the draft starts

1. `uv run ffh doctor` — confirm ESPN is reachable and the slot is set.
2. `uv run ffh draft reset --yes` — clear any leftover log from mock drafts.
3. Open the UI: `uv run ffh serve`, then http://127.0.0.1:8765. The user drives
   from there; you handle the reasoning the UI doesn't do.
4. Read `research/draft-plan.md` and `research/league-book.md` into context
   now. Don't read them mid-draft.

Carry these into the draft so you're not deriving them under a clock:

- Our slot is **6**: picks 6, 19, 30, 43, 54… A 12-pick gap between the first
  and second selection, then 10. The long gap is where tier cliffs bite.
- **WR starters are exhausted by round 5, RB by round 6.** If you're choosing
  between comparable RB and WR early, the receiver is the scarcer asset here.
- This league waits on QB and TE (round 6 median for both), so those positions
  will still have bodies later — but the value does decay, so don't wait
  forever.
- Two keepers are off the board (Judkins, Skattebo) plus any declared since.

## The loop

Each time picks happen:

```bash
uv run ffh draft recommend --json --top 8
```

Pick tracking is automatic if ESPN's draft room is live. It lags a few seconds,
so if the user tells you a pick before ESPN reports it, log it manually — the
manual log overrides ESPN:

```bash
uv run ffh draft pick "Player Name" --team other
uv run ffh draft pick "Player Name" --team me
```

## When the user is on the clock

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

- Watch for runs. Three RBs off the board in four picks changes what falls to
  us — mention it.
- Track our roster shape against the plan's target.
- If a top-30 player is falling well past ADP, flag it early so the user is
  ready when their turn comes.

Don't start long research tasks mid-draft. If something needs investigation,
note it and move on.

## After the draft

Run `/weekly-review` for the first week, and ask the user to confirm the final
roster looks right in `ffh league teams`.
