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
from collections.abc import Iterable
from dataclasses import dataclass, field

from ..config import Config, load_config
from ..models import Player, RosterSettings
from ..valuation import Board
from ..weekly.lineup import lineup_points
from .engine import POSITION_LIMITS, adp_noise
from .keepers import evaluate_keepers, kept_player_ids, pick_number


# Kicker and defense are streamed, not drafted for. Left unconstrained, the
# greedy takes them in round 4: once the skill slots are filled, a bench player
# adds exactly zero to the optimal *starting* lineup, so any empty slot -- even
# a kicker's -- looks like the best remaining gain. Real drafters correctly
# value bench depth as insurance and option value, which lineup_points cannot
# see. This league's own history bears that out: K and D/ST go in the final two
# rounds. Constrain the mock to match rather than model option value, which
# would cost far more compute than the question is worth.
STREAM_POSITIONS = ("K", "D/ST")
STREAM_ROUNDS_FROM_END = 2


# Mandatory starting slots that are streamed rather than drafted for.
MANDATORY_STREAM = ("K", "D/ST")


def ceiling_bonus(candidate: Player, pos_counts: dict[str, int],
                  roster: RosterSettings) -> float:
    """Option value of a bench player: the chance he plays his way into the lineup.

    Scaled by spread, but *gated on positional depth*. Ungated, this term
    drafts backup quarterbacks: a QB's raw standard deviation is the largest on
    the board (~100 points against ~50 for a receiver), so an unconditional
    `0.15 * stdev` pays ~15 points for a second QB whose marginal contribution
    to a one-QB starting lineup is exactly zero. That is how the mock ended up
    taking 2.7 quarterbacks a draft. Past starter-plus-one at a position a
    backup cannot reach the lineup, so his ceiling is not worth anything here.
    """
    starts = roster.starting_count(candidate.position)
    if pos_counts.get(candidate.position, 0) >= starts:
        return 0.0
    return 0.15 * candidate.stdev


def eligible_candidates(
    available, pos_counts, roster, round_no, stream_round, picks_left, width=40,
):
    """The players we may take now, filtered first and truncated second.

    Order matters. Late in a draft the top of the board by VORP is entirely
    kickers and defenses; truncating first and filtering second leaves nothing
    eligible and falls through to the raw-VORP fallback.

    When the remaining picks are exactly enough to fill the mandatory streamed
    slots, we take one -- an unfilled K or D/ST slot scores zero in the final
    lineup, which is a far larger loss than any bench player is worth, and
    leaving it to chance was adding ~100 points of pure noise to every run.
    """
    ranked = sorted(available.values(), key=lambda p: p.vorp, reverse=True)
    need = [
        pos for pos in MANDATORY_STREAM
        if pos_counts.get(pos, 0) < roster.slots.get(pos, 0)
    ]
    if need and picks_left <= len(need):
        forced = [p for p in ranked if p.position in need]
        if forced:
            return forced[:10]

    out = []
    for cand in ranked:
        if pos_counts.get(cand.position, 0) >= POSITION_LIMITS.get(cand.position, 5):
            continue
        if cand.position in STREAM_POSITIONS and round_no < stream_round:
            continue
        out.append(cand)
        if len(out) >= width:
            break
    return out


def VORP_SCORER(player: Player) -> float:  # noqa: N802 - reads as a constant
    """Value a player by points *over replacement*, floored at zero.

    The mock must optimize in VORP space, not raw points. Every team starts a
    quarterback, so the QB slot gets filled no matter what -- the question is
    only how much better your QB is than the one you'd otherwise have. Scoring
    on raw totals made the greedy take Josh Allen (368 raw, 67 over
    replacement) ahead of Bijan Robinson (320 raw, 133 over replacement) at
    every single pick 6, which contradicted both the league's own drafting
    history and the flat QB value curve.

    Floored at zero so a below-replacement player never makes a slot look worse
    than leaving it empty.
    """
    return max(player.vorp, 0.0)


@dataclass
class MockResult:
    runs: int
    my_slot: int
    rounds: int
    by_round: dict[int, Counter] = field(default_factory=lambda: defaultdict(Counter))
    by_pick: dict[int, Counter] = field(default_factory=lambda: defaultdict(Counter))
    final_positions: Counter = field(default_factory=Counter)
    roster_points: list[float] = field(default_factory=list)
    # The same lineup scored over replacement. This is the objective the mock
    # actually optimises, so it is the honest metric for comparing two rosters:
    # raw points are dominated by the ~110-point spread between quarterbacks,
    # which every team pays regardless and no decision here controls.
    roster_vorp: list[float] = field(default_factory=list)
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
    own_picks: Iterable[int] | None = None,
) -> MockResult:
    """Simulate `runs` full drafts.

    `own_picks` overrides the pick numbers we own. Without it they are derived
    from `my_slot` by snake math, which is right only for a team that has
    traded nothing. Pass an explicit set to price a pick trade: run the same
    `seed` twice, once with each side's picks, and the two runs draft against
    identical opponent worlds because `random.Random(seed)` is re-seeded per
    call. Any difference in outcome is then the trade, not the noise.
    """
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

    if own_picks is None:
        my_picks = {pick_number(r, slot, teams, snake): r for r in range(1, rounds + 1)}
    else:
        my_picks = {int(o): (int(o) - 1) // teams + 1 for o in own_picks}
    stream_round = max(1, rounds - STREAM_ROUNDS_FROM_END + 1)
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
                base = lineup_points(my_roster, roster, VORP_SCORER)
                picks_left = sum(1 for q in my_picks if q >= overall)
                for cand in eligible_candidates(
                    available, pos_counts, roster, round_no, stream_round, picks_left
                ):
                    gain = lineup_points([*my_roster, cand], roster, VORP_SCORER) - base
                    # Late rounds: a bench player's value is their ceiling.
                    if round_no > roster.starters_total:
                        gain += ceiling_bonus(cand, pos_counts, roster)
                    if gain > best_gain:
                        best, best_gain = cand, gain
                if best is None:
                    best = max(available.values(), key=lambda p: p.vorp)
                my_roster.append(best)
                pos_counts[best.position] = pos_counts.get(best.position, 0) + 1
                result.by_round[my_picks[overall]][best.name] += 1
                result.by_pick[overall][best.name] += 1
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
        result.roster_vorp.append(lineup_points(my_roster, roster, VORP_SCORER))

    return result
