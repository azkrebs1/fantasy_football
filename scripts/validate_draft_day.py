"""Does the draft-day machinery actually earn its keep?

This is the validation that matters for how we intend to draft. It is NOT an
attempt to beat ESPN's projections -- we take the board as given and hold it
fixed for every policy. What it measures is the thing we actually claim an edge
on: that *tracking exactly who is gone, and shaping the roster around what is
left*, converts the same projections into more starting-lineup points than a
printed cheat sheet does.

Four policies draft from our real slot against the same opponents, with paired
seeds (common random numbers) so the comparison is not swamped by which world
each one happened to draw:

  cheatsheet   best available by VORP, subject only to position limits. This is
               the "print the top 200 and cross names off" baseline, and it is
               what most of the league is doing. It never looks at our roster
               and never looks ahead.
               Note this is a DELIBERATELY STRONG version of that baseline: it
               goes through `eligible_candidates`, so it respects position
               limits, holds off on K/D-ST until the streaming window, and is
               forced to fill those mandatory slots before the draft ends. A
               naive cheat sheet leaves a starting slot empty and loses ~100
               points to that alone, which would flatter every other policy
               here for a reason that has nothing to do with draft strategy.
  plan         `DraftPlan.advise()` -- the precomputed plan, filtered by who is
               actually gone. This is what we intend to use on the clock.
  plan+roster  the same stored candidate set, but re-scored live against the
               roster we ACTUALLY hold rather than the average simulated one.
  live         the full `recommend()` engine, ~2s a pick. The gold standard,
               and the thing the plan is trying to approximate for free.

Scored three ways, because one number would hide the interesting part:

  vorp_lineup  optimal starting lineup in VORP space -- the objective the
               engine optimises, and per CLAUDE.md the right way to compare two
               rosters (raw totals are dominated by the ~110-point QB spread
               that every team pays regardless).
  raw_lineup   the same lineup scored raw, reported alongside and never instead.
  realised     decisions still made on projections, but the roster scored on a
               sampled *outcome* -- each player's true season drawn from
               N(blended_points, stdev). Projections are wrong; a policy that
               only wins when its own numbers are right has not proven much.

Run:  uv run python scripts/validate_draft_day.py --runs 40
"""

from __future__ import annotations

import argparse
import random
import statistics
import sys
import time
from collections import defaultdict

from ffh.cli import _board
from ffh.draft.engine import DraftPick, DraftState, adp_noise, recommend
from ffh.draft.keepers import evaluate_keepers, kept_player_ids, pick_number
from ffh.draft.live import draft_meta_from_espn
from ffh.draft.plan import CANDIDATE_WIDTH, DraftPlan, build_plan
from ffh.draft.simulate import (
    STREAM_ROUNDS_FROM_END,
    VORP_SCORER,
    _adp_key,
    ceiling_bonus,
    eligible_candidates,
)
from ffh.espn.client import ESPNClient
from ffh.models import Player, RosterSettings
from ffh.weekly.lineup import lineup_points, marginal_value


# --------------------------------------------------------------------------
# world setup
# --------------------------------------------------------------------------
def our_picks(cfg, board) -> list[int]:
    """ESPN's own pick ownership, falling back to snake math if it is down.

    Never derive this from the slot alone -- this league trades picks, and we
    hold 76 and 93 rather than the 78 and 91 snake math predicts.

    Our keeper-reserved pick is then SUBTRACTED, exactly as `build_state` and
    `ffh draft plan --build` do. It is ours, but it is not a selection -- ESPN
    assigns the keeper there -- so we hold 17 picks and make 16.

    Leaving it in silently corrupted this very benchmark. The plan is built
    over 16 picks and has no entry for 93, so `_nearest(93)` served it pick
    102's marginals: the right ranking for the wrong pick, 26 selections later.
    That is a measurement artefact and not a property of the plan, and it hit
    the plain stored plan hardest (+5.2 against a cheat sheet, versus +18.0 for
    the roster-aware path, which recomputes gains live and so shrugged it off).
    A benchmark that penalises the policy under test for the harness's own
    bookkeeping will send you optimising the wrong thing.
    """
    rounds = int(cfg.get("draft.rounds", 15))
    slot = int(cfg.get("draft.my_slot") or 1)
    teams = cfg.num_teams
    snake = str(cfg.get("draft.type", "snake")).lower() == "snake"
    try:
        with ESPNClient(cfg) as client:
            meta = draft_meta_from_espn(client)
        if meta:
            owned = meta.picks_for(cfg.my_team_id)
            reserved = {
                o for t, _r, o in meta.reserved_keepers
                if cfg.my_team_id is not None and t == cfg.my_team_id
            }
            if owned and reserved:
                trimmed = [o for o in owned if o not in reserved]
                if trimmed:
                    print(
                        f"  [excluding keeper-reserved pick(s) {sorted(reserved)}"
                        f" -- {len(trimmed)} real selections]"
                    )
                    owned = trimmed
            if owned:
                return owned
    except Exception as exc:  # noqa: BLE001
        print(f"  [ESPN schedule unavailable ({exc}); using snake math]")
    return [pick_number(r, slot, teams, snake) for r in range(1, rounds + 1)]


def keeper_ids(board, cfg) -> set[int]:
    if not cfg.get("keepers.enabled", True):
        return set()
    try:
        return kept_player_ids(evaluate_keepers(board, cfg))
    except Exception:  # noqa: BLE001
        return set()


# --------------------------------------------------------------------------
# policies
# --------------------------------------------------------------------------
class Ctx:
    """Everything a policy is allowed to see when it is on the clock."""

    def __init__(self, available, my_roster, pos_counts, overall, round_no,
                 picks_left, roster, stream_round, taken_names, all_picks):
        self.available = available
        self.my_roster = my_roster
        self.pos_counts = pos_counts
        self.overall = overall
        self.round_no = round_no
        self.picks_left = picks_left
        self.roster = roster
        self.stream_round = stream_round
        self.taken_names = taken_names
        self.all_picks = all_picks

    def pool(self, width=CANDIDATE_WIDTH):
        return eligible_candidates(
            self.available, self.pos_counts, self.roster, self.round_no,
            self.stream_round, self.picks_left, width=width,
        )


def policy_cheatsheet(ctx: Ctx) -> Player:
    """Top of the board by VORP. No roster awareness, no look-ahead."""
    pool = ctx.pool()
    return pool[0] if pool else max(ctx.available.values(), key=lambda p: p.vorp)


def _rescore(ctx: Ctx, cands: list[Player]) -> Player:
    """Argmax of live starting-lineup gain against the roster we really hold."""
    base = lineup_points(ctx.my_roster, ctx.roster, VORP_SCORER)
    best, best_gain = None, float("-inf")
    for c in cands:
        gain = lineup_points([*ctx.my_roster, c], ctx.roster, VORP_SCORER) - base
        if ctx.round_no > ctx.roster.starters_total:
            gain += ceiling_bonus(c, ctx.pos_counts, ctx.roster)
        if gain > best_gain:
            best, best_gain = c, gain
    return best


def make_plan_policy(plan: DraftPlan, rescore: bool):
    """Read the stored plan. `rescore` is the proposed roster-conditioning fix."""
    by_name = {}

    def policy(ctx: Ctx) -> Player:
        if not by_name:
            by_name.update({p.name.strip().lower(): p for p in ctx.available.values()})
        rows = plan.advise(ctx.overall, ctx.taken_names, top_n=200)
        cands = []
        for r in rows:
            p = ctx.available.get(r["id"])
            if p is None:
                continue
            # The plan's stored candidate list is not filtered for OUR roster,
            # so a policy reading it still has to respect position limits and
            # the K/D-ST streaming window -- otherwise it drafts a third TE.
            if p in ctx.pool(width=400):
                cands.append(p)
        if not cands:
            # A board broken far enough that nothing stored is left. Degrade to
            # the cheat sheet rather than returning nothing.
            return policy_cheatsheet(ctx)
        if rescore:
            return _rescore(ctx, cands[:CANDIDATE_WIDTH])
        return cands[0]

    return policy


def make_live_policy(board, cfg, n_sims: int, own: list[int]):
    """The full engine. Slow; this is the standard the plan is judged against."""
    teams = cfg.num_teams
    rounds = int(cfg.get("draft.rounds", 15))
    slot = int(cfg.get("draft.my_slot") or 1)

    def policy(ctx: Ctx) -> Player:
        state = DraftState(
            teams=teams, rounds=rounds, my_slot=slot, snake=True,
            picks=[DraftPick(overall=o, team_id=0, player_id=None)
                   for o in range(1, ctx.overall)],
            my_roster=list(ctx.my_roster),
            taken_ids=set(ctx.all_picks),
            own_picks=own,
        )
        recs = recommend(board, state, cfg, top_n=5, n_sims=n_sims, seed=ctx.overall)
        for r in recs:
            if r.player.id in ctx.available and r.player in ctx.pool(width=400):
                return r.player
        return policy_cheatsheet(ctx)

    return policy


# --------------------------------------------------------------------------
# the draft itself
# --------------------------------------------------------------------------
def run_draft(board, cfg, policy, seed, own, pre_taken, universe, rank_index,
              noise_mult=1.0):
    """One draft from our slot. Opponents follow ADP with measured noise."""
    teams = cfg.num_teams
    rounds = int(cfg.get("draft.rounds", 15))
    roster: RosterSettings = board.roster or RosterSettings(teams=teams)
    stream_round = max(1, rounds - STREAM_ROUNDS_FROM_END + 1)
    rng = random.Random(seed)
    pick_set = set(own)

    available = {p.id: p for p in universe}
    my_roster: list[Player] = []
    pos_counts: dict[str, int] = {}
    taken_ids: set[int] = set(pre_taken)
    taken_names: set[str] = set()
    chosen: list[tuple[int, Player]] = []

    for overall in range(1, teams * rounds + 1):
        if not available:
            break
        round_no = (overall - 1) // teams + 1
        if overall in pick_set:
            ctx = Ctx(
                available, my_roster, pos_counts, overall, round_no,
                sum(1 for q in pick_set if q >= overall), roster, stream_round,
                set(taken_names), taken_ids,
            )
            pick = policy(ctx)
            my_roster.append(pick)
            pos_counts[pick.position] = pos_counts.get(pick.position, 0) + 1
            chosen.append((overall, pick))
        else:
            noise = adp_noise(overall) * noise_mult
            pick = min(
                available.values(),
                key=lambda p: _adp_key(p, rank_index) + rng.gauss(0, noise),
            )
        available.pop(pick.id, None)
        taken_ids.add(pick.id)
        taken_names.add(pick.name.strip().lower())

    return my_roster, chosen


def score(my_roster, roster, outcome=None):
    vorp = lineup_points(my_roster, roster, VORP_SCORER)
    raw = lineup_points(my_roster, roster, lambda p: p.blended_points)
    out = None
    if outcome is not None:
        out = lineup_points(my_roster, roster, lambda p: outcome.get(p.id, 0.0))
    return vorp, raw, out


# --------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=40, help="Paired drafts per policy.")
    ap.add_argument("--plan-runs", type=int, default=1200,
                    help="Sims behind the plan under test.")
    ap.add_argument("--live-sims", type=int, default=200)
    ap.add_argument("--noise-mult", type=float, default=1.0,
                    help="Stress the opponent model: >1 = a weirder league.")
    ap.add_argument("--skip-live", action="store_true",
                    help="Drop the slow gold-standard policy.")
    args = ap.parse_args()

    cfg, board = _board()
    roster: RosterSettings = board.roster or RosterSettings(teams=cfg.num_teams)
    own = our_picks(cfg, board)
    pre_taken = keeper_ids(board, cfg)
    teams, rounds = cfg.num_teams, int(cfg.get("draft.rounds", 15))

    ranked = board.ranked()
    rank_index = {p.id: i + 1 for i, p in enumerate(ranked)}
    universe = [p for p in ranked if p.id not in pre_taken][: teams * rounds + 80]

    print(f"our picks     : {own}")
    print(f"keepers off   : {len(pre_taken)} players")
    print(f"pool          : {len(universe)} players, {teams} teams x {rounds} rounds")

    # The plan under test is built on ITS OWN seed; the test worlds below use a
    # disjoint seed range, so the plan is never validated on the worlds it was
    # fitted to.
    print(f"\nbuilding plan ({args.plan_runs} sims)…", flush=True)
    t0 = time.time()
    plan = build_plan(board, cfg, runs=args.plan_runs, seed=777_001, own_picks=own)
    print(f"  built in {time.time() - t0:.0f}s")

    policies = {
        "cheatsheet": policy_cheatsheet,
        "plan": make_plan_policy(plan, rescore=False),
        "plan+roster": make_plan_policy(plan, rescore=True),
    }
    if not args.skip_live:
        policies["live"] = make_live_policy(board, cfg, args.live_sims, own)

    # One sampled outcome per world, shared across policies: the same season
    # happens to everyone, only the roster differs.
    outcomes = {}
    for w in range(args.runs):
        r = random.Random(900_000 + w)
        outcomes[w] = {
            p.id: max(0.0, r.gauss(p.blended_points, p.stdev or 0.0))
            for p in universe
        }

    results: dict[str, dict[str, list[float]]] = {
        k: defaultdict(list) for k in policies
    }
    rosters: dict[str, list] = {k: [] for k in policies}

    for w in range(args.runs):
        seed = 500_000 + w                      # paired across policies
        for name, pol in policies.items():
            t = time.time()
            my_roster, chosen = run_draft(
                board, cfg, pol, seed, own, pre_taken, universe, rank_index,
                noise_mult=args.noise_mult,
            )
            v, raw, real = score(my_roster, roster, outcomes[w])
            results[name]["vorp"].append(v)
            results[name]["raw"].append(raw)
            results[name]["real"].append(real)
            results[name]["secs"].append(time.time() - t)
            rosters[name].append(chosen)
        if (w + 1) % 10 == 0:
            print(f"  {w + 1}/{args.runs} worlds", flush=True)

    # ---- report ----------------------------------------------------------
    print("\n" + "=" * 78)
    print(f"POLICY HEAD-TO-HEAD -- {args.runs} paired worlds"
          f"{'' if args.noise_mult == 1 else f', opponent noise x{args.noise_mult}'}")
    print("=" * 78)
    base = results["cheatsheet"]
    hdr = (f"{'policy':<13}{'vorp lineup':>13}{'vs sheet':>10}{'paired sd':>11}"
           f"{'raw':>9}{'realised':>10}{'win%':>7}{'s/draft':>9}")
    print(hdr)
    print("-" * len(hdr))
    for name in policies:
        r = results[name]
        d = [a - b for a, b in zip(r["vorp"], base["vorp"])]
        wins = sum(1 for x in d if x > 0) / len(d)
        sd = statistics.stdev(d) if len(d) > 1 and any(d) else 0.0
        print(f"{name:<13}{statistics.mean(r['vorp']):>13.1f}"
              f"{statistics.mean(d):>+10.1f}{sd:>11.1f}"
              f"{statistics.mean(r['raw']):>9.0f}"
              f"{statistics.mean(r['real']):>10.0f}"
              f"{wins:>7.0%}{statistics.mean(r['secs']):>9.2f}")

    print("\n'vs sheet' is the paired mean difference in VORP-space starting"
          "\nlineup points. Paired sd is the sd OF THAT DIFFERENCE, so the"
          "\nstandard error is sd/sqrt(runs) -- that, not the raw spread"
          "\nbetween worlds, is what says whether a gap is real.")
    for name in policies:
        if name == "cheatsheet":
            continue
        d = [a - b for a, b in zip(results[name]["vorp"], base["vorp"])]
        se = (statistics.stdev(d) / (len(d) ** 0.5)) if len(d) > 1 else 0.0
        t = statistics.mean(d) / se if se else float("inf")
        print(f"  {name:<13} {statistics.mean(d):+7.1f} +/- {se:.1f}  (t = {t:.1f})")

    # ---- where the policies disagree ------------------------------------
    if "live" in policies:
        agree = defaultdict(lambda: [0, 0])
        for w in range(args.runs):
            for (o1, p1), (o2, p2) in zip(rosters["plan"][w], rosters["live"][w]):
                agree[o1][1] += 1
                if p1.id == p2.id:
                    agree[o1][0] += 1
        print("\nplan vs live -- same player taken, by pick:")
        for o in sorted(agree):
            hit, n = agree[o]
            print(f"   pick {o:<4} round {(o - 1) // teams + 1:<3} {hit / n:.0%}")

    print("\nMost-taken player by policy, at each of our picks:")
    for i, o in enumerate(own):
        cells = []
        for name in policies:
            c = defaultdict(int)
            for w in range(args.runs):
                if i < len(rosters[name][w]):
                    c[rosters[name][w][i][1].name] += 1
            if c:
                nm, k = max(c.items(), key=lambda kv: kv[1])
                cells.append(f"{name}={nm.split()[-1][:11]}({k / args.runs:.0%})")
        print(f"   {o:<4} " + "  ".join(cells))
    return 0


if __name__ == "__main__":
    sys.exit(main())
