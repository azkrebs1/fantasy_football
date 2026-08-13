"""Fetch + cache historical data, and join it on ESPN player ids."""

from __future__ import annotations

import io
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pandas as pd

from ..config import Config, load_config
from ..espn.constants import STAT_IDS

log = logging.getLogger(__name__)

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json",
}
ESPN_BASE = "https://lm-api-reads.fantasy.espn.com/apis/v3/games/ffl"
NFLVERSE = "https://github.com/nflverse/nflverse-data/releases/download"

# nflverse moved season stats between release tags; older years live under
# `player_stats`, newer under `stats_player`. Try both rather than pinning.
STAT_TAGS = ("stats_player", "player_stats")

# nflverse column -> the ESPN statId our scoring table is keyed by. Only the
# columns that actually score points; everything else is ignored.
NFLVERSE_TO_STAT_ID: dict[str, int] = {
    "passing_yards": STAT_IDS["passing_yards"],
    "passing_tds": STAT_IDS["passing_td"],
    "passing_interceptions": STAT_IDS["interceptions"],
    "rushing_yards": STAT_IDS["rushing_yards"],
    "rushing_tds": STAT_IDS["rushing_td"],
    "receptions": STAT_IDS["receptions"],
    "receiving_yards": STAT_IDS["receiving_yards"],
    "receiving_tds": STAT_IDS["receiving_td"],
    "rushing_fumbles_lost": STAT_IDS["fumbles_lost"],
    "receiving_fumbles_lost": STAT_IDS["fumbles_lost"],
    "sack_fumbles_lost": STAT_IDS["fumbles_lost"],
}
# Older nflverse releases used a different name for interceptions thrown.
COLUMN_ALIASES = {"passing_interceptions": ("passing_interceptions", "interceptions")}


SUFFIXES = (" jr", " sr", " ii", " iii", " iv", " v")


def normalize_name(name: object) -> str:
    """Loose name key for joining sources that don't share an id.

    Handles the usual fantasy-data mismatches: punctuation (D'Andre / DAndre),
    generational suffixes (Marvin Harrison Jr.), and casing.
    """
    s = str(name or "").lower()
    s = "".join(ch for ch in s if ch.isalnum() or ch.isspace())
    s = " ".join(s.split())
    for suffix in SUFFIXES:
        if s.endswith(suffix):
            s = s[: -len(suffix)].strip()
    return s.replace(" ", "")


@dataclass
class HistoryStore:
    config: Config = field(default_factory=load_config)
    ttl: int = 7 * 86_400          # historical data barely changes
    _crosswalk: pd.DataFrame | None = None

    @property
    def dir(self) -> Path:
        d = self.config.cache_dir / "history"
        d.mkdir(parents=True, exist_ok=True)
        return d

    # -- plumbing ---------------------------------------------------------
    def _cached(self, filename: str, fetch) -> bytes | None:
        p = self.dir / filename
        if p.exists() and (time.time() - p.stat().st_mtime) < self.ttl:
            return p.read_bytes()
        try:
            data = fetch()
        except Exception as exc:  # noqa: BLE001
            log.warning("fetch failed for %s: %s", filename, exc)
            return p.read_bytes() if p.exists() else None
        if data is None:
            return p.read_bytes() if p.exists() else None
        p.write_bytes(data)
        return data

    def _get(self, url: str, **kw) -> bytes | None:
        r = httpx.get(url, headers=UA, timeout=120, follow_redirects=True, **kw)
        if r.status_code != 200:
            return None
        return r.content

    # -- nflverse ---------------------------------------------------------
    def player_crosswalk(self) -> pd.DataFrame:
        """gsis_id <-> espn_id <-> name. The join key for everything else."""
        if self._crosswalk is not None:
            return self._crosswalk
        raw = self._cached(
            "nflverse_players.csv", lambda: self._get(f"{NFLVERSE}/players/players.csv")
        )
        if raw is None:
            self._crosswalk = pd.DataFrame(columns=["gsis_id", "espn_id", "display_name"])
            return self._crosswalk

        df = pd.read_csv(io.BytesIO(raw), low_memory=False)
        name_col = next(
            (c for c in ("display_name", "football_name", "full_name") if c in df.columns),
            None,
        )
        keep = [c for c in ("gsis_id", "espn_id", "position") if c in df.columns]
        if name_col:
            keep.append(name_col)
        df = df[keep].copy()
        if name_col and name_col != "display_name":
            df = df.rename(columns={name_col: "display_name"})
        df = df.dropna(subset=["espn_id"])
        df["espn_id"] = pd.to_numeric(df["espn_id"], errors="coerce").astype("Int64")
        self._crosswalk = df.dropna(subset=["espn_id"]).drop_duplicates("espn_id")
        return self._crosswalk

    def season_stats(self, season: int) -> pd.DataFrame:
        """Regular-season player totals for one year, from nflverse."""
        filename = f"nflverse_season_{season}.csv"
        raw = self._cached(filename, lambda: self._fetch_season(season))
        if raw is None:
            return pd.DataFrame()
        return pd.read_csv(io.BytesIO(raw), low_memory=False)

    def _fetch_season(self, season: int) -> bytes | None:
        for tag in STAT_TAGS:
            data = self._get(f"{NFLVERSE}/{tag}/stats_player_reg_{season}.csv")
            if data:
                log.info("nflverse %s season stats from tag '%s'", season, tag)
                return data
        return None

    # -- espn league history ----------------------------------------------
    def draft_picks(self, season: int) -> pd.DataFrame:
        """This league's actual draft for a past season."""
        filename = f"espn_draft_{season}.json"

        def fetch() -> bytes | None:
            url = f"{ESPN_BASE}/leagueHistory/{self.config.league_id}"
            r = httpx.get(
                url,
                headers=UA,
                cookies=self.config.credentials.as_cookies(),
                params={"seasonId": season, "view": ["mDraftDetail", "mTeam"]},
                timeout=60,
            )
            return r.content if r.status_code == 200 else None

        raw = self._cached(filename, fetch)
        if raw is None:
            return pd.DataFrame()

        payload = json.loads(raw)
        payload = payload[0] if isinstance(payload, list) and payload else payload
        picks = (payload.get("draftDetail") or {}).get("picks") or []
        rows = [
            {
                "season": season,
                "overall": p.get("overallPickNumber"),
                "round": p.get("roundId"),
                "round_pick": p.get("roundPickNumber"),
                "team_id": p.get("teamId"),
                "espn_id": p.get("playerId"),
                "keeper": bool(p.get("keeper") or p.get("reservedForKeeper")),
            }
            for p in picks
            if (p.get("playerId") or -1) > 0
        ]
        df = pd.DataFrame(rows)

        teams = {
            t["id"]: (t.get("name") or f"{t.get('location','')} {t.get('nickname','')}".strip())
            for t in (payload.get("teams") or [])
        }
        if not df.empty:
            df["team"] = df["team_id"].map(teams)
        return df

    def team_names(self, season: int) -> dict[int, str]:
        df = self.draft_picks(season)
        if df.empty or "team" not in df:
            return {}
        return dict(df.drop_duplicates("team_id")[["team_id", "team"]].values)

    # -- market consensus (ADP) -------------------------------------------
    def adp(self, season: int, teams: int | None = None, fmt: str = "ppr") -> pd.DataFrame:
        """Consensus ADP for a season, from FantasyFootballCalculator.

        Needed because ESPN doesn't retain historical ADP, and without an
        external consensus you cannot measure how far managers strayed from it
        -- a single draft can't reveal the consensus it deviated from.

        Aggregated over thousands of real drafts at the same league size, so
        it's a fair stand-in for what the market believed that preseason.
        """
        teams = teams or self.config.num_teams
        filename = f"adp_{fmt}_{teams}_{season}.json"

        def fetch() -> bytes | None:
            r = httpx.get(
                "https://fantasyfootballcalculator.com/api/v1/adp/" + fmt,
                headers=UA,
                params={"teams": teams, "year": season, "position": "all"},
                timeout=60,
            )
            return r.content if r.status_code == 200 else None

        raw = self._cached(filename, fetch)
        if raw is None:
            return pd.DataFrame()
        payload = json.loads(raw)
        rows = payload.get("players") or []
        if not rows:
            return pd.DataFrame()
        df = pd.DataFrame(rows)
        df["season"] = season
        df["norm"] = df["name"].map(normalize_name)
        keep = [c for c in ("season", "name", "norm", "position", "team", "adp", "times_drafted") if c in df.columns]
        return df[keep]

    # -- the join ---------------------------------------------------------
    def scored_season(self, season: int, rules) -> pd.DataFrame:
        """Every player's actual fantasy points for `season`, under OUR rules.

        This is the point of doing it ourselves: nflverse gives raw box-score
        production, and we run it through the same ScoringRules the draft board
        uses. So historical value is measured on the league's real 0.5 PPR
        scoring, not on whatever a third party assumed.
        """
        stats = self.season_stats(season)
        if stats.empty:
            return pd.DataFrame()

        cross = self.player_crosswalk()
        id_col = "player_id" if "player_id" in stats.columns else "gsis_id"
        df = stats.merge(
            cross[["gsis_id", "espn_id"]], left_on=id_col, right_on="gsis_id", how="left"
        )

        name_col = next(
            (c for c in ("player_display_name", "player_name", "display_name")
             if c in df.columns),
            None,
        )
        pos_col = "position" if "position" in df.columns else None

        def score_row(row) -> float:
            total = 0.0
            position = str(row[pos_col]) if pos_col else None
            for col, stat_id in NFLVERSE_TO_STAT_ID.items():
                value = self._column_value(row, col, df.columns)
                if value:
                    total += rules.points_for(stat_id, position) * float(value)
            return round(total, 2)

        out = pd.DataFrame(
            {
                "season": season,
                "espn_id": df["espn_id"],
                "name": df[name_col] if name_col else None,
                "position": df[pos_col] if pos_col else None,
                "games": df["games"] if "games" in df.columns else pd.NA,
                "points": df.apply(score_row, axis=1),
            }
        )
        out = out.dropna(subset=["espn_id"])
        out["espn_id"] = out["espn_id"].astype("Int64")
        # A player traded mid-season can appear on multiple rows.
        return (
            out.groupby(["season", "espn_id"], as_index=False)
            .agg({"name": "first", "position": "first", "games": "sum", "points": "sum"})
        )

    @staticmethod
    def _column_value(row, col: str, columns) -> float:
        for candidate in COLUMN_ALIASES.get(col, (col,)):
            if candidate in columns:
                value = row[candidate]
                return 0.0 if pd.isna(value) else float(value)
        return 0.0

    def draft_with_outcomes(self, season: int, rules, with_adp: bool = True) -> pd.DataFrame:
        """The season's draft, joined to consensus ADP and to actual points.

        Columns of interest:
            overall, round, team        -- where and by whom the pick was made
            adp, reach                  -- consensus, and how far off it went.
                                           reach = adp - overall, so POSITIVE
                                           means drafted earlier than consensus
            points, matched             -- what he actually scored, and whether
                                           we have stats for him at all
        `matched` is False for kickers and defenses: nflverse keeps kicking and
        team-defense production in separate datasets, so those picks must be
        excluded from value analysis rather than counted as zero-point busts.
        """
        picks = self.draft_picks(season)
        scored = self.scored_season(season, rules)
        if picks.empty or scored.empty:
            return pd.DataFrame()

        merged = picks.merge(scored, on=["season", "espn_id"], how="left")
        merged["matched"] = merged["points"].notna()
        merged["points"] = merged["points"].fillna(0.0)

        if with_adp:
            adp = self.adp(season)
            if not adp.empty:
                merged["norm"] = merged["name"].map(normalize_name)
                merged = merged.merge(
                    adp[["norm", "adp"]].drop_duplicates("norm"), on="norm", how="left"
                )
                # Positive = taken EARLIER than consensus (a reach);
                # negative = fell past consensus (a value pick).
                merged["reach"] = merged["adp"] - merged["overall"]
            else:
                merged["adp"] = pd.NA
                merged["reach"] = pd.NA

        return merged.sort_values("overall").reset_index(drop=True)

    def available_seasons(self, back_to: int = 2021) -> list[int]:
        """Seasons where both the draft and the stats are actually retrievable."""
        out = []
        for yr in range(self.config.season - 1, back_to - 1, -1):
            if not self.draft_picks(yr).empty and not self.season_stats(yr).empty:
                out.append(yr)
        return sorted(out)
