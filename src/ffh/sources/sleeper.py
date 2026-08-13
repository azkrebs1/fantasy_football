"""Sleeper as a free, unauthenticated news/injury/market feed.

Why Sleeper when the league is on ESPN: Sleeper publishes a complete NFL player
database with injury designations, injury body part, practice participation and
depth-chart order, plus "trending adds/drops" across their entire user base --
which is the fastest public signal that something has changed (a starter named,
a handcuff promoted, a beat-writer report landing).

There are several fantasy-football MCP servers that wrap exactly this API. We
call it directly instead: no extra process to install or keep running, the
responses get folded straight into the same Player objects the valuation engine
already uses, and the agents reach it through `ffh` like everything else.

Endpoints used (all public, no key):
    GET /v1/state/nfl                       current season + week
    GET /v1/players/nfl                     full player DB (~10MB, cached daily)
    GET /v1/players/nfl/trending/add|drop   market movement
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from ..config import Config, load_config
from ..models import Player

log = logging.getLogger(__name__)

BASE = "https://api.sleeper.app/v1"
PLAYER_DB_TTL = 86_400  # the full DB is big and changes slowly
TRENDING_TTL = 1_800

HEADERS = {"Accept": "application/json", "User-Agent": "ffh/0.1"}

# Sleeper's designations -> the availability haircut used by the model.
INJURY_WEIGHT = {
    "IR": 0.0,
    "PUP": 0.0,
    "Sus": 0.0,
    "NA": 0.0,
    "Out": 0.0,
    "Doubtful": 0.25,
    "Questionable": 0.75,
    "Probable": 0.95,
}


def _norm(name: str) -> str:
    return "".join(c for c in (name or "").lower() if c.isalnum())


@dataclass
class SleeperPlayer:
    player_id: str
    name: str
    position: str
    team: str | None
    injury_status: str | None = None
    injury_body_part: str | None = None
    injury_notes: str | None = None
    practice_participation: str | None = None
    depth_chart_order: int | None = None
    age: int | None = None
    years_exp: int | None = None
    number: int | None = None
    active: bool = True

    @property
    def availability(self) -> float | None:
        if not self.injury_status:
            return None
        return INJURY_WEIGHT.get(self.injury_status)

    def headline(self) -> str:
        bits = []
        if self.injury_status:
            part = f" ({self.injury_body_part})" if self.injury_body_part else ""
            bits.append(f"{self.injury_status}{part}")
        if self.practice_participation:
            bits.append(f"practice: {self.practice_participation}")
        if self.depth_chart_order and self.depth_chart_order > 1:
            bits.append(f"depth chart #{self.depth_chart_order}")
        if self.injury_notes:
            bits.append(self.injury_notes)
        return "; ".join(bits)


@dataclass
class TrendingPlayer:
    name: str
    position: str
    team: str | None
    count: int
    direction: str
    injury_status: str | None = None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "position": self.position,
            "team": self.team,
            "count": self.count,
            "direction": self.direction,
            "injury_status": self.injury_status,
        }


@dataclass
class SleeperSource:
    config: Config = field(default_factory=load_config)
    _players: dict[str, SleeperPlayer] | None = None
    _by_name: dict[str, SleeperPlayer] | None = None

    # -- plumbing ---------------------------------------------------------
    @property
    def cache_dir(self) -> Path:
        d = self.config.cache_dir / "sleeper"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _cached_get(self, path: str, filename: str, ttl: int) -> Any:
        cache_file = self.cache_dir / filename
        if cache_file.exists() and (time.time() - cache_file.stat().st_mtime) < ttl:
            try:
                return json.loads(cache_file.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                pass
        try:
            resp = httpx.get(f"{BASE}{path}", headers=HEADERS, timeout=60.0)
            resp.raise_for_status()
            data = resp.json()
        except (httpx.HTTPError, json.JSONDecodeError) as exc:
            log.warning("Sleeper request %s failed: %s", path, exc)
            if cache_file.exists():  # stale beats nothing
                try:
                    return json.loads(cache_file.read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    return None
            return None
        try:
            cache_file.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass
        return data

    # -- state ------------------------------------------------------------
    def state(self) -> dict:
        return self._cached_get("/state/nfl", "state.json", 3600) or {}

    def current_week(self) -> int:
        return int(self.state().get("week") or 1)

    def is_preseason(self) -> bool:
        return str(self.state().get("season_type", "")).lower() in ("pre", "off")

    # -- player database --------------------------------------------------
    def players(self) -> dict[str, SleeperPlayer]:
        if self._players is not None:
            return self._players

        raw = self._cached_get("/players/nfl", "players.json", PLAYER_DB_TTL) or {}
        out: dict[str, SleeperPlayer] = {}
        for pid, p in raw.items():
            if not isinstance(p, dict):
                continue
            pos = p.get("position") or ""
            if pos not in ("QB", "RB", "WR", "TE", "K", "DEF"):
                continue
            name = p.get("full_name") or (
                f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
            )
            if not name:
                continue
            out[pid] = SleeperPlayer(
                player_id=pid,
                name=name,
                position="D/ST" if pos == "DEF" else pos,
                team=p.get("team"),
                injury_status=p.get("injury_status"),
                injury_body_part=p.get("injury_body_part"),
                injury_notes=p.get("injury_notes"),
                practice_participation=p.get("practice_participation"),
                depth_chart_order=p.get("depth_chart_order"),
                age=p.get("age"),
                years_exp=p.get("years_exp"),
                number=p.get("number"),
                active=bool(p.get("active", True)),
            )
        self._players = out
        self._by_name = {_norm(v.name): v for v in out.values()}
        return out

    def by_name(self, name: str) -> SleeperPlayer | None:
        self.players()
        return (self._by_name or {}).get(_norm(name))

    # -- market -----------------------------------------------------------
    def trending(
        self, direction: str = "add", hours: int = 24, limit: int = 25
    ) -> list[TrendingPlayer]:
        data = self._cached_get(
            f"/players/nfl/trending/{direction}?lookback_hours={hours}&limit={limit}",
            f"trending_{direction}_{hours}_{limit}.json",
            TRENDING_TTL,
        )
        if not data:
            return []
        db = self.players()
        out: list[TrendingPlayer] = []
        for entry in data:
            sp = db.get(str(entry.get("player_id")))
            if sp is None:
                continue
            out.append(
                TrendingPlayer(
                    name=sp.name,
                    position=sp.position,
                    team=sp.team,
                    count=int(entry.get("count") or 0),
                    direction=direction,
                    injury_status=sp.injury_status,
                )
            )
        return out

    # -- enrichment -------------------------------------------------------
    def enrich(self, players: list[Player]) -> int:
        """Fold Sleeper's injury detail into ESPN-sourced Player objects.

        ESPN's injuryStatus is often stale or coarse (ACTIVE right up until
        kickoff). Sleeper carries the designation, the body part and practice
        participation, so it wins when the two disagree.
        """
        db = self.players()
        if not db:
            return 0

        matched = 0
        for p in players:
            sp = self.by_name(p.name)
            if sp is None:
                continue
            matched += 1

            if sp.injury_status:
                p.injury_status = _to_espn_status(sp.injury_status)
            headline = sp.headline()
            if headline:
                p.adjustment_note = (
                    f"{p.adjustment_note} | {headline}"
                    if p.adjustment_note
                    else headline
                )
        return matched

    def injury_report(self, players: list[Player]) -> list[dict]:
        """Everyone on a given list of players who is carrying a designation."""
        out: list[dict] = []
        for p in players:
            sp = self.by_name(p.name)
            if sp is None or not sp.injury_status:
                continue
            out.append(
                {
                    "name": p.name,
                    "position": p.position,
                    "team": p.pro_team,
                    "status": sp.injury_status,
                    "body_part": sp.injury_body_part,
                    "practice": sp.practice_participation,
                    "notes": sp.injury_notes,
                    "availability": sp.availability,
                }
            )
        return out


def _to_espn_status(sleeper_status: str) -> str:
    return {
        "IR": "INJURY_RESERVE",
        "PUP": "INJURY_RESERVE",
        "Sus": "SUSPENSION",
        "NA": "OUT",
        "Out": "OUT",
        "Doubtful": "DOUBTFUL",
        "Questionable": "QUESTIONABLE",
        "Probable": "PROBABLE",
    }.get(sleeper_status, "ACTIVE")
