"""Full-draft Monte Carlo, for prep rather than live use.

Answers the questions you actually care about the week before a draft:
  - from my slot, who realistically falls to me in each round?
  - which players am I likely to *miss* if I wait?
  - what does my roster usually end up looking like?

Opponents draft near ADP with noise and roster-need constraints. We draft
greedily by starting-lineup improvement, which is a deliberately conservative
stand-in for the live VONA engine -- if a strategy looks good even under greedy
play, it's robust.
"""

from __future__ import annotations

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ..config import Config, load_config
from ..models import Player, RosterSettings
from ..valuation import Board
from ..weekly.lineup import lineup_points
from .engine import POSITION_LIMITS, adp_noise
from .keepers import evaluate_keepers, kept_player_ids, pick_number


@dataclass
class MockResult:
    runs: int
    my_slot: int
    rounds: int
    by_round: dict[int, Counter] = field(default_factory=lambda: defaultdict(Counter))
    final_positions: Counter = field(default_factory=Counter)
    roster_points: list[float] = field(default_factory=list)
    availability: dict[str, dict[int, float]] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "runs": self.runs,
            "my_slot": self.my_slot,
            "mean_roster_points": round(
                sum(self.roster_points) / len(self.roster_points), 1
            )
            if self.roster_points
            else 0.0,
            "by_round": {
                r: [{"player": n, "pct": round(c / self.runs, 3)} for n, c in cnt.most_common(6)]
                for r, cnt in sorted(self.by_round.items())
            },
            "typical_shape": dict(self.final_positions),
        }

    def render(self) -> str:
        lines = [
            f"Mock draft -- {self.runs} runs from slot {self.my_slot}",
            "=" * 52,
        ]
        if self.roster_points:
            mean = sum(self.roster_points) / len(self.roster_points)
            lo = min(self.roster_points)
            hi = max(self.roster_points)
            lines.append(
                f"Starting-lineup projection: {mean:.0f} avg  (range {lo:.0f}-{hi:.0f})\n"
            )
        for rnd in sorted(self.by_round):
            picks = self.by_round[rnd].most_common(5)
            total = self.runs
            summary = ", ".join(f"{name} {c / total:.0%}" for name, c in picks)
            lines.append(f"R{rnd:<3} {summary}")
        lines.append("")
        shape = ", ".join(
            f"{pos} {cnt / self.runs:.1f}"
            for pos, cnt in self.final_positions.most_common()
        )
        lines.append(f"Typical roster shape: {shape}")
        return "\n".join(lines)


def _adp_key(p: Player, rank: dict[int, int]) -> float:
    if p.average_draft_position and p.average_draft_position > 0:
        return p.average_draft_position
    return rank.get(p.id, 500) + 12.0


def mock_draft(
    board: Board,
    config: Config | None = None,
    runs: int = 50,
    seed: int | None = None,
    my_slot: int | None = None,
) -> MockResult:
    cfg = config or load_config()
    teams = cfg.num_teams
    rounds = int(cfg.get("draft.rounds", 15))
    snake = str(cfg.get("draft.type", "snake")).lower() == "snake"
    slot = my_slot or int(cfg.get("draft.my_slot") or 1)
    roster: RosterSettings = board.roster or RosterSettings(teams=teams)

    # Keepers never enter the pool.
    pre_taken: set[int] = set()
    if cfg.get("keepers.enabled", True):
        try:
            pre_taken = kept_player_ids(evaluate_keepers(board, cfg))
        except Exception:  # noqa: BLE001 - keepers are optional
            pre_taken = set()

    ranked = board.ranked()
    rank_index = {p.id: i + 1 for i, p in enumerate(ranked)}
    universe = [p for p in ranked if p.id not in pre_taken][: teams * rounds + 80]

    my_picks = {pick_number(r, slot, teams, snake): r for r in range(1, rounds + 1)}
    rng = random.Random(seed)
    result = MockResult(runs=runs, my_slot=slot, rounds=rounds)

    for _ in range(runs):
        available = {p.id: p for p in universe}
        my_roster: list[Player] = []
        pos_counts: dict[str, int] = {}

        for overall in range(1, teams * rounds + 1):
            if not available:
                break
            round_no = (overall - 1) // teams + 1

            if overall in my_picks:
                best, best_gain = None, float("-inf")
                base = lineup_points(my_roster, roster)
                for cand in sorted(
                    available.values(), key=lambda p: p.vorp, reverse=True
                )[:40]:
                    if pos_counts.get(cand.position, 0) >= POSITION_LIMITS.get(
                        cand.position, 5
                    ):
                        continue
                    gain = lineup_points([*my_roster, cand], roster) - base
                    # Late rounds: a bench player's value is their ceiling.
                    if round_no > roster.starters_total:
                        gain += 0.15 * cand.stdev
                    gain += 0.05 * cand.vorp  # tiebreak toward raw value
                    if gain > best_gain:
                        best, best_gain = cand, gain
                if best is None:
                    best = max(available.values(), key=lambda p: p.vorp)
                my_roster.append(best)
                pos_counts[best.position] = pos_counts.get(best.position, 0) + 1
                result.by_round[my_picks[overall]][best.name] += 1
                available.pop(best.id, None)
                continue

            # Opponent: ADP with noise that widens as the draft goes on.
            noise = adp_noise(overall)
            pick = min(
                available.values(),
                key=lambda p: _adp_key(p, rank_index) + rng.gauss(0, noise),
            )
            available.pop(pick.id, None)

        for p in my_roster:
            result.final_positions[p.position] += 1
        result.roster_points.append(lineup_points(my_roster, roster))

    return result
