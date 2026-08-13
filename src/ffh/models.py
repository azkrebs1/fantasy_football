"""Core domain objects shared by every module."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .espn.constants import (
    INJURY_AVAILABILITY,
    POSITION_BY_ID,
    PRO_TEAM_BY_ID,
    SLOT_BY_ID,
)


@dataclass
class StatLine:
    """One ESPN stat block: projected or actual, season or single week."""

    source_id: int          # 0 = actual, 1 = projected
    split_id: int           # 0 = season, 1 = week
    season: int
    week: int
    stats: dict[str, float] = field(default_factory=dict)
    espn_applied_total: float = 0.0

    @property
    def is_projection(self) -> bool:
        return self.source_id == 1

    @property
    def is_season(self) -> bool:
        return self.split_id == 0


@dataclass
class Player:
    id: int
    name: str
    position: str
    pro_team: str
    eligible_slots: list[str] = field(default_factory=list)
    injury_status: str = "ACTIVE"
    percent_owned: float = 0.0
    percent_started: float = 0.0
    average_draft_position: float | None = None
    espn_draft_rank: int | None = None
    bye_week: int | None = None
    rostered_by: int | None = None      # fantasy team id, None = free agent
    stat_lines: list[StatLine] = field(default_factory=list)

    # Filled in by the valuation pipeline -------------------------------
    projected_points: float = 0.0       # season total, YOUR scoring
    projected_weekly: dict[int, float] = field(default_factory=dict)
    prior_points: float = 0.0           # last season actual, YOUR scoring
    blended_points: float = 0.0
    stdev: float = 0.0
    vorp: float = 0.0
    tier: int | None = None
    adjustment_note: str | None = None

    @property
    def availability(self) -> float:
        return INJURY_AVAILABILITY.get((self.injury_status or "ACTIVE").upper(), 1.0)

    @property
    def is_flex_eligible(self) -> bool:
        return self.position in ("RB", "WR", "TE")

    def season_projection(self, season: int) -> StatLine | None:
        for s in self.stat_lines:
            if s.is_projection and s.is_season and s.season == season:
                return s
        return None

    def season_actual(self, season: int) -> StatLine | None:
        for s in self.stat_lines:
            if not s.is_projection and s.is_season and s.season == season:
                return s
        return None

    def week_projection(self, season: int, week: int) -> StatLine | None:
        for s in self.stat_lines:
            if s.is_projection and not s.is_season and s.season == season and s.week == week:
                return s
        return None

    def __repr__(self) -> str:  # keeps agent transcripts readable
        return (
            f"<{self.name} {self.position} {self.pro_team} "
            f"proj={self.blended_points:.1f} vorp={self.vorp:.1f}>"
        )


@dataclass
class FantasyTeam:
    id: int
    name: str
    abbrev: str = ""
    owner: str = ""
    roster: list[Player] = field(default_factory=list)
    draft_slot: int | None = None
    keepers: list[str] = field(default_factory=list)

    def by_position(self, pos: str) -> list[Player]:
        return [p for p in self.roster if p.position == pos]

    def position_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for p in self.roster:
            counts[p.position] = counts.get(p.position, 0) + 1
        return counts


@dataclass
class RosterSettings:
    """Starting-lineup shape, normally read straight from the league."""

    slots: dict[str, int] = field(default_factory=dict)   # slot name -> count
    bench: int = 6
    ir: int = 1
    teams: int = 10

    @property
    def starters_total(self) -> int:
        return sum(self.slots.values())

    @property
    def roster_size(self) -> int:
        return self.starters_total + self.bench

    def starting_count(self, pos: str) -> float:
        """How many of `pos` a team starts, counting a share of FLEX."""
        n = float(self.slots.get(pos, 0))
        if pos in ("RB", "WR", "TE"):
            flex = self.slots.get("FLEX", 0) + self.slots.get("OP", 0)
            # FLEX is filled by RB/WR far more often than TE.
            share = {"RB": 0.45, "WR": 0.45, "TE": 0.10}[pos]
            n += flex * share
        return n


# --- parsing ---------------------------------------------------------------
def parse_player(entry: dict[str, Any], season: int) -> Player | None:
    """Turn one raw ESPN player entry into a Player.

    Handles both shapes ESPN returns: the bare ``{"player": {...}}`` wrapper
    from ``kona_player_info`` and the roster-entry shape from ``mRoster``.
    """
    p = entry.get("player") if "player" in entry else entry
    if not isinstance(p, dict) or "id" not in p:
        return None

    pos_id = p.get("defaultPositionId")
    position = POSITION_BY_ID.get(pos_id, "UNKNOWN")

    stat_lines: list[StatLine] = []
    for s in p.get("stats", []) or []:
        stat_lines.append(
            StatLine(
                source_id=s.get("statSourceId", 0),
                split_id=s.get("statSplitTypeId", 0),
                season=s.get("seasonId", season),
                week=s.get("scoringPeriodId", 0),
                stats={str(k): float(v) for k, v in (s.get("stats") or {}).items()},
                espn_applied_total=float(s.get("appliedTotal") or 0.0),
            )
        )

    ownership = p.get("ownership") or {}
    ranks = p.get("draftRanksByRankType") or {}
    rank_entry = ranks.get("PPR") or ranks.get("STANDARD") or {}

    return Player(
        id=int(p["id"]),
        name=p.get("fullName") or p.get("name") or f"player-{p['id']}",
        position=position,
        pro_team=PRO_TEAM_BY_ID.get(p.get("proTeamId", 0), "FA"),
        eligible_slots=[
            SLOT_BY_ID.get(s, str(s)) for s in (p.get("eligibleSlots") or [])
        ],
        injury_status=p.get("injuryStatus") or "ACTIVE",
        percent_owned=float(ownership.get("percentOwned") or 0.0),
        percent_started=float(ownership.get("percentStarted") or 0.0),
        average_draft_position=(
            float(ownership["averageDraftPosition"])
            if ownership.get("averageDraftPosition")
            else None
        ),
        espn_draft_rank=rank_entry.get("rank"),
        rostered_by=entry.get("onTeamId") or None,
        stat_lines=stat_lines,
    )


def parse_roster_settings(settings: dict[str, Any]) -> RosterSettings:
    """Read the starting-lineup shape out of a league's mSettings payload."""
    s = (settings or {}).get("settings", {})
    roster = s.get("rosterSettings", {}) or {}
    counts = roster.get("lineupSlotCounts", {}) or {}

    slots: dict[str, int] = {}
    bench = 0
    ir = 0
    for slot_id, n in counts.items():
        n = int(n)
        if n <= 0:
            continue
        name = SLOT_BY_ID.get(int(slot_id), str(slot_id))
        if name == "BE":
            bench = n
        elif name in ("IR", "ER"):
            ir += n
        else:
            slots[name] = n

    return RosterSettings(
        slots=slots,
        bench=bench or 6,
        ir=ir,
        teams=int(s.get("size") or 10),
    )
