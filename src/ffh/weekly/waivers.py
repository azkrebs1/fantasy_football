"""Waiver-wire targets.

Ranks free agents by how much they'd actually improve *your* team -- the
starting-lineup delta after dropping your worst droppable player -- rather than
by raw projection. A great QB is worthless to you if you're set at QB.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..config import Config, load_config
from ..models import FantasyTeam, Player, RosterSettings
from ..scoring import ScoringRules
from .lineup import lineup_points


@dataclass
class WaiverTarget:
    player: Player
    gain: float
    drop_candidate: Player | None
    reason: str

    def as_dict(self) -> dict:
        return {
            "name": self.player.name,
            "position": self.player.position,
            "team": self.player.pro_team,
            "percent_owned": round(self.player.percent_owned, 1),
            "projected": self.player.blended_points,
            "gain": round(self.gain, 2),
            "drop": self.drop_candidate.name if self.drop_candidate else None,
            "reason": self.reason,
        }


def _droppable(team: FantasyTeam, roster: RosterSettings) -> list[Player]:
    """Players whose removal costs the least, ranked by rest-of-season value.

    Deliberately ignores this week's injury designation. Scoring drop
    candidates with the weekly, injury-discounted projection makes any starter
    carrying a QUESTIONABLE tag look expendable, and the tool ends up
    recommending you drop a genuine contributor over a one-week tag -- which is
    how you lose a season. A player is only droppable if he doesn't help you
    *once healthy*.
    """
    season_scorer = lambda p: p.blended_points  # noqa: E731 - injury-agnostic
    base = lineup_points(team.roster, roster, season_scorer)
    scored = []
    for p in team.roster:
        without = lineup_points(
            [x for x in team.roster if x.id != p.id], roster, season_scorer
        )
        scored.append((base - without, p))
    scored.sort(key=lambda x: x[0])
    return [p for _, p in scored]


def rank_waivers(
    team: FantasyTeam,
    free_agents: list[Player],
    roster: RosterSettings,
    config: Config | None = None,
    top_n: int = 15,
    scorer=None,
) -> list[WaiverTarget]:
    cfg = config or load_config()
    score = scorer or (lambda p: p.blended_points)

    droppable = _droppable(team, roster)
    drop = droppable[0] if droppable else None
    kept = [p for p in team.roster if drop is None or p.id != drop.id]
    base = lineup_points(kept, roster, score)

    targets: list[WaiverTarget] = []
    for fa in free_agents:
        if fa.availability <= 0:
            continue
        gain = lineup_points([*kept, fa], roster, score) - base
        if gain <= 0:
            continue

        bits = [f"+{gain:.1f} to your starting lineup"]
        if fa.percent_owned < 30:
            bits.append(f"only {fa.percent_owned:.0f}% rostered -- likely free")
        if fa.adjustment_note:
            bits.append(f"research: {fa.adjustment_note}")
        targets.append(
            WaiverTarget(
                player=fa,
                gain=gain,
                drop_candidate=drop,
                reason="; ".join(bits),
            )
        )

    targets.sort(key=lambda t: t.gain, reverse=True)
    return targets[:top_n]


def streaming_candidates(
    free_agents: list[Player],
    position: str,
    week: int,
    rules: ScoringRules,
    season: int,
    top_n: int = 5,
) -> list[Player]:
    """Best one-week plays at a streamable position (D/ST, K, QB, TE)."""
    from ..scoring import score_player_week

    pool = [p for p in free_agents if p.position == position and p.availability > 0]
    pool.sort(key=lambda p: score_player_week(p, rules, season, week), reverse=True)
    return pool[:top_n]
