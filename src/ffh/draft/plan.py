"""Precomputed draft-day plan: run the scenarios now, look them up live.

The live engine (`ffh draft recommend`) already answers "who now?" in about two
seconds, which is fast enough on the clock. What it cannot afford on the clock
is *depth* -- thousands of worlds, integrated over keeper uncertainty, with a
fallback ladder worked out for every way the board might break.

So we do that here, once, before draft day, and persist the answer in a form
that is a dictionary lookup at draft time rather than a simulation.

The trick is choosing what to store. Storing whole simulated drafts is useless:
after ten real picks no simulated world matches the real one, so conditioning by
matching sequences degenerates to an empty set. Instead we store two marginals
per pick of ours, both of which stay valid no matter how the draft actually
breaks:

* ``p_available``  -- how often each player was still on the board at that pick.
  This is the prior, and it is what you read the night before.
* ``mean_gain``    -- averaged over the worlds where he *was* available, how
  much taking him improved our starting lineup, given the roster we plausibly
  had by then.

At draft time we already know exactly who is gone, so ``p_available`` is
replaced by fact: filter ``mean_gain`` to the players actually on the board and
sort. That is a conditional recommendation with thousands of simulated worlds
behind it, computed in microseconds, and it degrades gracefully -- an
unforeseen board still ranks every remaining player.

``mean_gain`` is stored in VORP space and as a starting-lineup delta, the same
quantity `weekly.lineup.marginal_value` uses, so it is comparable with what the
live engine prints.
"""

from __future__ import annotations

import json
import random
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from ..config import CONFIG_DIR, PROJECT_ROOT, Config, load_config
from ..models import Player, RosterSettings
from ..valuation import Board
from ..weekly.lineup import lineup_points
from .engine import adp_noise
from .keepers import evaluate_keepers, kept_player_ids, pick_number
from .simulate import (
    STREAM_ROUNDS_FROM_END,
    VORP_SCORER,
    _adp_key,
    ceiling_bonus,
    eligible_candidates,
)

PLAN_PATH = PROJECT_ROOT / "research" / "draft-day-plan.json"

# How many of the best available players to price at each of our picks. Wide
# enough that a badly broken board still finds ranked options this deep, narrow
# enough that the run stays affordable.
CANDIDATE_WIDTH = 50


@dataclass
class PickPlan:
    overall: int
    round_no: int
    gap_to_next: int
    candidates: list[dict] = field(default_factory=list)
    position_gain: dict[str, float] = field(default_factory=dict)
    taken_pct: list[list] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "overall": self.overall,
            "round": self.round_no,
            "gap_to_next": self.gap_to_next,
            "candidates": self.candidates,
            "position_gain": self.position_gain,
            "taken_pct": self.taken_pct,
        }


@dataclass
class DraftPlan:
    generated: str
    runs: int
    my_picks: list[int]
    teams: int
    rounds: int
    picks: dict[int, PickPlan] = field(default_factory=dict)
    tier_cliffs: dict[str, list] = field(default_factory=dict)
    # Players kept (and therefore off the board) when this plan was simulated.
    # Compared on read so a later declaration invalidates the plan loudly.
    keeper_ids: list[int] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "generated": self.generated,
            "runs": self.runs,
            "my_picks": self.my_picks,
            "teams": self.teams,
            "rounds": self.rounds,
            "tier_cliffs": self.tier_cliffs,
            "keeper_ids": sorted(self.keeper_ids),
            "picks": {str(k): v.as_dict() for k, v in sorted(self.picks.items())},
        }

    def save(self, path: Path | None = None) -> Path:
        dest = path or PLAN_PATH
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(self.as_dict(), indent=1), encoding="utf-8")
        return dest

    # -- the live half -----------------------------------------------------
    def advise(
        self,
        overall: int,
        taken_names: set[str],
        top_n: int = 8,
        my_roster: list[Player] | None = None,
        roster: RosterSettings | None = None,
        board: Board | None = None,
    ) -> list[dict]:
        """Ranked advice for `overall`, given who is actually gone.

        A dictionary lookup, not a simulation: this is what makes the plan
        usable while you are on the clock. `taken_names` are matched
        case-insensitively because they arrive from ESPN, the manual log and
        the board by three different routes.

        Pass `my_roster` (with `roster` and `board`) to re-score against the
        team we ACTUALLY hold. The stored `mean_gain` is averaged over the
        rosters we happened to have in simulation, which is the right prior the
        night before and the wrong number on the clock: by round 7 our real
        roster is one specific shape, and the marginal value of another running
        back to a team already holding three is not the average over worlds
        where we held one. Re-scoring is a handful of lineup evaluations --
        still microseconds, still no simulation -- and it is the one thing the
        precomputed plan cannot know in advance.

        Falls back to the stored ordering when no roster is supplied, so the
        night-before read is unchanged.
        """
        gone = {n.strip().lower() for n in taken_names}
        plan = self.picks.get(int(overall)) or self._nearest(int(overall))
        if plan is None:
            return []
        rows = [c for c in plan.candidates if c["name"].strip().lower() not in gone]

        if my_roster is not None and roster is not None and board is not None:
            base = lineup_points(my_roster, roster, VORP_SCORER)
            pos_counts: dict[str, int] = {}
            for p in my_roster:
                pos_counts[p.position] = pos_counts.get(p.position, 0) + 1
            round_no = plan.round_no
            scored = []
            for c in rows:
                p = board.by_id(int(c["id"]))
                if p is None:
                    continue
                gain = lineup_points([*my_roster, p], roster, VORP_SCORER) - base
                if round_no > roster.starters_total:
                    gain += ceiling_bonus(p, pos_counts, roster)
                row = dict(c)
                row["prior_gain"] = c["mean_gain"]
                row["mean_gain"] = round(gain, 2)
                scored.append(row)
            if scored:
                rows = scored

        rows.sort(key=lambda c: c["mean_gain"], reverse=True)
        return rows[:top_n]

    def _nearest(self, overall: int) -> PickPlan | None:
        """Fall back to the closest planned pick, so a traded pick still reads."""
        if not self.picks:
            return None
        return self.picks[min(self.picks, key=lambda p: abs(p - overall))]

    def staleness(
        self, current_keepers: set[int] | None = None, path: Path | None = None
    ) -> list[str]:
        """Inputs that have changed since this plan was simulated.

        A plan is a frozen answer to "who will be there and what are they
        worth", and the single biggest input to that is which players are kept
        -- a keeper is simply gone from pick 1. This league's keeper deadline
        falls the day BEFORE the draft, so a plan built even a few hours early
        can be answering a question about a board that no longer exists. On
        2026-08-28 three keepers were declared and a fourth changed rounds
        inside a 48-hour window, one of them the board's 4th-ranked player.

        Keepers are compared by player id rather than by file mtime, because
        `config/keepers.yaml` gets edited for its comments and notes far more
        often than for its entries, and a staleness warning that fires on a
        comment change is one that gets ignored on the day it matters.
        Everything else is a cheap mtime check.
        """
        src = path or PLAN_PATH
        warnings: list[str] = []

        if current_keepers is not None:
            if not self.keeper_ids:
                # Written before this field existed. We cannot tell whether the
                # keeper set moved, and "cannot tell" must not be reported as
                # "changed" -- a warning that is wrong once is ignored twice.
                if current_keepers:
                    warnings.append(
                        "an unknown keeper set (this plan predates the check; "
                        "rebuild once to record it)"
                    )
            else:
                before, now = set(self.keeper_ids), set(current_keepers)
                if before != now:
                    added, dropped = len(now - before), len(before - now)
                    bits = []
                    if added:
                        bits.append(f"{added} newly kept")
                    if dropped:
                        bits.append(f"{dropped} no longer kept")
                    warnings.append("the keeper set (" + ", ".join(bits) + ")")

        if not src.exists():
            return warnings
        built = src.stat().st_mtime
        for label, dep in (
            ("config/adjustments.yaml", CONFIG_DIR / "adjustments.yaml"),
            ("config/calibration.yaml", CONFIG_DIR / "calibration.yaml"),
        ):
            try:
                if dep.exists() and dep.stat().st_mtime > built:
                    warnings.append(label)
            except OSError:  # noqa: PERF203 - a missing dep is simply not stale
                continue
        return warnings

    @classmethod
    def load(cls, path: Path | None = None) -> DraftPlan | None:
        src = path or PLAN_PATH
        if not src.exists():
            return None
        raw = json.loads(src.read_text(encoding="utf-8"))
        plan = cls(
            generated=raw.get("generated", ""),
            runs=int(raw.get("runs", 0)),
            my_picks=list(raw.get("my_picks") or []),
            teams=int(raw.get("teams", 12)),
            rounds=int(raw.get("rounds", 17)),
            tier_cliffs=raw.get("tier_cliffs") or {},
            keeper_ids=[int(x) for x in (raw.get("keeper_ids") or [])],
        )
        for key, val in (raw.get("picks") or {}).items():
            plan.picks[int(key)] = PickPlan(
                overall=int(val["overall"]),
                round_no=int(val.get("round", 0)),
                gap_to_next=int(val.get("gap_to_next", 0)),
                candidates=val.get("candidates") or [],
                position_gain=val.get("position_gain") or {},
                taken_pct=val.get("taken_pct") or [],
            )
        return plan


def build_plan(
    board: Board,
    config: Config | None = None,
    runs: int = 2000,
    seed: int = 20260829,
    own_picks: list[int] | None = None,
) -> DraftPlan:
    """Simulate `runs` drafts, recording availability and value at our picks."""
    cfg = config or load_config()
    teams = cfg.num_teams
    rounds = int(cfg.get("draft.rounds", 15))
    snake = str(cfg.get("draft.type", "snake")).lower() == "snake"
    slot = int(cfg.get("draft.my_slot") or 1)
    roster: RosterSettings = board.roster or RosterSettings(teams=teams)

    my_picks = sorted(
        own_picks or [pick_number(r, slot, teams, snake) for r in range(1, rounds + 1)]
    )
    pick_set = set(my_picks)

    pre_taken: set[int] = set()
    # Our own keepers start ON our roster in every simulated world. He is a
    # player we already own, so the marginal value of every candidate has to be
    # measured against a lineup that already contains him -- simulating from an
    # empty roster overstates what another back at his position is worth, which
    # is exactly the bias the plan is supposed to be free of.
    my_keepers: list[Player] = []
    if cfg.get("keepers.enabled", True):
        try:
            verdicts = evaluate_keepers(board, cfg)
            pre_taken = kept_player_ids(verdicts)
            my_keepers = [
                v.player for v in verdicts if v.entry.is_me and v.player is not None
            ]
        except Exception:  # noqa: BLE001 - keepers are optional
            pre_taken = set()

    ranked = board.ranked()
    rank_index = {p.id: i + 1 for i, p in enumerate(ranked)}
    universe = [p for p in ranked if p.id not in pre_taken][: teams * rounds + 80]
    stream_round = max(1, rounds - STREAM_ROUNDS_FROM_END + 1)
    rng = random.Random(seed)

    # seen[pick][player_id] -> worlds where he was available and priced
    seen: dict[int, dict[int, int]] = {p: defaultdict(int) for p in my_picks}
    gain_sum: dict[int, dict[int, float]] = {p: defaultdict(float) for p in my_picks}
    taken: dict[int, dict[str, int]] = {p: defaultdict(int) for p in my_picks}
    pos_gain: dict[int, dict[str, float]] = {p: defaultdict(float) for p in my_picks}
    pos_n: dict[int, dict[str, int]] = {p: defaultdict(int) for p in my_picks}
    # First pick at which each position's tier ran dry, per world.
    cliff: dict[tuple[str, int], list[int]] = defaultdict(list)

    for _ in range(runs):
        available = {p.id: p for p in universe}
        my_roster: list[Player] = list(my_keepers)
        pos_counts: dict[str, int] = {}
        for kept in my_keepers:
            pos_counts[kept.position] = pos_counts.get(kept.position, 0) + 1
        tier_alive: set[tuple[str, int]] = {
            (p.position, p.tier) for p in universe if p.tier
        }

        for overall in range(1, teams * rounds + 1):
            if not available:
                break
            round_no = (overall - 1) // teams + 1

            if overall in pick_set:
                base = lineup_points(my_roster, roster, VORP_SCORER)
                picks_left = sum(1 for q in pick_set if q >= overall)
                pool = eligible_candidates(
                    available, pos_counts, roster, round_no, stream_round,
                    picks_left, width=CANDIDATE_WIDTH,
                )
                best, best_gain = None, float("-inf")
                for cand in pool:
                    gain = lineup_points([*my_roster, cand], roster, VORP_SCORER) - base
                    if round_no > roster.starters_total:
                        gain += ceiling_bonus(cand, pos_counts, roster)
                    seen[overall][cand.id] += 1
                    gain_sum[overall][cand.id] += gain
                    pos_gain[overall][cand.position] += gain
                    pos_n[overall][cand.position] += 1
                    if gain > best_gain:
                        best, best_gain = cand, gain
                if best is None:
                    best = max(available.values(), key=lambda p: p.vorp)
                my_roster.append(best)
                pos_counts[best.position] = pos_counts.get(best.position, 0) + 1
                taken[overall][best.name] += 1
                available.pop(best.id, None)
            else:
                noise = adp_noise(overall)
                pick = min(
                    available.values(),
                    key=lambda p: _adp_key(p, rank_index) + rng.gauss(0, noise),
                )
                available.pop(pick.id, None)

            # Note the pick at which each (position, tier) emptied.
            for key in list(tier_alive):
                pos, tier = key
                if not any(
                    p.position == pos and p.tier == tier for p in available.values()
                ):
                    cliff[key].append(overall)
                    tier_alive.discard(key)

    by_id = {p.id: p for p in universe}
    plan = DraftPlan(
        generated=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        runs=runs,
        my_picks=my_picks,
        teams=teams,
        rounds=rounds,
        keeper_ids=sorted(pre_taken),
    )
    for i, overall in enumerate(my_picks):
        nxt = my_picks[i + 1] if i + 1 < len(my_picks) else None
        rows = []
        for pid, n in seen[overall].items():
            p = by_id.get(pid)
            if p is None:
                continue
            rows.append(
                {
                    "id": pid,
                    "name": p.name,
                    "position": p.position,
                    "team": p.pro_team,
                    "tier": p.tier,
                    "vorp": round(p.vorp, 1),
                    "adp": p.average_draft_position,
                    "p_available": round(n / runs, 3),
                    "mean_gain": round(gain_sum[overall][pid] / max(n, 1), 2),
                }
            )
        rows.sort(key=lambda r: r["mean_gain"], reverse=True)
        plan.picks[overall] = PickPlan(
            overall=overall,
            round_no=(overall - 1) // teams + 1,
            gap_to_next=(nxt - overall - 1) if nxt else 0,
            candidates=rows[:120],
            position_gain={
                pos: round(pos_gain[overall][pos] / max(pos_n[overall][pos], 1), 2)
                for pos in sorted(pos_gain[overall])
            },
            taken_pct=[
                [nm, round(c / runs, 3)]
                for nm, c in sorted(
                    taken[overall].items(), key=lambda kv: -kv[1]
                )[:8]
            ],
        )

    cliffs: dict[str, list] = defaultdict(list)
    for (pos, tier), picks_ in sorted(cliff.items()):
        if len(picks_) < runs * 0.2:
            continue
        picks_.sort()
        cliffs[pos].append(
            {
                "tier": tier,
                "median_pick_empty": picks_[len(picks_) // 2],
                "p10": picks_[int(0.10 * len(picks_))],
                "p90": picks_[int(0.90 * len(picks_))],
            }
        )
    plan.tier_cliffs = {k: sorted(v, key=lambda d: d["tier"]) for k, v in cliffs.items()}
    return plan


def render_plan(plan: DraftPlan, detail: int = 6) -> str:
    """The night-before read: what is likely there, and what to do about it."""
    lines = [
        f"Draft-day plan -- {plan.runs} simulated drafts, generated {plan.generated}",
        f"our picks: {', '.join(str(p) for p in plan.my_picks)}",
        "=" * 72,
    ]
    for overall in plan.my_picks:
        pp = plan.picks.get(overall)
        if not pp:
            continue
        lines.append("")
        lines.append(
            f"--- pick {overall} (round {pp.round_no}) -- "
            f"{pp.gap_to_next} picks until we're up again ---"
        )
        for c in pp.candidates[:detail]:
            lines.append(
                f"   {c['name']:<24} {c['position']:<4} t{c['tier']:<2} "
                f"gain {c['mean_gain']:6.1f}   there {c['p_available']:.0%}"
            )
        if pp.taken_pct:
            best = ", ".join(f"{n} {p:.0%}" for n, p in pp.taken_pct[:3])
            lines.append(f"   most often taken: {best}")
    if plan.tier_cliffs:
        lines.append("")
        lines.append("Tier cliffs -- the pick by which a tier is typically gone:")
        for pos in ("RB", "WR", "TE", "QB"):
            for row in plan.tier_cliffs.get(pos, [])[:4]:
                lines.append(
                    f"   {pos} tier {row['tier']}: empty by pick "
                    f"{row['median_pick_empty']}  (p10 {row['p10']}, p90 {row['p90']})"
                )
    return "\n".join(lines)
