"""Read-only client for ESPN's v3 fantasy API.

ESPN has no official public docs for this; the endpoints below are the ones the
web app itself calls. Everything here is a GET -- ffh never writes to your
league.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx

from ..config import Config, load_config
from .constants import STAT_SOURCE_ACTUAL, STAT_SOURCE_PROJECTED

log = logging.getLogger(__name__)

BASE = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl"
# Seasons before 2018 live behind a different host/shape; we don't need them.

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json",
    "X-Fantasy-Source": "kona",
    "X-Fantasy-Platform": "kona-PROD",
}

# All offensive + K + D/ST lineup slots. Used to scope the player universe.
ALL_OFFENSE_SLOTS = [0, 2, 4, 6, 16, 17, 23]


class ESPNError(RuntimeError):
    pass


class ESPNAuthError(ESPNError):
    """401/403 -- private league without (valid) cookies."""


class DiskCache:
    """Dumb TTL cache so repeated agent runs don't hammer ESPN."""

    def __init__(self, root: Path, ttl: int):
        self.root = root
        self.ttl = ttl
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        return self.root / f"{hashlib.sha256(key.encode()).hexdigest()[:24]}.json"

    def get(self, key: str) -> Any | None:
        p = self._path(key)
        if not p.exists():
            return None
        if self.ttl >= 0 and (time.time() - p.stat().st_mtime) > self.ttl:
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    def get_stale(self, key: str) -> tuple[Any, float] | None:
        """The cached copy regardless of age, with its age in seconds.

        Only for the network-failure path. `cache_ttl_seconds` is 0 in this
        league -- every run pulls live -- which means there is no longer a
        15-minute window where a dropped connection is invisible. Falling back
        to a stale copy keeps a transient blip from taking the whole draft
        down; the caller says out loud how old the data is, because silently
        serving a stale board during a live draft would be far worse than
        failing.
        """
        p = self._path(key)
        if not p.exists():
            return None
        try:
            return json.loads(p.read_text(encoding="utf-8")), time.time() - p.stat().st_mtime
        except (json.JSONDecodeError, OSError):
            return None

    def set(self, key: str, value: Any) -> None:
        try:
            self._path(key).write_text(json.dumps(value), encoding="utf-8")
        except OSError as exc:  # cache failures must never break a run
            log.warning("cache write failed: %s", exc)

    def clear(self) -> int:
        n = 0
        for p in self.root.glob("*.json"):
            p.unlink(missing_ok=True)
            n += 1
        return n


class ESPNClient:
    def __init__(self, config: Config | None = None, ttl: int | None = None):
        self.cfg = config or load_config()
        self.season = self.cfg.season
        self.league_id = self.cfg.league_id
        self.cache = DiskCache(
            self.cfg.cache_dir, self.cfg.cache_ttl if ttl is None else ttl
        )
        self._client = httpx.Client(
            headers=DEFAULT_HEADERS,
            cookies=self.cfg.credentials.as_cookies(),
            timeout=30.0,
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> ESPNClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- plumbing ---------------------------------------------------------
    @property
    def league_url(self) -> str:
        if self.league_id is None:
            raise ESPNError(
                "league.id is not set in config/league.yaml -- "
                "find it in your ESPN league URL (?leagueId=XXXXXXX)"
            )
        return f"{BASE}/seasons/{self.season}/segments/0/leagues/{self.league_id}"

    def _get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        use_cache: bool = True,
    ) -> Any:
        cache_key = json.dumps([url, params, headers], sort_keys=True)
        if use_cache:
            hit = self.cache.get(cache_key)
            if hit is not None:
                return hit

        try:
            resp = self._client.get(url, params=params, headers=headers or {})
        except httpx.HTTPError as exc:
            # Network trouble only. Auth and 404 fall through below and still
            # raise -- those are configuration problems, and serving a stale
            # board instead of surfacing them would hide the real fault.
            stale = self.cache.get_stale(cache_key)
            if stale is not None:
                data, age = stale
                log.warning(
                    "ESPN unreachable (%s); falling back to a cached response "
                    "that is %.0f minutes old. Numbers may be behind the draft "
                    "room -- re-run once the connection is back.",
                    exc, age / 60,
                )
                return data
            raise ESPNError(f"network error talking to ESPN: {exc}") from exc

        if resp.status_code in (401, 403):
            raise ESPNAuthError(
                "ESPN returned "
                f"{resp.status_code}. This league is private: put ESPN_S2 and "
                "SWID in .env (see .env.example), or check that they haven't "
                "expired -- they rotate when you log out."
            )
        if resp.status_code == 404:
            raise ESPNError(
                f"ESPN returned 404 for league {self.league_id} season "
                f"{self.season}. Check league.id and league.season."
            )
        if resp.status_code >= 400:
            raise ESPNError(f"ESPN returned {resp.status_code}: {resp.text[:300]}")

        try:
            data = resp.json()
        except json.JSONDecodeError as exc:
            raise ESPNError("ESPN returned non-JSON (are cookies valid?)") from exc

        # Always write, even when the caller asked to bypass the cache on read.
        # `use_cache=False` means "don't show me a stale answer", not "keep no
        # copy" -- and the live-draft poll is exactly the call that most needs
        # a last-known-good copy to fall back on if the connection drops. Only
        # 200s reach this line, so an error body can never poison the cache.
        self.cache.set(cache_key, data)
        return data

    # -- league views ------------------------------------------------------
    def league(self, views: list[str], use_cache: bool = True) -> dict:
        """Fetch one or more league views in a single request."""
        return self._get(
            self.league_url, params={"view": views}, use_cache=use_cache
        )

    def settings(self) -> dict:
        return self.league(["mSettings"])

    def teams(self) -> dict:
        return self.league(["mTeam", "mRoster", "mSettings"])

    def matchups(self, week: int | None = None) -> dict:
        params: dict[str, Any] = {"view": ["mMatchup", "mMatchupScore"]}
        if week is not None:
            params["scoringPeriodId"] = week
        return self._get(self.league_url, params=params)

    def draft_detail(self, use_cache: bool = False) -> dict:
        """Live draft board. Cache off by default -- this changes every pick."""
        return self.league(["mDraftDetail", "mTeam"], use_cache=use_cache)

    def transactions(self) -> dict:
        return self.league(["mTransactions2"])

    # -- player universe ---------------------------------------------------
    def players(
        self,
        limit: int = 1500,
        scoring_period: int = 0,
        rank_type: str = "PPR",
        use_cache: bool = True,
    ) -> list[dict]:
        """The draftable player pool with ESPN's raw projected + actual stat lines.

        Returns a list of player entries; each carries a ``stats`` list whose
        entries are keyed by ``statId``, which is what the scoring engine
        consumes.
        """
        collected: list[dict] = []
        page = 500
        offset = 0
        while offset < limit:
            take = min(page, limit - offset)
            filt = {
                "players": {
                    "filterStatsForExternalIds": {
                        "value": [self.season - 1, self.season]
                    },
                    "filterSlotIds": {"value": ALL_OFFENSE_SLOTS},
                    "filterStatsForSourceIds": {
                        "value": [STAT_SOURCE_ACTUAL, STAT_SOURCE_PROJECTED]
                    },
                    "useFullProjectionTable": {"value": True},
                    "sortAppliedStatTotal": {
                        "sortAsc": False,
                        "sortPriority": 3,
                        "value": f"{STAT_SOURCE_PROJECTED}0{self.season}",
                    },
                    "sortDraftRanks": {
                        "sortPriority": 2,
                        "sortAsc": True,
                        "value": rank_type,
                    },
                    "sortPercOwned": {"sortAsc": False, "sortPriority": 4},
                    "limit": take,
                    "offset": offset,
                    "filterRanksForRankTypes": {"value": [rank_type]},
                }
            }
            data = self._get(
                self.league_url,
                params={"view": "kona_player_info", "scoringPeriodId": scoring_period},
                headers={"x-fantasy-filter": json.dumps(filt)},
                use_cache=use_cache,
            )
            batch = data.get("players", []) if isinstance(data, dict) else []
            collected.extend(batch)
            if len(batch) < take:
                break
            offset += take
        return collected

    def free_agents(self, week: int, limit: int = 300) -> list[dict]:
        """Currently-unrostered players, for waiver-wire advice."""
        filt = {
            "players": {
                "filterStatus": {"value": ["FREEAGENT", "WAIVERS"]},
                "filterSlotIds": {"value": ALL_OFFENSE_SLOTS},
                "filterStatsForSourceIds": {"value": [0, 1]},
                "useFullProjectionTable": {"value": True},
                "sortPercOwned": {"sortAsc": False, "sortPriority": 1},
                "limit": limit,
            }
        }
        data = self._get(
            self.league_url,
            params={"view": "kona_player_info", "scoringPeriodId": week},
            headers={"x-fantasy-filter": json.dumps(filt)},
        )
        return data.get("players", []) if isinstance(data, dict) else []

    # -- diagnostics -------------------------------------------------------
    def healthcheck(self) -> dict[str, Any]:
        """Cheap end-to-end probe used by `ffh doctor` and the UI banner."""
        result: dict[str, Any] = {
            "league_id": self.league_id,
            "season": self.season,
            "cookies_present": self.cfg.credentials.available,
        }
        try:
            data = self.league(["mSettings"], use_cache=False)
            result["ok"] = True
            result["league_name"] = (
                data.get("settings", {}).get("name") if isinstance(data, dict) else None
            )
            # mSettings carries no `teams` array -- the count lives in
            # settings.size. Reading only the array reported "None teams" on a
            # perfectly healthy league, which looks like a broken connection.
            settings = data.get("settings", {}) if isinstance(data, dict) else {}
            result["teams"] = (
                len(data.get("teams", []) or []) or settings.get("size") or None
            )
        except ESPNError as exc:
            result["ok"] = False
            result["error"] = str(exc)
        return result
