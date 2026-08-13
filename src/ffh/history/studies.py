"""The research pass: turn three seasons of real drafts into measured constants.

Every function here answers a question the model currently answers with a
guess, and returns something that can be written back into config. Nothing
here is hand-tuned -- if a number moves, it's because the data moved.

Scope note: kickers and defenses are excluded throughout. nflverse keeps
kicking and team-defense production in separate datasets, so including them
would count every kicker as a zero-point bust and poison the late-round
analysis. They're pure last-round streamers anyway.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..scoring import ScoringRules
from .store import HistoryStore

log = logging.getLogger(__name__)

SKILL = ("QB", "RB", "WR", "TE")

# Beyond this pick, consensus-ADP coverage thins out and the picks that still
# have an ADP are a biased sample (the ones that fell furthest).
RELIABLE_MAX_PICK = 130


def _pool(store: HistoryStore, rules: ScoringRules, seasons: list[int]) -> pd.DataFrame:
    frames = []
    for yr in seasons:
        df = store.draft_with_outcomes(yr, rules)
        if not df.empty:
            frames.append(df)
    if not frames:
        return pd.DataFrame()
    pool = pd.concat(frames, ignore_index=True)
    pool = pool[pool["matched"] & pool["position"].isin(SKILL)]
    return pool.reset_index(drop=True)


# --- 1. what a pick is actually worth ---------------------------------------
@dataclass
class ValueCurve:
    by_pick: pd.DataFrame                  # overall pick -> expected points
    by_round_position: pd.DataFrame
    seasons: list[int] = field(default_factory=list)
    n: int = 0

    def expected_at(self, pick: int) -> float:
        if self.by_pick.empty:
            return 0.0
        row = self.by_pick.iloc[(self.by_pick["overall"] - pick).abs().argsort()[:1]]
        return float(row["smoothed"].iloc[0])


def value_curve(store: HistoryStore, rules: ScoringRules, seasons: list[int]) -> ValueCurve:
    """Points actually delivered as a function of where a player was drafted.

    This is the empirical version of what `expected_value_at_pick` currently
    approximates from ADP ordering, and it's the backbone of keeper valuation:
    a keeper costing a 9th is only good if he beats what 9th-round picks
    actually return in this league.
    """
    pool = _pool(store, rules, seasons)
    if pool.empty:
        return ValueCurve(pd.DataFrame(), pd.DataFrame())

    by_pick = (
        pool.groupby("overall")
        .agg(points=("points", "mean"), n=("points", "size"))
        .reset_index()
    )
    # Rolling median over the pick axis: robust to the one league-winning
    # 15th-rounder who would otherwise bend the whole curve.
    by_pick["smoothed"] = (
        by_pick["points"].rolling(window=15, center=True, min_periods=3).median()
    )
    by_pick["smoothed"] = by_pick["smoothed"].bfill().ffill()

    by_round_position = (
        pool.groupby(["round", "position"])
        .agg(points=("points", "mean"), median=("points", "median"), n=("points", "size"))
        .reset_index()
    )
    return ValueCurve(by_pick, by_round_position, seasons, len(pool))


# --- 2. how volatile each position really is --------------------------------
def positional_volatility(
    store: HistoryStore, rules: ScoringRules, seasons: list[int]
) -> pd.DataFrame:
    """Measured coefficient of variation per position.

    Replaces the hand-typed CV_BY_POSITION priors in valuation.py. Two flavours:

    * `cv_raw`      spread of outcomes among all drafted players at the position
    * `cv_residual` spread *after* accounting for where they were drafted --
                    i.e. how much surprise is left once you know the market's
                    opinion. This is the one that belongs in a risk model,
                    because draft position is information you already have.
    """
    pool = _pool(store, rules, seasons)
    if pool.empty:
        return pd.DataFrame()

    rows = []
    for pos in SKILL:
        sub = pool[pool["position"] == pos]
        # Only players drafted early enough to be genuine starters; deep bench
        # fliers are all near zero and would understate real starter risk.
        starters = sub[sub["overall"] <= sub["overall"].quantile(0.6)]
        if len(starters) < 12:
            starters = sub
        if starters.empty:
            continue

        mean = starters["points"].mean()
        cv_raw = starters["points"].std() / mean if mean > 0 else np.nan

        cv_res = np.nan
        valid = starters.dropna(subset=["adp"])
        if len(valid) >= 12:
            # Regress points on log(adp): value decays roughly logarithmically
            # in draft position, and the residual is the unexplained part.
            x = np.log(valid["adp"].astype(float).clip(lower=1))
            y = valid["points"].astype(float)
            slope, intercept = np.polyfit(x, y, 1)
            resid = y - (slope * x + intercept)
            if mean > 0:
                cv_res = resid.std() / mean

        rows.append(
            {
                "position": pos,
                "n": len(starters),
                "mean_points": round(mean, 1),
                "sd_points": round(starters["points"].std(), 1),
                "cv_raw": round(cv_raw, 3) if pd.notna(cv_raw) else None,
                "cv_residual": round(cv_res, 3) if pd.notna(cv_res) else None,
            }
        )
    return pd.DataFrame(rows)


# --- 3. where replacement level actually sits -------------------------------
def empirical_replacement(
    store: HistoryStore, rules: ScoringRules, seasons: list[int], teams: int = 12
) -> pd.DataFrame:
    """The Nth-best actual finisher at each position, averaged over seasons.

    The model computes replacement level from roster shape (starters x teams).
    This checks that assumption against what actually happened.
    """
    rows = []
    for yr in seasons:
        scored = store.scored_season(yr, rules)
        if scored.empty:
            continue
        for pos, starters in (("QB", 1), ("RB", 2.45), ("WR", 2.45), ("TE", 1.1)):
            rank = int(round(teams * starters))
            pool = (
                scored[scored["position"] == pos]
                .sort_values("points", ascending=False)["points"]
                .tolist()
            )
            if len(pool) >= rank:
                rows.append(
                    {"season": yr, "position": pos, "rank": rank, "points": pool[rank - 1]}
                )
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    return (
        df.groupby("position")
        .agg(replacement_points=("points", "mean"), rank=("rank", "first"), seasons=("season", "size"))
        .reset_index()
        .round(1)
    )


# --- 4. how far managers stray from consensus -------------------------------
def reach_model(
    store: HistoryStore,
    rules: ScoringRules,
    seasons: list[int],
    current_names: dict[int, str] | None = None,
) -> tuple[pd.DataFrame, dict]:
    """Fit how much this league's drafts deviate from consensus ADP.

    Returns (per-manager profile, fitted noise model).

    Note on the level: this is a keeper league, so roughly a dozen of the best
    players are off the board before pick 1 while the consensus ADP is drawn
    from redraft leagues where they aren't. Everyone therefore looks like they
    "got value" on average. That offset is an artifact -- the meaningful signals
    are the *differences between managers* and the *spread*, which is what the
    noise model consumes.

    The simulator currently uses `noise = 1.5 + 0.12 * pick`, which was
    reasoned rather than measured. Here we measure the actual standard
    deviation of (consensus ADP - actual pick) as a function of pick number and
    fit the same linear shape to it, so the survival probabilities the draft
    engine reports are calibrated to how these twelve people really behave.
    """
    pool = _pool(store, rules, seasons).dropna(subset=["adp", "reach"])
    if pool.empty:
        return pd.DataFrame(), {}

    pool = pool.copy()
    pool["reach"] = pool["reach"].astype(float)

    # reach = adp - overall, so a POSITIVE mean means this manager habitually
    # takes players earlier than consensus; negative means they let value come.
    #
    # Group by team_id, not team name: managers rename their team most years,
    # so grouping by name shatters one person into several aliases with a dozen
    # picks each. The id is stable across seasons.
    per_team = (
        pool.groupby("team_id")
        .agg(
            picks=("reach", "size"),
            mean_reach=("reach", "mean"),
            sd_reach=("reach", "std"),
        )
        .reset_index()
        .sort_values("mean_reach")
        .round(2)
    )
    if current_names:
        per_team["team"] = per_team["team_id"].map(current_names)
    else:
        latest = (
            pool.sort_values("season")
            .drop_duplicates("team_id", keep="last")
            .set_index("team_id")["team"]
        )
        per_team["team"] = per_team["team_id"].map(latest)
    per_team["team"] = per_team["team"].fillna(
        per_team["team_id"].map(lambda i: f"team {i}")
    )

    # Noise as a function of pick number, in buckets.
    pool["bucket"] = (pool["overall"] // 12) * 12 + 6
    buckets = (
        pool.groupby("bucket")
        .agg(sd=("reach", "std"), n=("reach", "size"))
        .reset_index()
    )
    buckets = buckets[buckets["n"] >= 8].dropna(subset=["sd"])

    model: dict = {
        "buckets": buckets.round(2).to_dict("records"),
        "n_picks": int(len(pool)),
        "seasons": list(seasons),
    }
    if buckets.empty:
        return per_team, model

    # Consensus ADP only covers roughly the top 250 players, so past ~pick 130
    # the only picks that HAVE an ADP are ones that fell a long way -- a
    # selection effect that inflates the measured spread. Fit and interpolate
    # on the reliable range and hold the last value flat beyond it, rather than
    # letting thin, biased late buckets bend the whole curve.
    reliable = buckets[(buckets["bucket"] <= RELIABLE_MAX_PICK) & (buckets["n"] >= 15)]
    if len(reliable) < 3:
        reliable = buckets

    model["curve"] = [
        [int(r["bucket"]), round(float(r["sd"]), 2)] for _, r in reliable.iterrows()
    ]
    model["reliable_max_pick"] = int(reliable["bucket"].max())

    slope, intercept = np.polyfit(reliable["bucket"], reliable["sd"], 1)
    model.update(
        {
            "intercept": round(float(intercept), 3),
            "slope": round(float(slope), 4),
            "formula": f"noise(pick) = {intercept:.2f} + {slope:.4f} * pick",
            "fit_range": f"picks 1-{model['reliable_max_pick']}",
        }
    )
    return per_team, model


# --- 5. what each manager actually does -------------------------------------
def manager_profiles(
    store: HistoryStore,
    rules: ScoringRules,
    seasons: list[int],
    current_names: dict[int, str] | None = None,
) -> pd.DataFrame:
    """Per-manager drafting behaviour, measured rather than guessed.

    The useful columns are the positional timing ones: `first_QB` is the median
    round in which this manager takes their first quarterback. Those are what
    let you predict a run -- if six of twelve teams historically have their RB2
    by round 4, running back scarcity at your pick is worse than ADP implies.

    Tracked by team id: managers rename their teams most seasons.
    """
    pool = _pool(store, rules, seasons)
    if pool.empty:
        return pd.DataFrame()

    rows = []
    for team_id, sub in pool.groupby("team_id"):
        row: dict = {"team_id": team_id, "seasons": sub["season"].nunique(), "picks": len(sub)}

        # Median round of each manager's FIRST pick at a position, per season.
        for pos in SKILL:
            firsts = (
                sub[sub["position"] == pos]
                .sort_values("overall")
                .groupby("season")["round"]
                .min()
            )
            row[f"first_{pos}"] = float(firsts.median()) if len(firsts) else np.nan
            row[f"n_{pos}"] = len(sub[sub["position"] == pos]) / max(row["seasons"], 1)

        early = sub[sub["round"] <= 5]
        for pos in SKILL:
            share = (early["position"] == pos).mean() if len(early) else np.nan
            row[f"early_{pos}_share"] = float(share) if pd.notna(share) else np.nan

        valid = sub.dropna(subset=["reach"])
        row["mean_reach"] = float(valid["reach"].mean()) if len(valid) else np.nan
        row["sd_reach"] = float(valid["reach"].std()) if len(valid) else np.nan
        rows.append(row)

    df = pd.DataFrame(rows)
    if current_names:
        df["team"] = df["team_id"].map(current_names)
    else:
        latest = (
            pool.sort_values("season")
            .drop_duplicates("team_id", keep="last")
            .set_index("team_id")["team"]
        )
        df["team"] = df["team_id"].map(latest)
    df["team"] = df["team"].fillna(df["team_id"].map(lambda i: f"team {i}"))
    return df.sort_values("team").reset_index(drop=True)


def positional_run_profile(
    store: HistoryStore, rules: ScoringRules, seasons: list[int]
) -> pd.DataFrame:
    """How fast each position comes off the board, league-wide.

    Cumulative share of each position's top-36 drafted by round. This is the
    scarcity clock: it says when waiting stops being an option.
    """
    pool = _pool(store, rules, seasons)
    if pool.empty:
        return pd.DataFrame()

    rows = []
    for pos in SKILL:
        sub = pool[pool["position"] == pos]
        if sub.empty:
            continue
        per_season = sub.groupby(["season", "round"]).size().reset_index(name="n")
        avg = per_season.groupby("round")["n"].mean().sort_index()
        cum = avg.cumsum()
        total = cum.iloc[-1] if len(cum) else 1.0
        for rnd, taken in cum.items():
            rows.append(
                {
                    "position": pos,
                    "round": int(rnd),
                    "avg_taken_by_end": round(float(taken), 1),
                    "pct_of_all": round(float(taken / total), 3),
                }
            )
    return pd.DataFrame(rows)


# --- 6. hit rate by round ---------------------------------------------------
def hit_rate_by_round(
    store: HistoryStore, rules: ScoringRules, seasons: list[int], teams: int = 12
) -> pd.DataFrame:
    """How often a pick in round N returned startable production.

    "Startable" = finished within the number of players at that position that
    a 12-team league actually starts. This is the number that should govern how
    much upside to chase late: if round 12 hits 8% of the time, the late-round
    strategy is lottery tickets, not floor.
    """
    pool = _pool(store, rules, seasons)
    if pool.empty:
        return pd.DataFrame()

    starters_at = {"QB": 12, "RB": 30, "WR": 30, "TE": 13}
    flags = []
    for yr in seasons:
        scored = store.scored_season(yr, rules)
        if scored.empty:
            continue
        cutoff = {}
        for pos, n in starters_at.items():
            vals = (
                scored[scored["position"] == pos]
                .sort_values("points", ascending=False)["points"]
                .tolist()
            )
            cutoff[pos] = vals[n - 1] if len(vals) >= n else 0.0
        sub = pool[pool["season"] == yr].copy()
        sub["hit"] = sub.apply(
            lambda r: r["points"] >= cutoff.get(r["position"], 0.0), axis=1
        )
        flags.append(sub)

    if not flags:
        return pd.DataFrame()
    allf = pd.concat(flags, ignore_index=True)
    return (
        allf.groupby("round")
        .agg(hit_rate=("hit", "mean"), n=("hit", "size"), mean_points=("points", "mean"))
        .reset_index()
        .round(3)
    )
