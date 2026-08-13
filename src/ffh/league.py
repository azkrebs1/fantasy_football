"""League-level reads: teams, rosters, matchups.

Rosters come back from ESPN with only sparse stat lines attached, so we splice
in the fully-valued players from the Board wherever ids match. That way a
rostered player carries the same projection, VORP and tier as the draft board.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .config import Config, load_config
from .espn.client import ESPNClient, ESPNError
from .espn.constants import SLOT_BY_ID
from .models import FantasyTeam, Player, parse_player
from .valuation import Board

log = logging.getLogger(__name__)


def _team_name(raw: dict) -> str:
    name = raw.get("name")
    if name:
        return str(name)
    parts = [raw.get("location") or "", raw.get("nickname") or ""]
    joined = " ".join(p for p in parts if p).strip()
    return joined or f"Team {raw.get('id')}"


def _owner(raw: dict) -> str:
    owners = raw.get("owners") or []
    if owners and isinstance(owners[0], dict):
        first = owners[0].get("firstName", "")
        last = owners[0].get("lastName", "")
        return f"{first} {last}".strip()
    return ""


def load_teams(
    client: ESPNClient, board: Board | None = None, config: Config | None = None
) -> list[FantasyTeam]:
    cfg = config or load_config()
    data = client.teams()

    teams: list[FantasyTeam] = []
    for raw in data.get("teams", []) or []:
        roster_entries = (raw.get("roster") or {}).get("entries") or []
        roster: list[Player] = []
        for entry in roster_entries:
            pid = entry.get("playerId")
            player = board.by_id(int(pid)) if (board and pid) else None
            if player is None:
                pool_entry = entry.get("playerPoolEntry") or {}
                player = parse_player(pool_entry, cfg.season)
            if player is None:
                continue
            player.rostered_by = raw.get("id")
            roster.append(player)

        teams.append(
            FantasyTeam(
                id=int(raw.get("id")),
                name=_team_name(raw),
                abbrev=raw.get("abbrev") or "",
                owner=_owner(raw),
                roster=roster,
            )
        )
    return teams


def my_team(teams: list[FantasyTeam], config: Config | None = None) -> FantasyTeam | None:
    cfg = config or load_config()
    if cfg.my_team_id is None:
        return None
    return next((t for t in teams if t.id == cfg.my_team_id), None)


@dataclass
class Matchup:
    week: int
    home_id: int
    away_id: int
    home_name: str = ""
    away_name: str = ""
    home_score: float = 0.0
    away_score: float = 0.0
    home_projected: float = 0.0
    away_projected: float = 0.0


def load_matchups(
    client: ESPNClient, week: int, teams: list[FantasyTeam] | None = None
) -> list[Matchup]:
    data = client.matchups(week)
    names = {t.id: t.name for t in (teams or [])}

    out: list[Matchup] = []
    for m in data.get("schedule", []) or []:
        if m.get("matchupPeriodId") != week:
            continue
        home = m.get("home") or {}
        away = m.get("away") or {}
        if not home or not away:
            continue
        hid, aid = home.get("teamId"), away.get("teamId")
        out.append(
            Matchup(
                week=week,
                home_id=hid,
                away_id=aid,
                home_name=names.get(hid, f"Team {hid}"),
                away_name=names.get(aid, f"Team {aid}"),
                home_score=float(home.get("totalPoints") or 0.0),
                away_score=float(away.get("totalPoints") or 0.0),
            )
        )
    return out


def my_matchup(matchups: list[Matchup], team_id: int) -> Matchup | None:
    return next(
        (m for m in matchups if team_id in (m.home_id, m.away_id)), None
    )


def current_week(client: ESPNClient, config: Config | None = None) -> int:
    """ESPN's current scoring period, with a safe fallback."""
    try:
        data = client.league(["mSettings"])
        week = data.get("scoringPeriodId")
        if week:
            return int(week)
    except ESPNError as exc:
        log.info("could not read current week from ESPN (%s)", exc)
    return 1


def roster_slot_map(client: ESPNClient, team_id: int) -> dict[int, str]:
    """playerId -> the lineup slot ESPN currently has them in."""
    data = client.teams()
    for raw in data.get("teams", []) or []:
        if int(raw.get("id")) != team_id:
            continue
        entries = (raw.get("roster") or {}).get("entries") or []
        return {
            int(e["playerId"]): SLOT_BY_ID.get(int(e.get("lineupSlotId", 20)), "BE")
            for e in entries
            if e.get("playerId") is not None
        }
    return {}
