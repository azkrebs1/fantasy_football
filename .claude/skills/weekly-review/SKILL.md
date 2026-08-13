---
name: weekly-review
description: The in-season weekly pass — start/sit, waiver claims, trade targets, injury check. Run once midweek for planning and again before Sunday kickoff for final lineup calls.
---

# Weekly review

## 1. Build the numeric briefing

```bash
uv run ffh weekly report --week N
```

This produces the matchup projection, optimal lineup, coin-flip calls, injury
list, waiver targets and trade candidates. Everything downstream builds on it —
read it before dispatching anyone.

## 2. Dispatch, in parallel

- **matchup-analyst** — start/sit, with matchup, weather, game script and injury
  reality layered on the projections.
- **trade-analyst** — trade targets and the actual pitch to send.

Only run the trade pass on the midweek run. Before kickoff, lineups are the only
thing that matters.

## 3. Waivers

The briefing ranks free agents by how much they'd improve *our* starting lineup,
not by raw projection. Cross-check against `uv run ffh news trending --direction add`:
a player trending hard who isn't in our waiver list is usually someone whose
projection hasn't caught up to a role change — worth a look, and worth a
player-scout dispatch if the user has a claim to spend.

State claims in priority order with a bid if the league uses FAAB, and say who
to drop.

## 4. Report

Structure it as decisions, in this order:

1. **Lineup changes** — only the slots that should change from what's currently
   set. If nothing should change, say "lineup is already optimal" and stop.
2. **Waiver claims** — ranked, with the drop.
3. **Trades worth proposing** — with the message to send.
4. **Watch list** — anything that could change by Sunday (questionable tags,
   camp battles, weather in outdoor games).

Lead with the decisions. Reasoning goes underneath, and only where it's
non-obvious.

## Timing

- **Midweek (Tue/Wed):** waivers and trades. Full pass.
- **Before kickoff (Sun AM):** lineup only. Check late-breaking inactives — this
  is when "questionable" resolves, and it's the highest-value run of the week.

## Guardrails

- Say what's already locked if games have started.
- If the user is projected to lose badly, say so and shift to variance
  explicitly — the safe lineup loses that matchup. The reverse applies when
  heavily favoured.
- Append a dated summary to `research/log.md` so the season has a record and
  bad calls are reviewable.
