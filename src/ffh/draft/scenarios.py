"""Scenario analysis: what reaches us, marginalised over what we don't know.

A single mock draft answers "what happens if the world looks exactly like my
point estimate". That is the wrong question two weeks out, when ten of twelve
keepers are undeclared and any of them could remove a first-round player from
the pool.

So instead of one world we sample many: draw a keeper set from the forecast
distribution, draft it out with the fitted opponent model, and repeat. The
output is a probability for each player at each of our picks, with the keeper
uncertainty already integrated over rather than assumed away.
"""

from __future__ import annotations

import logging
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ..config import Config
from ..models import Player, RosterSettings
from ..valuation import Board
from ..weekly.lineup import lineup_points
from .keeper_predict import KeeperForecast
from .keepers import pick_number
from .opponents import build_model
from .simulate import VORP_SCORER

log = logging.getLogger(__name__)


@dataclass
class ScenarioResult:
    runs: int
    my_slot: int
    teams: int
    rounds: int
    # our pick number -> player name -> how often available when we picked
    available_at: dict[int, Counter] = field(default_factory=lambda: defaultdict(Counter))
    # our pick number -> player name -> how often we actually took them
    taken_at: dict[int, Counter] = field(default_factory=lambda: defaultdict(Counter))
    kept: Counter = field(default_factory=Counter)
    roster_points: list[float] = field(default_factory=list)
    shape: Counter = field(default_factory=Counter)

    def availability(self, pick: int, top: int = 12) -> list[tuple[str, float]]:
        c = self.available_at.get(pick)
        if not c:
            return []
        return [(name, n / self.runs) for name, n in c.most_common(top)]

    def choices(self, pick: int, top: int = 8) -> list[tuple[str, float]]:
        c = self.taken_at.get(pick)
        if not c:
            return []
        return [(name, n / self.runs) for name, n in c.most_common(top)]

    def as_dict(self) -> dict:
        return {
            "runs": self.runs,
            "my_slot": self.my_slot,
            "mean_lineup_vorp": round(
                sum(self.roster_points) / len(self.roster_points), 1
            )
            if self.roster_points
            else 0.0,
            "picks": {
                str(pick): {
                    "available": [
                        {"player": n, "pct": round(p, 3)}
                        for n, p in self.availability(pick)
                    ],
                    "we_take": [
                        {"player": n, "pct": round(p, 3)} for n, p in self.choices(pick)
                    ],
                }
                for pick in sorted(self.available_at)
            },
            "keeper_rate": {
                name: round(n / self.runs, 3) for name, n in self.kept.most_common(20)
            },
            "typical_shape": {k: round(v / self.runs, 2) for k, v in self.shape.items()},
        }


def sample_keepers(
    forecast: KeeperForecast, board: Board, rng: random.Random
) -> set[int]:
    """Draw one plausible keeper set from the forecast."""
    kept: set[int] = set()

    # Declared keepers are certain.
    for name in forecast.declared.values():
        p = board.by_name(name)
        if p:
            kept.add(p.id)

    for candidates in forecast.by_team.values():
        if not candidates:
            continue
        r = rng.random()
        cumulative = 0.0
        for c in candidates:
            cumulative += c.probability
            if r <= cumulative:
                kept.add(c.player.id)
                break
        else:
            kept.add(candidates[0].player.id)
    return kept


def run_scenarios(
    board: Board,
    config: Config,
    forecast: KeeperForecast,
    runs: int = 300,
    rounds: int | None = None,
    my_slot: int | None = None,
    seed: int = 23,
    consider_rounds: int = 8,
) -> ScenarioResult:
    teams = (board.roster.teams if board.roster else 0) or config.num_teams
    rounds = rounds or int(config.get("draft.rounds", 17))
    slot = my_slot or int(config.get("draft.my_slot") or 1)
    snake = str(config.get("draft.type", "snake")).lower() == "snake"
    roster: RosterSettings = board.roster or RosterSettings(teams=teams)

    model = build_model()
    ranked = board.ranked()
    board_rank = {p.id: i + 1 for i, p in enumerate(ranked)}
    universe = ranked[: teams * rounds + 100]

    my_picks = {
        pick_number(r, slot, teams, snake): r for r in range(1, rounds + 1)
    }
    # Only the early rounds carry decision value; simulating all 17 rounds
    # triples the cost to answer questions nobody asks.
    tracked = {
        pick for pick, rnd in my_picks.items() if rnd <= consider_rounds
    }

    result = ScenarioResult(runs=runs, my_slot=slot, teams=teams, rounds=rounds)

    for run in range(runs):
        rng = random.Random(seed + run)
        kept = sample_keepers(forecast, board, rng)
        for pid in kept:
            p = board.by_id(pid)
            if p:
                result.kept[p.name] += 1

        available = [p for p in universe if p.id not in kept]
        my_roster: list[Player] = []
        counts: dict[int, dict[str, int]] = {}

        for overall in range(1, teams * rounds + 1):
            if not available:
                break
            round_no = (overall - 1) // teams + 1

            if overall in my_picks:
                if overall in tracked:
                    # Skill positions only. Kickers and defenses are available
                    # at every early pick in every scenario, so listing them
                    # crowds out the players the decision actually turns on.
                    skill = [
                        p for p in available if p.position not in ("K", "D/ST")
                    ]
                    for p in skill[:25]:
                        result.available_at[overall][p.name] += 1
                pick = _our_pick(
                    available, my_roster, roster, round_no, rounds, counts.setdefault(-1, {})
                )
                if pick is None:
                    break
                if overall in tracked:
                    result.taken_at[overall][pick.name] += 1
                my_roster.append(pick)
                counts.setdefault(-1, {})[pick.position] = (
                    counts[-1].get(pick.position, 0) + 1
                )
            else:
                team_id = _team_at(overall, teams, snake)
                picker = counts.setdefault(team_id, {})
                pick = model.choose(
                    available, team_id, overall, round_no, rounds, picker,
                    board_rank, rng,
                )
                if pick is None:
                    break
                picker[pick.position] = picker.get(pick.position, 0) + 1

            available = [p for p in available if p.id != pick.id]

        for p in my_roster:
            result.shape[p.position] += 1
        result.roster_points.append(lineup_points(my_roster, roster, VORP_SCORER))

    return result


def _team_at(overall: int, teams: int, snake: bool) -> int:
    """Which draft slot owns this overall pick."""
    rnd = (overall - 1) // teams + 1
    idx = (overall - 1) % teams
    return (teams - idx) if (snake and rnd % 2 == 0) else (idx + 1)


def _our_pick(
    available: list[Player],
    my_roster: list[Player],
    roster: RosterSettings,
    round_no: int,
    rounds_total: int,
    counts: dict[str, int],
) -> Player | None:
    """Our strategy inside the scenario: greedy VORP-space lineup improvement.

    Deliberately the same rule as the mock, so scenario output and mock output
    are comparable and neither flatters the other.
    """
    from .opponents import POSITION_LIMITS, STREAM_POSITIONS, STREAM_ROUNDS_FROM_END
    from .simulate import VORP_SCORER as scorer

    stream_round = max(1, rounds_total - STREAM_ROUNDS_FROM_END + 1)

    # Filter for eligibility BEFORE truncating to a window. By the late rounds
    # every skill player worth having is gone, so the top 40 by VORP is
    # entirely kickers and defenses -- truncate first and the whole window gets
    # filtered out, the fallback grabs available[0], and we "draft" four
    # defenses despite the rule forbidding it.
    eligible = [
        c
        for c in available
        if counts.get(c.position, 0) < POSITION_LIMITS.get(c.position, 5)
        and not (c.position in STREAM_POSITIONS and round_no < stream_round)
    ]
    if not eligible:
        eligible = available
    if not eligible:
        return None

    base = lineup_points(my_roster, roster, scorer)
    best, best_gain = None, float("-inf")
    for cand in eligible[:40]:
        gain = lineup_points([*my_roster, cand], roster, scorer) - base
        if round_no > roster.starters_total:
            # Once the starting slots are full, every pick is bench depth and
            # scores a flat zero gain. Break that tie by upside -- but weight it
            # by how many of the position you actually start. A backup QB in a
            # one-QB league almost never reaches the lineup, so his volatility
            # is worth far less than a fourth running back's. Without this the
            # engine rosters three quarterbacks.
            gain += 0.15 * cand.stdev * roster.starting_count(cand.position)
        if gain > best_gain:
            best, best_gain = cand, gain
    return best or eligible[0]


def render(result: ScenarioResult, picks: int = 4) -> str:
    lines = [
        f"Scenario analysis -- {result.runs} drafts from slot {result.my_slot}, "
        f"keeper uncertainty sampled",
        "=" * 74,
    ]
    if result.roster_points:
        mean = sum(result.roster_points) / len(result.roster_points)
        lines.append(f"Mean starting-lineup VORP: {mean:.0f}\n")

    lines.append("Most likely keepers (P kept across scenarios):")
    for name, n in result.kept.most_common(12):
        lines.append(f"   {n / result.runs:>5.0%}  {name}")
    lines.append("")

    for pick in sorted(result.available_at)[:picks]:
        lines.append(f"--- our pick {pick} ---")
        avail = result.availability(pick, top=8)
        lines.append("  available:")
        for name, p in avail:
            lines.append(f"     {p:>5.0%}  {name}")
        lines.append("  we take:")
        for name, p in result.choices(pick, top=5):
            lines.append(f"     {p:>5.0%}  {name}")
        lines.append("")

    shape = ", ".join(
        f"{pos} {n / result.runs:.1f}" for pos, n in result.shape.most_common()
    )
    lines.append(f"Typical roster shape: {shape}")
    return "\n".join(lines)
