"""Configuration loading.

Single source of truth is ``config/league.yaml``. Secrets (ESPN cookies) come
from ``.env`` / environment so they never land in git.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"
RESEARCH_DIR = PROJECT_ROOT / "research"


def _deep_get(d: dict, path: str, default: Any = None) -> Any:
    cur: Any = d
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


@dataclass
class Credentials:
    """ESPN auth cookies. Only needed for private leagues."""

    espn_s2: str | None = None
    swid: str | None = None

    @property
    def available(self) -> bool:
        return bool(self.espn_s2 and self.swid)

    def as_cookies(self) -> dict[str, str]:
        if not self.available:
            return {}
        swid = self.swid or ""
        # ESPN wants the SWID wrapped in braces; tolerate either form.
        if not swid.startswith("{"):
            swid = "{" + swid.strip("{}") + "}"
        return {"espn_s2": self.espn_s2 or "", "SWID": swid}


@dataclass
class Config:
    raw: dict[str, Any] = field(default_factory=dict)
    keepers_raw: dict[str, Any] = field(default_factory=dict)
    credentials: Credentials = field(default_factory=Credentials)
    path: Path | None = None

    # -- convenience accessors -------------------------------------------
    def get(self, path: str, default: Any = None) -> Any:
        return _deep_get(self.raw, path, default)

    @property
    def league_id(self) -> int | None:
        v = self.get("league.id")
        return int(v) if v is not None else None

    @property
    def season(self) -> int:
        return int(self.get("league.season", 2026))

    @property
    def is_private(self) -> bool:
        return bool(self.get("league.private", True))

    @property
    def my_team_id(self) -> int | None:
        v = self.get("league.my_team_id")
        return int(v) if v is not None else None

    @property
    def num_teams(self) -> int:
        return int(self.get("roster.teams", 10))

    @property
    def cache_dir(self) -> Path:
        return PROJECT_ROOT / str(self.get("data.cache_dir", "data/cache"))

    @property
    def cache_ttl(self) -> int:
        return int(self.get("data.cache_ttl_seconds", 900))

    @property
    def ppr(self) -> float:
        """Points per reception actually in force."""
        return float(self.get("scoring.overrides.receptions", 0.0) or 0.0)

    def missing_required(self) -> list[str]:
        """Fields that must be filled before live data will work."""
        missing = []
        if self.league_id is None:
            missing.append("league.id")
        if self.is_private and not self.credentials.available:
            missing.append("ESPN_S2 / SWID in .env")
        return missing

    def describe(self) -> str:
        return (
            f"league={self.league_id} season={self.season} "
            f"teams={self.num_teams} ppr={self.ppr} "
            f"draft={self.get('draft.type')} keepers={self.get('keepers.enabled')}"
        )


@lru_cache(maxsize=1)
def load_config(path: str | Path | None = None) -> Config:
    load_dotenv(PROJECT_ROOT / ".env", override=False)

    cfg_path = Path(path) if path else CONFIG_DIR / "league.yaml"
    raw = {}
    if cfg_path.exists():
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}

    keepers_path = CONFIG_DIR / "keepers.yaml"
    keepers_raw = {}
    if keepers_path.exists():
        keepers_raw = yaml.safe_load(keepers_path.read_text(encoding="utf-8")) or {}

    creds = Credentials(
        espn_s2=os.getenv("ESPN_S2") or os.getenv("espn_s2"),
        swid=os.getenv("SWID") or os.getenv("swid"),
    )
    return Config(raw=raw, keepers_raw=keepers_raw, credentials=creds, path=cfg_path)


def reload_config() -> Config:
    load_config.cache_clear()
    return load_config()
