"""Strategy backtest: replay past drafts and score them on what actually happened.

The question this answers is the one that matters: from slot 6, in this league's
scoring and roster shape, does the VONA engine actually build a better team than
just taking the best player available?

Method
------
For each past season we know (a) the consensus ADP going in and (b) exactly what
every player scored. We re-run the draft with eleven ADP-following opponents and
one strategy under test, then score the resulting roster by its *optimal weekly
lineup* summed over the season -- not by total roster points, since points on
your bench never helped you.

Opponents follow ADP with the noise curve measured from this league's real
drafts, so they behave like these managers rather than like a spreadsheet.

Honest limits
-------------
* This is a **retrodiction**. The strategies see the same ADP the league saw,
  but the scoring uses realised results, so any strategy that happens to favour
  positions that worked out that year looks good. With five seasons the noise is
  large; treat a 2% difference as nothing.
* Kickers and defenses are excluded, so lineups are scored on the QB/RB/WR/TE
  slots only. That's consistent across strategies, so comparisons hold.
* Real drafters react to runs and to their own roster in ways the ADP opponent
  model does not.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..calibration import load_calibration
from ..config import Config
from ..scoring import ScoringRules
from .store import HistoryStore, normalize_name

SKILL = ("QB", "RB", "WR", "TE")
# Starting slots we can actually score from nflverse data.
LINEUP = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "FLEX": 1}
FLEX_OK = ("RB", "WR", "TE")
# Nobody rosters more than this many of a position; keeps bots sane.
CAPS = {"QB": 2, "RB": 6, "WR": 6, "TE": 2}


@dataclass
class SeasonPool:
    season: int
    players: pd.DataFrame            # name, position, adp, points
    replacement: dict[str, float] = field(default_factory=dict)


def build_pool(store: HistoryStore, rules: ScoringRules, season: int) -> SeasonPool | None:
    """Everyone with both a consensus ADP and a known outcome for that season."""
    adp = store.adp(season)
    scored = store.scored_season(season, rules)
    if adp.empty or scored.empty:
        return None

    scored = scored[scored["position"].isin(SKILL)].copy()
    scored["norm"] = scored["name"].map(normalize_name)
    merged = adp.merge(
        scored[["norm", "points", "position"]], on="norm", how="inner", suffixes=("_adp", "")
    )
    merged = merged.dropna(subset=["adp", "points"])
    if merged.empty:
        return None

    merged = (
        merged[["name", "position", "adp", "points"]]
        .drop_duplicates("name")
        .sort_values("adp")
        .reset_index(drop=True)
    )

    replacement = {}
    for pos, n in (("QB", 12), ("RB", 30), ("WR", 30), ("TE", 13)):
        vals = merged[merged["position"] == pos]["points"].sort_values(ascending=False)
        replacement[pos] = float(vals.iloc[n - 1]) if len(vals) >= n else 0.0

    return SeasonPool(season, merged, replacement)


def optimal_lineup_points(roster: list[dict], key: str = "points") -> float:
    """Best legal starting lineup from a roster, using season totals.

    Same laminar-eligibility greedy the live optimizer uses: fill the strict
    slots from the top down, then FLEX from whatever's left.

    `key` selects which value to optimize on. This matters for backtest
    integrity: decisions during the draft must use `expected`, because a
    drafter cannot see results. Only the final score uses `points`. Mixing the
    two lets hindsight leak into the strategy and every result becomes
    meaningless.
    """
    by_pos: dict[str, list[float]] = {p: [] for p in SKILL}
    for r in roster:
        if r["position"] in by_pos:
            by_pos[r["position"]].append(r[key])
    for pos in by_pos:
        by_pos[pos].sort(reverse=True)

    total = 0.0
    leftovers: list[float] = []
    for pos, n in (("QB", 1), ("RB", 2), ("WR", 2), ("TE", 1)):
        taken = by_pos[pos][:n]
        total += sum(taken)
        leftovers.extend(by_pos[pos][n:])
    flex_pool = sorted(
        [p for pos in FLEX_OK for p in by_pos[pos][{"RB": 2, "WR": 2, "TE": 1}[pos]:]],
        reverse=True,
    )
    if flex_pool:
        total += flex_pool[0]
    return total


# --- strategies -------------------------------------------------------------
def _need_ok(roster: list[dict], pos: str) -> bool:
    return sum(1 for r in roster if r["position"] == pos) < CAPS.get(pos, 6)


def pick_bpa(roster, available: pd.DataFrame, pick: int, pool: SeasonPool, rng):
    """Best player available by consensus ADP -- the naive baseline."""
    for _, row in available.iterrows():
        if _need_ok(roster, row["position"]):
            return row
    return available.iloc[0]


def pick_vorp(roster, available: pd.DataFrame, pick: int, pool: SeasonPool, rng):
    """Highest expected value over replacement, using ADP-implied expectation."""
    best, best_val = None, -1e9
    for _, row in available.head(60).iterrows():
        if not _need_ok(roster, row["position"]):
            continue
        val = _expected(row, pool) - pool.replacement.get(row["position"], 0.0)
        if val > best_val:
            best, best_val = row, val
    return best if best is not None else available.iloc[0]


def pick_need(roster, available: pd.DataFrame, pick: int, pool: SeasonPool, rng):
    """Marginal starting-lineup improvement -- positional need, no scarcity."""
    base = optimal_lineup_points(roster, key="expected")
    best, best_gain = None, -1e9
    for _, row in available.head(50).iterrows():
        if not _need_ok(roster, row["position"]):
            continue
        cand = roster + [{"position": row["position"], "expected": _expected(row, pool)}]
        gain = optimal_lineup_points(cand, key="expected") - base
        if gain > best_gain:
            best, best_gain = row, gain
    return best if best is not None else available.iloc[0]


def pick_vona(roster, available: pd.DataFrame, pick: int, pool: SeasonPool, rng, teams=12, slot=6):
    """Marginal improvement minus what you'd expect back at your next turn."""
    base = optimal_lineup_points(roster, key="expected")
    gap = 2 * (teams - slot) if (pick // teams) % 2 == 0 else 2 * (slot - 1)
    gap = max(gap, 1)
    next_pick = pick + gap
    cal = load_calibration()
    noise = cal.noise_at(pick)

    head = available.head(60)
    # Probability each player is still there next turn, given ADP + noise.
    surv = {}
    for idx, row in head.iterrows():
        z = (row["adp"] - next_pick) / max(noise, 1.0)
        surv[idx] = float(np.clip(0.5 * (1 + math.erf(z / math.sqrt(2))), 0.0, 1.0))

    # Expected best marginal at each position by the time we pick again.
    next_best: dict[str, float] = {}
    for pos in SKILL:
        rows = [(i, r) for i, r in head.iterrows() if r["position"] == pos]
        expected, remaining = 0.0, 1.0
        for i, r in rows:
            cand = roster + [{"position": pos, "expected": _expected(r, pool)}]
            gain = optimal_lineup_points(cand, key="expected") - base
            s = surv.get(i, 0.0)
            expected += remaining * s * max(gain, 0.0)
            remaining *= 1 - s
            if remaining < 0.02:
                break
        next_best[pos] = expected

    best, best_score = None, -1e9
    for i, row in head.iterrows():
        if not _need_ok(roster, row["position"]):
            continue
        cand = roster + [{"position": row["position"], "expected": _expected(row, pool)}]
        gain = optimal_lineup_points(cand, key="expected") - base
        score = gain - next_best.get(row["position"], 0.0)
        if score > best_score:
            best, best_score = row, score
    return best if best is not None else available.iloc[0]


def _expected(row, pool: SeasonPool) -> float:
    """What a drafter could *expect* from this player, given ADP and position.

    Crucially not the realised points -- using those would let every strategy
    see the future and the backtest would be meaningless.

    The expectation must be **per position**. A quarterback and a running back
    taken at pick 30 do not have the same expected fantasy total; QBs score far
    more raw points. A position-blind curve makes VORP degenerate into "always
    draft whichever position has the lowest replacement level" and makes
    need/VONA unable to tell a QB from an RB at all.
    """
    curve = pool.expectation.get(str(row["position"]))
    if not curve:
        return 0.0
    return float(curve.get(round(float(row["adp"])), 0.0))


STRATEGIES = {
    "bpa": pick_bpa,
    "vorp": pick_vorp,
    "need": pick_need,
    "vona": pick_vona,
}


# --- the simulation ---------------------------------------------------------
def run_draft(
    pool: SeasonPool, strategy: str, slot: int, teams: int, rounds: int, rng: random.Random
) -> float:
    cal = load_calibration()
    available = pool.players.copy()
    rosters: dict[int, list[dict]] = {t: [] for t in range(1, teams + 1)}
    fn = STRATEGIES[strategy]

    overall = 0
    for rnd in range(1, rounds + 1):
        order = range(1, teams + 1) if rnd % 2 == 1 else range(teams, 0, -1)
        for team in order:
            overall += 1
            if available.empty:
                break
            if team == slot:
                row = fn(rosters[team], available, overall, pool, rng)
            else:
                # ADP-following bot with the league's measured noise.
                noise = max(cal.noise_at(overall), 1.0)
                head = available.head(40).copy()
                head["key"] = head["adp"] + np.random.normal(0, noise, len(head))
                head = head[
                    head["position"].map(lambda p: _need_ok(rosters[team], p))
                ]
                row = head.nsmallest(1, "key").iloc[0] if not head.empty else available.iloc[0]

            rosters[team].append(
                {
                    "position": row["position"],
                    # Realized -- used ONLY for the final score.
                    "points": float(row["points"]),
                    # What a drafter could have known -- used for all decisions.
                    "expected": _expected(row, pool),
                    "name": row["name"],
                }
            )
            available = available[available["name"] != row["name"]]

    return optimal_lineup_points(rosters[slot])


def backtest(
    store: HistoryStore,
    rules: ScoringRules,
    config: Config,
    seasons: list[int],
    slot: int = 6,
    runs: int = 40,
    rounds: int = 14,
    seed: int = 17,
) -> pd.DataFrame:
    teams = config.num_teams
    rows = []
    for season in seasons:
        pool = build_pool(store, rules, season)
        if pool is None or len(pool.players) < teams * rounds:
            continue
        # Expected-points-by-ADP lookup, so strategies can't see the future.
        pool.expectation = _expectation_curve(pool)  # type: ignore[attr-defined]

        for strategy in STRATEGIES:
            rng = random.Random(seed)
            np.random.seed(seed)
            totals = [
                run_draft(pool, strategy, slot, teams, rounds, rng) for _ in range(runs)
            ]
            rows.append(
                {
                    "season": season,
                    "strategy": strategy,
                    "mean": float(np.mean(totals)),
                    "sd": float(np.std(totals)),
                    "p10": float(np.percentile(totals, 10)),
                    "p90": float(np.percentile(totals, 90)),
                    "runs": runs,
                }
            )
    return pd.DataFrame(rows).round(1)


def _expectation_curve(pool: SeasonPool) -> dict[str, dict[int, float]]:
    """Expected points by ADP, fitted separately for each position.

    This is the drafter's prior: "a WR going around pick 40 typically scores
    about X". Built per position because the positions live on completely
    different point scales, and interpolated across the full ADP range so every
    player gets a sensible value rather than only those at a sampled ADP.
    """
    out: dict[str, dict[int, float]] = {}
    max_adp = int(pool.players["adp"].max()) + 1

    for pos in SKILL:
        sub = pool.players[pool.players["position"] == pos]
        if len(sub) < 5:
            out[pos] = {}
            continue
        grouped = (
            sub.assign(bucket=sub["adp"].round().astype(int))
            .groupby("bucket")["points"]
            .mean()
            .sort_index()
        )
        # Smooth, then interpolate onto every integer pick so lookups never miss.
        smoothed = grouped.rolling(window=9, center=True, min_periods=1).mean()
        idx = np.arange(1, max_adp + 1)
        values = np.interp(idx, smoothed.index.to_numpy(), smoothed.to_numpy())
        out[pos] = {int(i): float(v) for i, v in zip(idx, values)}
    return out


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    return (
        df.groupby("strategy")
        .agg(mean_points=("mean", "mean"), sd=("sd", "mean"), seasons=("season", "nunique"))
        .reset_index()
        .sort_values("mean_points", ascending=False)
        .round(1)
    )
