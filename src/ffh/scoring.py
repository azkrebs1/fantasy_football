"""Custom scoring.

The important idea: we never trust ESPN's *displayed* fantasy points, because
those are computed under ESPN's assumption about your league. Instead we pull
the league's raw ``statId -> points`` table, apply your overrides (e.g. 0.2 PPR)
on top, and re-score ESPN's raw projected stat lines ourselves.

That means flipping `scoring.overrides.receptions` in config/league.yaml
genuinely re-values every player, tier, and keeper -- it isn't cosmetic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .config import Config
from .espn.constants import (
    ID_BY_POSITION,
    OVERRIDE_STAT_IDS,
    STAT_NAMES,
)
from .models import Player, StatLine

# Fallback table used only if ESPN settings are unavailable (offline / no
# league id yet). Standard ESPN defaults, 0 PPR -- overrides still apply.
FALLBACK_POINTS: dict[int, float] = {
    3: 0.04, 4: 4.0, 20: -2.0, 19: 2.0,
    24: 0.1, 25: 6.0, 26: 2.0,
    42: 0.1, 43: 6.0, 44: 2.0, 53: 0.0,
    72: -2.0,
    74: 5.0, 77: 4.0, 80: 3.0, 85: -1.0, 86: 1.0, 88: -1.0,
    89: 5.0, 90: 4.0, 91: 3.0, 92: 1.0,
    95: 2.0, 96: 2.0, 97: 2.0, 98: 2.0, 99: 1.0,
    101: 6.0, 102: 6.0, 103: 6.0, 104: 6.0,
    123: -1.0, 124: -3.0,
}


@dataclass
class ScoringRules:
    """A ``statId -> points`` table, plus per-position overrides."""

    points: dict[int, float] = field(default_factory=dict)
    position_overrides: dict[int, dict[int, float]] = field(default_factory=dict)
    source: str = "fallback"
    applied_overrides: dict[str, float] = field(default_factory=dict)

    def points_for(self, stat_id: int, position: str | None = None) -> float:
        if position:
            pos_id = ID_BY_POSITION.get(position)
            if pos_id is not None:
                override = self.position_overrides.get(stat_id, {}).get(pos_id)
                if override is not None:
                    return override
        return self.points.get(stat_id, 0.0)

    def score_stats(self, stats: dict[str, float], position: str | None = None) -> float:
        total = 0.0
        for stat_id_str, value in stats.items():
            try:
                stat_id = int(stat_id_str)
            except (TypeError, ValueError):
                continue
            total += self.points_for(stat_id, position) * float(value)
        return total

    def score_line(self, line: StatLine, position: str | None = None) -> float:
        return self.score_stats(line.stats, position)

    def describe(self) -> str:
        ppr = self.points.get(53, 0.0)
        return (
            f"scoring[{self.source}] ppr={ppr} "
            f"pass_td={self.points.get(4, 0)} rush_yd={self.points.get(24, 0)} "
            f"overrides={self.applied_overrides or 'none'}"
        )

    def as_table(self) -> list[tuple[str, int, float]]:
        rows = [
            (STAT_NAMES.get(sid, f"stat_{sid}"), sid, pts)
            for sid, pts in sorted(self.points.items())
            if pts
        ]
        return rows


def _from_league_settings(settings_payload: dict[str, Any]) -> ScoringRules:
    items = (
        (settings_payload or {})
        .get("settings", {})
        .get("scoringSettings", {})
        .get("scoringItems", [])
    ) or []

    points: dict[int, float] = {}
    pos_overrides: dict[int, dict[int, float]] = {}
    for item in items:
        try:
            stat_id = int(item["statId"])
        except (KeyError, TypeError, ValueError):
            continue
        pts = float(item.get("points") or 0.0)
        if item.get("isReverseItem"):
            # ESPN encodes "negative" categories this way for some scoring types.
            pts = -abs(pts)
        points[stat_id] = pts
        overrides = item.get("pointsOverrides") or {}
        if overrides:
            pos_overrides[stat_id] = {
                int(k): float(v) for k, v in overrides.items()
            }

    if not points:
        return ScoringRules(points=dict(FALLBACK_POINTS), source="fallback")
    return ScoringRules(points=points, position_overrides=pos_overrides, source="espn")


def build_scoring(config: Config, settings_payload: dict[str, Any] | None = None) -> ScoringRules:
    """Assemble the effective scoring table for this league."""
    mode = str(config.get("scoring.mode", "overrides")).lower()
    overrides: dict[str, Any] = config.get("scoring.overrides", {}) or {}

    if mode == "manual" or settings_payload is None:
        rules = ScoringRules(points=dict(FALLBACK_POINTS), source="fallback")
    else:
        rules = _from_league_settings(settings_payload)

    if mode == "espn":
        return rules

    applied: dict[str, float] = {}
    for key, value in overrides.items():
        if value is None:
            continue
        stat_ids = OVERRIDE_STAT_IDS.get(key)
        if not stat_ids:
            continue
        for sid in stat_ids:
            rules.points[sid] = float(value)
        applied[key] = float(value)

    rules.applied_overrides = applied
    return rules


# --- applying to players ----------------------------------------------------
def score_player_season(
    player: Player, rules: ScoringRules, season: int, projected: bool = True
) -> float:
    line = (
        player.season_projection(season) if projected else player.season_actual(season)
    )
    if line is None:
        return 0.0
    return rules.score_line(line, player.position)


def score_player_week(
    player: Player, rules: ScoringRules, season: int, week: int
) -> float:
    line = player.week_projection(season, week)
    if line is None:
        return 0.0
    return rules.score_line(line, player.position)
