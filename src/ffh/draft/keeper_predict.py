"""Predict the keepers nobody has declared yet.

Ten of twelve keepers are unknown with the draft two weeks away, and they
matter more than anything else on the board: a kept player is simply gone, and
which players vanish decides what reaches our pick.

They are, however, largely predictable. A team keeps whoever gives them the most
surplus -- player value minus what the forfeited pick would normally buy -- and
we can compute that for every roster, because ESPN tells us who is rostered and
the league's own draft history tells us what round each of them went in last
year (which sets the keeper cost under this league's "two rounds earlier" rule).

Nothing here is certain. The output is a probability distribution over each
team's keeper, which the scenario analysis samples from rather than treating as
fact.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import pandas as pd

from ..config import Config
from ..models import FantasyTeam, Player
from ..valuation import Board
from .keepers import expected_value_at_pick, pick_number

log = logging.getLogger(__name__)


@dataclass
class KeeperCandidate:
    player: Player
    team_id: int
    team_name: str
    drafted_round: int | None
    cost_round: int
    cost_pick: int
    player_value: float
    pick_value: float
    surplus: float
    probability: float = 0.0

    def as_dict(self) -> dict:
        return {
            "team_id": self.team_id,
            "team": self.team_name,
            "player": self.player.name,
            "position": self.player.position,
            "drafted_round": self.drafted_round,
            "cost_round": self.cost_round,
            "surplus": round(self.surplus, 1),
            "probability": round(self.probability, 3),
        }


@dataclass
class KeeperForecast:
    by_team: dict[int, list[KeeperCandidate]] = field(default_factory=dict)
    declared: dict[int, str] = field(default_factory=dict)

    def most_likely(self) -> list[KeeperCandidate]:
        out = []
        for cands in self.by_team.values():
            if cands:
                out.append(cands[0])
        return sorted(out, key=lambda c: c.surplus, reverse=True)

    def probability_kept(self) -> dict[int, float]:
        """player id -> P(kept by someone)."""
        out: dict[int, float] = {}
        for cands in self.by_team.values():
            for c in cands:
                out[c.player.id] = max(out.get(c.player.id, 0.0), c.probability)
        return out


def draft_rounds_last_season(config: Config, season: int | None = None) -> dict[int, int]:
    """espn player id -> the round they were drafted in, last season.

    This is what sets keeper cost. Players not in the map went undrafted (picked
    up on waivers), which the league charges at `undrafted_keeper_round`.
    """
    from ..history import HistoryStore

    season = season or (config.season - 1)
    store = HistoryStore(config)
    picks = store.draft_picks(season)
    if picks.empty:
        return {}
    return {
        int(r["espn_id"]): int(r["round"])
        for _, r in picks.iterrows()
        if pd.notna(r["espn_id"])
    }


def forecast_keepers(
    board: Board,
    teams: list[FantasyTeam],
    config: Config,
    declared: dict[int, str] | None = None,
    top_n: int = 4,
    temperature: float = 12.0,
) -> KeeperForecast:
    """Probability distribution over each team's keeper.

    `temperature` controls how sharply surplus translates into probability, in
    points of surplus. Low values assume managers optimise perfectly; high
    values assume they're noisy. 12 points is deliberately forgiving -- real
    managers keep favourites and misjudge cost.
    """
    rounds = draft_rounds_last_season(config)
    penalty = int(config.get("keepers.round_penalty", 2))
    undrafted = int(config.get("keepers.undrafted_keeper_round", 10))
    total_rounds = int(config.get("draft.rounds", 17))
    n_teams = (board.roster.teams if board.roster else 0) or config.num_teams
    snake = str(config.get("draft.type", "snake")).lower() == "snake"
    declared = declared or {}

    forecast = KeeperForecast(declared=declared)

    for team in teams:
        if team.id in declared:
            continue

        candidates: list[KeeperCandidate] = []
        for p in team.roster:
            if p.position in ("K", "D/ST"):
                continue
            drafted = rounds.get(p.id)
            base = drafted if drafted is not None else undrafted
            cost_round = max(1, min(total_rounds, base - penalty))
            # Team's own slot is unknown for the cost pick; the middle of the
            # round is the right expectation and the error is small.
            cost_pick = pick_number(cost_round, n_teams // 2, n_teams, snake)
            pick_value = expected_value_at_pick(board, cost_pick)
            surplus = p.vorp - pick_value
            candidates.append(
                KeeperCandidate(
                    player=p,
                    team_id=team.id,
                    team_name=team.name,
                    drafted_round=drafted,
                    cost_round=cost_round,
                    cost_pick=cost_pick,
                    player_value=round(p.vorp, 1),
                    pick_value=round(pick_value, 1),
                    surplus=surplus,
                )
            )

        candidates.sort(key=lambda c: c.surplus, reverse=True)
        candidates = candidates[:top_n]
        if not candidates:
            continue

        # Softmax over surplus. A team with one obvious keeper gets a near-1
        # probability; a team with three similar options spreads out.
        best = candidates[0].surplus
        weights = [math.exp((c.surplus - best) / max(temperature, 1e-6)) for c in candidates]
        total = sum(weights) or 1.0
        for c, w in zip(candidates, weights):
            c.probability = w / total

        forecast.by_team[team.id] = candidates

    return forecast


def render_forecast(forecast: KeeperForecast, limit: int = 14) -> str:
    rows = forecast.most_likely()[:limit]
    if not rows:
        return "No keeper forecast available."
    lines = [
        f"{'TEAM':<26}{'LIKELY KEEPER':<24}{'POS':<5}{'COST':<7}{'SURPLUS':>8}{'P':>7}",
        "-" * 78,
    ]
    for c in rows:
        lines.append(
            f"{c.team_name[:25]:<26}{c.player.name[:23]:<24}{c.player.position:<5}"
            f"{'R' + str(c.cost_round):<7}{c.surplus:>8.1f}{c.probability:>7.0%}"
        )
    return "\n".join(lines)
