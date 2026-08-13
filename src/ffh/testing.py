"""Synthetic league fixtures.

Two jobs:

1. Let the whole pipeline be tested without touching ESPN (or needing cookies).
2. Power `ffh demo`, so you can watch the engine work before your league is
   configured -- useful for sanity-checking that a scoring change actually
   moves the rankings the way you expect.

The fake data is shaped exactly like ESPN's: raw ``statId -> value`` stat lines,
so the scoring engine does real work on it rather than being bypassed.
"""

from __future__ import annotations

import random
from typing import Any

from .espn.constants import (
    ID_BY_POSITION,
    STAT_IDS,
    STAT_SOURCE_ACTUAL,
    STAT_SOURCE_PROJECTED,
)

# The stat line of the #1 player at each position -- roughly a real elite season.
TOP_LINE: dict[str, dict[str, float]] = {
    "QB": {
        "passing_yards": 4800, "passing_td": 38, "interceptions": 10,
        "rushing_yards": 400, "rushing_td": 4,
    },
    "RB": {
        "rushing_yards": 1500, "rushing_td": 14,
        "receptions": 60, "receiving_yards": 480, "receiving_td": 2,
    },
    "WR": {
        "receptions": 110, "receiving_yards": 1600, "receiving_td": 13,
    },
    "TE": {
        "receptions": 95, "receiving_yards": 1100, "receiving_td": 10,
    },
    "K": {"made_fg": 35, "made_xp": 45, "missed_fg": 4},
    "D/ST": {
        "dst_sack": 55, "dst_interceptions": 20,
        "dst_fumbles_recovered": 14, "dst_points_allowed_14_17": 8,
    },
}

# (pool size, floor as a fraction of the #1 player, decay exponent).
# The decay is what makes positional scarcity real: RB and WR fall off a cliff
# and then flatten, while K and D/ST are nearly flat -- which is exactly why
# VORP puts running backs at the top of a board and kickers at the bottom.
CURVE: dict[str, tuple[int, float, float]] = {
    "QB":   (32, 0.45, 1.3),
    "RB":   (70, 0.085, 1.6),
    "WR":   (90, 0.12, 1.5),
    "TE":   (32, 0.16, 1.4),
    "K":    (32, 0.60, 1.0),
    "D/ST": (32, 0.50, 1.0),
}

# Stats where being good means having FEWER of them.
NEGATIVE_STATS = {"interceptions", "missed_fg", "fumbles_lost"}

# How much the market over/under-drafts a position relative to its real value.
# Quarterbacks and tight ends go later than their raw points suggest.
DRAFT_WEIGHT = {"QB": 0.62, "RB": 1.0, "WR": 0.98, "TE": 0.72, "K": 0.06, "D/ST": 0.08}

POOL_SIZE = {pos: n for pos, (n, _, _) in CURVE.items()}

FIRST = ["Marcus", "Devon", "Elijah", "Trey", "Kade", "Jalen", "Rome", "Blake",
         "Isaiah", "Corey", "Tank", "Amari", "Dane", "Rico", "Sean", "Malik",
         "Chris", "Owen", "Zane", "Trevor", "Kyren", "Jaxon", "Drew", "Kellen"]
LAST = ["Holloway", "Briscoe", "Vance", "Okafor", "Ramsey", "Kettle", "Duarte",
        "Salazar", "Whitlock", "Mbeki", "Rossi", "Kane", "Prentice", "Alvarado",
        "Fontenot", "Baugh", "Kirkland", "Nakamura", "Ostrowski", "Teague",
        "Fairbanks", "Cobb", "Lindqvist", "Adeyemi"]
TEAMS = ["KC", "BUF", "PHI", "SF", "DET", "BAL", "CIN", "DAL", "MIA", "GB",
         "HOU", "LAR", "NYJ", "MIN", "SEA", "TB"]


def _scale_at(position: str, index: int) -> float:
    """Fraction of the #1 player's production earned by the `index`-th player."""
    n, floor, decay = CURVE[position]
    if n <= 1:
        return 1.0
    share = max(0.0, 1.0 - index / (n - 1))
    return floor + (1.0 - floor) * (share ** decay)


def _stat_block(position: str, scale: float, rng: random.Random) -> dict[str, float]:
    """Stat line for a player producing `scale` of the positional top line."""
    stats: dict[str, float] = {}
    for stat_name, top in TOP_LINE[position].items():
        sid = STAT_IDS.get(stat_name)
        if sid is None:
            continue
        if stat_name in NEGATIVE_STATS:
            # Worse players commit more of these, so the curve runs backwards.
            value = top * (2.0 - scale) + rng.gauss(0, top * 0.15)
        else:
            value = top * scale + rng.gauss(0, top * 0.06)
        stats[str(sid)] = max(0.0, round(value, 1))
    return stats


def fake_player_pool(season: int = 2026, seed: int = 7) -> list[dict[str, Any]]:
    """A player pool in ESPN's ``kona_player_info`` shape."""
    rng = random.Random(seed)
    players: list[dict[str, Any]] = []
    pid = 1000

    # Rough ADP ordering: build every player, then sort by projected quality.
    staged: list[tuple[float, dict[str, Any]]] = []
    for position, count in POOL_SIZE.items():
        for i in range(count):
            pid += 1
            scale = _scale_at(position, i)
            proj = _stat_block(position, scale, rng)
            # Last season: correlated with the projection but not identical.
            prior_scale = min(1.15, max(0.02, scale + rng.gauss(0, 0.09)))
            prior = _stat_block(position, prior_scale, rng)

            injured = rng.random() < 0.06
            entry = {
                "id": pid,
                "onTeamId": 0,
                "player": {
                    "id": pid,
                    "fullName": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                    "defaultPositionId": ID_BY_POSITION.get(position, 1),
                    "proTeamId": rng.randint(1, 16),
                    "eligibleSlots": [],
                    "injuryStatus": rng.choice(["QUESTIONABLE", "OUT"]) if injured else "ACTIVE",
                    "ownership": {
                        "percentOwned": round(100 * scale, 1),
                        "percentStarted": round(90 * scale, 1),
                    },
                    "stats": [
                        {
                            "statSourceId": STAT_SOURCE_PROJECTED,
                            "statSplitTypeId": 0,
                            "seasonId": season,
                            "scoringPeriodId": 0,
                            "stats": proj,
                            "appliedTotal": 0.0,
                        },
                        {
                            "statSourceId": STAT_SOURCE_ACTUAL,
                            "statSplitTypeId": 0,
                            "seasonId": season - 1,
                            "scoringPeriodId": 0,
                            "stats": prior,
                            "appliedTotal": 0.0,
                        },
                    ],
                },
            }
            staged.append((scale * DRAFT_WEIGHT[position], entry))
            players.append(entry)

    staged.sort(key=lambda x: x[0], reverse=True)
    for rank, (_, entry) in enumerate(staged, 1):
        entry["player"]["ownership"]["averageDraftPosition"] = float(rank)
        entry["player"]["draftRanksByRankType"] = {"PPR": {"rank": rank}}
    return players


def fake_settings(teams: int = 10) -> dict[str, Any]:
    """A league settings payload with a standard scoring table."""
    scoring = {
        "passing_yards": 0.04, "passing_td": 4, "interceptions": -2,
        "rushing_yards": 0.1, "rushing_td": 6,
        "receptions": 0.0, "receiving_yards": 0.1, "receiving_td": 6,
        "fumbles_lost": -2,
        "made_fg": 3, "made_xp": 1, "missed_fg": -1,
        "dst_sack": 1, "dst_interceptions": 2, "dst_fumbles_recovered": 2,
        "dst_points_allowed_14_17": 1,
    }
    items = [
        {"statId": STAT_IDS[name], "points": pts, "isReverseItem": False}
        for name, pts in scoring.items()
        if name in STAT_IDS
    ]
    return {
        "settings": {
            "name": "Demo League",
            "size": teams,
            "scoringSettings": {"scoringItems": items},
            "rosterSettings": {
                "lineupSlotCounts": {
                    "0": 1,   # QB
                    "2": 2,   # RB
                    "4": 2,   # WR
                    "6": 1,   # TE
                    "23": 1,  # FLEX
                    "16": 1,  # D/ST
                    "17": 1,  # K
                    "20": 6,  # bench
                    "21": 1,  # IR
                }
            },
        },
        "teams": [{"id": i + 1} for i in range(teams)],
    }


class FakeESPNClient:
    """Drop-in stand-in for ESPNClient. No network, deterministic."""

    def __init__(self, config=None, season: int = 2026, teams: int = 10, seed: int = 7):
        self.cfg = config
        self.season = season
        self.league_id = 999999
        self._teams = teams
        self._pool = fake_player_pool(season, seed)
        self._settings = fake_settings(teams)

    def settings(self) -> dict:
        return self._settings

    def league(self, views, use_cache=True) -> dict:
        return self._settings

    def players(self, limit=1500, **kw) -> list[dict]:
        return self._pool[:limit]

    def free_agents(self, week, limit=300) -> list[dict]:
        return self._pool[80 : 80 + limit]

    def teams(self) -> dict:
        """Deal the top players out into rosters so weekly tools have input.

        Deals in ADP order, snaking, the way a real draft would -- dealing from
        the raw pool leaves every roster without a TE or kicker, which makes the
        lineup optimizer look broken when it isn't.
        """
        def adp(p: dict) -> float:
            return p["player"]["ownership"].get("averageDraftPosition", 9999)

        def is_pos(p: dict, position: str) -> bool:
            return p["player"]["defaultPositionId"] == ID_BY_POSITION[position]

        by_adp = sorted(self._pool, key=adp)
        skill = [p for p in by_adp if not (is_pos(p, "K") or is_pos(p, "D/ST"))]
        kickers = [p for p in by_adp if is_pos(p, "K")]
        defenses = [p for p in by_adp if is_pos(p, "D/ST")]

        rosters: list[list[dict]] = [[] for _ in range(self._teams)]
        for rnd in range(12):
            for t in range(self._teams):
                # Snake order, so roster strength is distributed like a real draft.
                idx = rnd * self._teams + (t if rnd % 2 == 0 else self._teams - 1 - t)
                if idx < len(skill):
                    rosters[t].append(skill[idx])
        # Everyone takes a defense and a kicker at the end, as they do.
        for t in range(self._teams):
            if t < len(defenses):
                rosters[t].append(defenses[t])
            if t < len(kickers):
                rosters[t].append(kickers[t])

        out = []
        for t in range(self._teams):
            entries = [
                {"playerId": p["id"], "lineupSlotId": 20, "playerPoolEntry": p}
                for p in rosters[t]
            ]
            out.append(
                {
                    "id": t + 1,
                    "name": f"Demo Team {t + 1}",
                    "abbrev": f"DT{t + 1}",
                    "owners": [{"firstName": "Demo", "lastName": f"Owner {t + 1}"}],
                    "roster": {"entries": entries},
                }
            )
        # Settings first: it carries its own bare "teams" list, which must not
        # clobber the rosters we just built.
        return {**self._settings, "teams": out}

    def draft_detail(self, use_cache=False) -> dict:
        """A pre-draft schedule, exactly as ESPN publishes one.

        ESPN seeds every pick of an undrafted league as a placeholder row with
        ``playerId: -1``. Reproducing that here is deliberate: treating those
        rows as completed picks makes an undrafted league look fully drafted,
        which is the kind of bug that only shows up on real data.
        """
        rounds = 17
        order = list(range(1, self._teams + 1))
        picks = []
        overall = 0
        for rnd in range(1, rounds + 1):
            seq = order if rnd % 2 == 1 else list(reversed(order))
            for i, team_id in enumerate(seq, start=1):
                overall += 1
                picks.append(
                    {
                        "overallPickNumber": overall,
                        "roundId": rnd,
                        "roundPickNumber": i,
                        "teamId": team_id,
                        "playerId": -1,
                        "keeper": False,
                        # One team has a keeper reserved in round 7.
                        "reservedForKeeper": rnd == 7 and team_id == 1,
                    }
                )
        return {
            "draftDetail": {"picks": picks, "inProgress": False, "drafted": False},
            "settings": {"draftSettings": {"pickOrder": order}},
        }

    def matchups(self, week=None) -> dict:
        schedule = []
        for i in range(0, self._teams, 2):
            schedule.append(
                {
                    "matchupPeriodId": week or 1,
                    "home": {"teamId": i + 1, "totalPoints": 0.0},
                    "away": {"teamId": i + 2, "totalPoints": 0.0},
                }
            )
        return {"schedule": schedule}

    def healthcheck(self) -> dict:
        return {"ok": True, "league_name": "Demo League", "teams": self._teams}

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass
