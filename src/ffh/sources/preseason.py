"""Preseason usage: who actually got the ball, and where they sit on the chart.

Preseason *production* is close to worthless as a projection input -- starters
take ten snaps against second-string defenses, and the box score is dominated by
players who will not dress in week 1. Nothing in this module feeds
`blended_points`, and it should stay that way.

Preseason *usage* is a different question, and it is the only public place to
answer it. For a starter you already know the role; for the RB2 taking every
goal-line carry, the rookie who played 40 snaps with the ones, or the receiver
who quietly led the team in targets across three games, there is no other
evidence until week 1. That is exactly the population a draft board is worst at
-- our projections for them come from ESPN's own thin priors -- and exactly the
population that matters when a starter goes down in October.

So this module answers two narrow questions and stops:

* **Who got carries and targets in the preseason?** ESPN's public summary
  endpoint, which returns athlete ids that join directly to our board (they are
  the same ESPN ids `Player.id` uses) and, usefully, includes targets.
* **Where does each player sit on the depth chart, and has that moved?**
  nflverse republishes ESPN's depth charts several times a week; the 2026 file
  carries 159 snapshots back to March, so a player's rank *trend* is
  recoverable, not just today's value.

Both are supplemental and must never be fatal: every entry point returns an
empty result rather than raising, per the convention in `sleeper.py`.
"""

from __future__ import annotations

import io
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from ..config import Config, load_config

log = logging.getLogger(__name__)

ESPN_SITE = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
NFLVERSE_DEPTH = (
    "https://github.com/nflverse/nflverse-data/releases/download/depth_charts"
)
# Deliberately no User-Agent. ESPN's public site API 403s any custom one --
# both a bare tool string ("ffh/0.1") and the browser string the fantasy
# client uses -- while allowing httpx's own default. It is bot detection keying
# on a browser UA arriving without the rest of a browser's fingerprint, so the
# honest client default is both the working option and the truthful one. If
# this starts failing, check the status line before assuming there is no
# preseason: every caller degrades to an empty result either way.
HEADERS = {"Accept": "application/json"}

#: ESPN's `seasontype` for the preseason. 2 is the regular season, 3 the playoffs.
PRESEASON = 1
TTL = 21_600  # six hours; preseason box scores are final once played


@dataclass
class PreseasonLine:
    """One player's totals across every preseason game he appeared in."""

    player_id: int
    name: str
    team: str = ""
    games: int = 0
    carries: int = 0
    rush_yards: int = 0
    targets: int = 0
    receptions: int = 0
    rec_yards: int = 0
    tds: int = 0
    pass_attempts: int = 0
    pass_yards: int = 0

    @property
    def touches(self) -> int:
        return self.carries + self.receptions

    @property
    def opportunities(self) -> int:
        """Carries plus targets -- the volume the coaching staff *chose* to give.

        Preferred over touches because a target is a decision by the offense
        whether or not the pass is caught, which is what we are trying to read.
        """
        return self.carries + self.targets

    def as_dict(self) -> dict:
        return {
            "player_id": self.player_id,
            "name": self.name,
            "team": self.team,
            "games": self.games,
            "carries": self.carries,
            "rush_yards": self.rush_yards,
            "targets": self.targets,
            "receptions": self.receptions,
            "rec_yards": self.rec_yards,
            "tds": self.tds,
            "opportunities": self.opportunities,
        }


@dataclass
class DepthSlot:
    """Where a player sits on his team's chart, and how that has moved."""

    player_id: int
    name: str
    team: str
    position: str
    rank: int
    rank_prior: int | None = None
    snapshots: int = 0

    @property
    def climb(self) -> int:
        """Positions gained since the earlier snapshot. Positive is good."""
        if self.rank_prior is None:
            return 0
        return self.rank_prior - self.rank

    def as_dict(self) -> dict:
        return {
            "player_id": self.player_id,
            "name": self.name,
            "team": self.team,
            "position": self.position,
            "rank": self.rank,
            "rank_prior": self.rank_prior,
            "climb": self.climb,
        }


def _cache_path(cfg: Config, name: str) -> Path:
    path = cfg.cache_dir / "preseason"
    path.mkdir(parents=True, exist_ok=True)
    return path / name


def _get(url: str, params: dict | None = None) -> bytes | None:
    """Fetch, returning None for anything that is not a 200.

    The status check is the point: an error body is still bytes, and letting one
    reach the cache poisons it for the whole TTL while looking like a
    successful fetch -- which is exactly how this module first reported "no
    preseason data" instead of "ESPN said 403".
    """
    r = httpx.get(url, params=params, headers=HEADERS, timeout=30.0,
                  follow_redirects=True)
    if r.status_code != 200:
        log.info("%s -> HTTP %s", url, r.status_code)
        return None
    return r.content


def _cached_bytes(cfg: Config, name: str, fetch, ttl: int = TTL) -> bytes | None:
    dest = _cache_path(cfg, name)
    if dest.exists() and (time.time() - dest.stat().st_mtime) < ttl:
        return dest.read_bytes()
    try:
        data = fetch()
    except Exception as exc:  # noqa: BLE001 - supplemental, never fatal
        log.info("preseason fetch failed for %s (%s)", name, exc)
        return dest.read_bytes() if dest.exists() else None
    if data:
        dest.write_bytes(data)
        return data
    return dest.read_bytes() if dest.exists() else None


def _int(value: str | None) -> int:
    try:
        return int(str(value).split("/")[0])
    except (TypeError, ValueError):
        return 0


def _accumulate(line: PreseasonLine, category: str, labels: list, stats: list) -> None:
    """Fold one box-score category into a player's running totals."""
    row = dict(zip([str(x).upper() for x in labels], stats))
    if category == "rushing":
        line.carries += _int(row.get("CAR"))
        line.rush_yards += _int(row.get("YDS"))
        line.tds += _int(row.get("TD"))
    elif category == "receiving":
        line.receptions += _int(row.get("REC"))
        line.rec_yards += _int(row.get("YDS"))
        line.targets += _int(row.get("TGTS"))
        line.tds += _int(row.get("TD"))
    elif category == "passing":
        line.pass_attempts += _int(str(row.get("C/ATT", "0/0")).split("/")[-1])
        line.pass_yards += _int(row.get("YDS"))


def preseason_lines(
    season: int | None = None,
    weeks: tuple[int, ...] = (1, 2, 3),
    config: Config | None = None,
) -> dict[int, PreseasonLine]:
    """Every player's preseason totals, keyed by ESPN athlete id.

    Returns `{}` on any failure -- a missing preseason must not stop a draft.
    """
    cfg = config or load_config()
    year = season or cfg.season
    lines: dict[int, PreseasonLine] = {}

    for week in weeks:
        board = _cached_bytes(
            cfg,
            f"scoreboard_{year}_wk{week}.json",
            lambda w=week: _get(
                f"{ESPN_SITE}/scoreboard",
                {"seasontype": PRESEASON, "week": w, "dates": year},
            ),
        )
        if not board:
            continue
        try:
            events = json.loads(board).get("events") or []
        except (ValueError, TypeError):
            continue

        for event in events:
            if (event.get("status") or {}).get("type", {}).get("name") != "STATUS_FINAL":
                continue
            event_id = event.get("id")
            if not event_id:
                continue
            raw = _cached_bytes(
                cfg,
                f"summary_{event_id}.json",
                lambda e=event_id: _get(f"{ESPN_SITE}/summary", {"event": e}),
            )
            if not raw:
                continue
            try:
                summary = json.loads(raw)
            except (ValueError, TypeError):
                continue

            seen_this_game: set[int] = set()
            for team_block in (summary.get("boxscore") or {}).get("players") or []:
                abbr = (team_block.get("team") or {}).get("abbreviation", "")
                for category in team_block.get("statistics") or []:
                    name = str(category.get("name", "")).lower()
                    labels = category.get("labels") or []
                    for athlete in category.get("athletes") or []:
                        info = athlete.get("athlete") or {}
                        try:
                            pid = int(info.get("id"))
                        except (TypeError, ValueError):
                            continue
                        line = lines.get(pid)
                        if line is None:
                            line = PreseasonLine(
                                player_id=pid,
                                name=info.get("displayName", ""),
                                team=abbr,
                            )
                            lines[pid] = line
                        if pid not in seen_this_game:
                            line.games += 1
                            seen_this_game.add(pid)
                        _accumulate(line, name, labels, athlete.get("stats") or [])

    log.info("preseason box scores: %d players across weeks %s", len(lines), weeks)
    return lines


def depth_chart(
    season: int | None = None,
    config: Config | None = None,
    lookback_days: int = 30,
) -> dict[int, DepthSlot]:
    """Latest depth-chart position per player, with movement over `lookback_days`.

    nflverse republishes ESPN's charts several times a week, so this is the
    league's own ordering rather than a beat writer's reading of it. Keyed by
    ESPN athlete id to join the board directly.
    """
    cfg = config or load_config()
    year = season or cfg.season
    raw = _cached_bytes(
        cfg,
        f"depth_charts_{year}.csv",
        lambda: _get(f"{NFLVERSE_DEPTH}/depth_charts_{year}.csv"),
        ttl=43_200,
    )
    if not raw:
        return {}

    try:
        import pandas as pd

        df = pd.read_csv(io.BytesIO(raw), low_memory=False)
        df = df.dropna(subset=["espn_id", "dt", "pos_rank"])
        df["dt"] = pd.to_datetime(df["dt"], errors="coerce", utc=True)
        df = df.dropna(subset=["dt"])
        if df.empty:
            return {}

        newest = df["dt"].max()
        latest = df[df["dt"] == newest]
        cutoff = newest - pd.Timedelta(days=lookback_days)
        earlier = df[df["dt"] <= cutoff]
        prior_rank = {}
        if not earlier.empty:
            snap = earlier[earlier["dt"] == earlier["dt"].max()]
            prior_rank = {
                int(r.espn_id): int(r.pos_rank) for r in snap.itertuples()
            }

        out: dict[int, DepthSlot] = {}
        for row in latest.itertuples():
            pid = int(row.espn_id)
            out[pid] = DepthSlot(
                player_id=pid,
                name=str(row.player_name),
                team=str(row.team),
                position=str(row.pos_abb),
                rank=int(row.pos_rank),
                rank_prior=prior_rank.get(pid),
                snapshots=int(df["dt"].nunique()),
            )
        log.info("depth chart: %d players as of %s", len(out), newest.date())
        return out
    except Exception as exc:  # noqa: BLE001 - supplemental, never fatal
        log.info("depth chart parse failed (%s)", exc)
        return {}
