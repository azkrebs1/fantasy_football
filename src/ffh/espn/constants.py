"""ESPN fantasy API magic numbers.

Note on scoring: ffh deliberately does NOT rely on this stat-name map to score
players. Scoring is applied by ``statId -> points`` pulled from the league's own
settings, so it is exact even if a name here is wrong. This map exists only for
display and for the config overrides.
"""

from __future__ import annotations

# --- positions --------------------------------------------------------------
POSITION_BY_ID: dict[int, str] = {
    1: "QB",
    2: "RB",
    3: "WR",
    4: "TE",
    5: "K",
    7: "P",
    9: "DT",
    10: "DE",
    11: "LB",
    12: "CB",
    13: "S",
    14: "DB",
    16: "D/ST",
}
ID_BY_POSITION = {v: k for k, v in POSITION_BY_ID.items()}

SKILL_POSITIONS = ("QB", "RB", "WR", "TE", "K", "D/ST")
FLEX_POSITIONS = ("RB", "WR", "TE")

# --- lineup slots -----------------------------------------------------------
SLOT_BY_ID: dict[int, str] = {
    0: "QB",
    1: "TQB",
    2: "RB",
    3: "RB/WR",
    4: "WR",
    5: "WR/TE",
    6: "TE",
    7: "OP",
    8: "DT",
    9: "DE",
    10: "LB",
    11: "DL",
    12: "CB",
    13: "S",
    14: "DB",
    15: "DP",
    16: "D/ST",
    17: "K",
    18: "P",
    19: "HC",
    20: "BE",
    21: "IR",
    22: "UNKNOWN",
    23: "FLEX",
    24: "ER",
}
ID_BY_SLOT = {v: k for k, v in SLOT_BY_ID.items()}

# Slots that actually score points in a starting lineup.
STARTING_SLOT_IDS = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 23}
BENCH_SLOT_IDS = {20, 21, 24}

# Which real positions may legally fill a given slot.
SLOT_ELIGIBILITY: dict[str, tuple[str, ...]] = {
    "QB": ("QB",),
    "TQB": ("QB",),
    "RB": ("RB",),
    "RB/WR": ("RB", "WR"),
    "WR": ("WR",),
    "WR/TE": ("WR", "TE"),
    "TE": ("TE",),
    "FLEX": ("RB", "WR", "TE"),
    "OP": ("QB", "RB", "WR", "TE"),
    "K": ("K",),
    "D/ST": ("D/ST",),
}

# --- pro teams --------------------------------------------------------------
PRO_TEAM_BY_ID: dict[int, str] = {
    0: "FA",
    1: "ATL",
    2: "BUF",
    3: "CHI",
    4: "CIN",
    5: "CLE",
    6: "DAL",
    7: "DEN",
    8: "DET",
    9: "GB",
    10: "TEN",
    11: "IND",
    12: "KC",
    13: "LV",
    14: "LAR",
    15: "MIA",
    16: "MIN",
    17: "NE",
    18: "NO",
    19: "NYG",
    20: "NYJ",
    21: "PHI",
    22: "ARI",
    23: "PIT",
    24: "LAC",
    25: "SF",
    26: "SEA",
    27: "TB",
    28: "WSH",
    29: "CAR",
    30: "JAX",
    33: "BAL",
    34: "HOU",
}

# --- injury -----------------------------------------------------------------
# Multiplier applied to projections by injury designation. Tunable.
INJURY_AVAILABILITY: dict[str, float] = {
    "ACTIVE": 1.0,
    "NORMAL": 1.0,
    "QUESTIONABLE": 0.75,
    "DOUBTFUL": 0.25,
    "OUT": 0.0,
    "INJURY_RESERVE": 0.0,
    "SUSPENSION": 0.0,
    "DAY_TO_DAY": 0.85,
    "PROBABLE": 0.95,
}

# The table above answers "will he play THIS WEEK", which is the right question
# in season and the wrong one before the season starts. A designation carried in
# late August is mostly load management and precaution: applied as a season-long
# multiplier it charges a player 25% of their entire year for a Wednesday rest
# day. Measured on the 2026-08-26 board that single effect was worth ~50 ranks
# to Josh Jacobs and Jeremiyah Love and doubled Ja'Marr Chase's VORP -- a larger
# distortion than every scouting adjustment in adjustments.yaml combined, and it
# double-counts the injuries the scouts have already priced into their
# multipliers.
#
# So before week 1 the designation is treated as a nudge, not a verdict, and the
# real pricing is left to research. OUT/IR/PUP keep real weight because a player
# who is already ruled out in August is genuinely missing time, but not the whole
# season -- an IR stash still has trade and stretch-run value.
#
# Which table is in force is decided by ESPN's own `latestScoringPeriod`, not by
# a date we maintain: see `is_preseason()` in valuation.py.
PRESEASON_INJURY_AVAILABILITY: dict[str, float] = {
    "ACTIVE": 1.0,
    "NORMAL": 1.0,
    "QUESTIONABLE": 0.97,
    "DOUBTFUL": 0.85,
    "OUT": 0.55,
    "INJURY_RESERVE": 0.35,
    "SUSPENSION": 0.55,
    "DAY_TO_DAY": 0.98,
    "PROBABLE": 1.0,
}

# --- stat ids ---------------------------------------------------------------
# Best-effort display names. See module docstring: not used for scoring math.
STAT_NAMES: dict[int, str] = {
    0: "passing_attempts",
    1: "passing_completions",
    3: "passing_yards",
    4: "passing_td",
    19: "two_point_pass",
    20: "interceptions",
    23: "rushing_attempts",
    24: "rushing_yards",
    25: "rushing_td",
    26: "two_point_rush",
    41: "receiving_targets",
    42: "receiving_yards",
    43: "receiving_td",
    44: "two_point_reception",
    53: "receptions",
    58: "targets",
    68: "fumbles",
    72: "fumbles_lost",
    74: "made_fg_50plus",
    77: "made_fg_40_49",
    80: "made_fg_0_39",
    83: "made_fg",
    84: "attempted_fg",
    85: "missed_fg",
    86: "made_xp",
    88: "missed_xp",
    89: "dst_points_allowed_0",
    90: "dst_points_allowed_1_6",
    91: "dst_points_allowed_7_13",
    92: "dst_points_allowed_14_17",
    93: "dst_blocked_kick_td",
    95: "dst_interceptions",
    96: "dst_fumbles_recovered",
    97: "dst_blocked_kick",
    98: "dst_safety",
    99: "dst_sack",
    101: "dst_kick_return_td",
    102: "dst_punt_return_td",
    103: "dst_int_return_td",
    104: "dst_fumble_return_td",
    123: "dst_points_allowed_28_34",
    124: "dst_points_allowed_35_45",
    128: "dst_yards_allowed_100_199",
}
STAT_IDS = {v: k for k, v in STAT_NAMES.items()}

# Config-override key -> the stat ids it controls.
OVERRIDE_STAT_IDS: dict[str, tuple[int, ...]] = {
    "receptions": (53,),
    "passing_yards": (3,),
    "passing_td": (4,),
    "interceptions": (20,),
    "rushing_yards": (24,),
    "rushing_td": (25,),
    "receiving_yards": (42,),
    "receiving_td": (43,),
    "fumbles_lost": (72,),
    "two_point_conversion": (19, 26, 44),
}

# --- stat source / split ----------------------------------------------------
STAT_SOURCE_ACTUAL = 0
STAT_SOURCE_PROJECTED = 1
STAT_SPLIT_SEASON = 0
STAT_SPLIT_WEEK = 1
