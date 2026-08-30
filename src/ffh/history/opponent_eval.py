"""Does the calibrated opponent model actually predict this league's picks?

Replays real drafts pick by pick. At each pick we hand the model the players
who were genuinely still available and ask it to rank them; then we record
where the player who was *actually* taken landed in that ranking.

Two models are compared:

* **generic**    -- ADP plus measured noise. What every draft simulator does.
* **calibrated** -- adds each manager's measured positional timing and reach.

If calibrated doesn't beat generic here, it's extra complexity buying nothing
and should be turned off. Reporting that honestly is the point of the module.

Metric notes: mean rank is dominated by the occasional wild pick, so median
rank and top-5 accuracy carry more signal. All three are reported.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..draft.opponents import ManagerProfile, OpponentModel
from ..models import Player
from ..scoring import ScoringRules
from .store import HistoryStore, normalize_name
from .studies import SKILL

log = logging.getLogger(__name__)


@dataclass
class EvalResult:
    label: str
    picks: int
    mean_rank: float
    median_rank: float
    top1: float
    top5: float
    top10: float

    def row(self) -> dict:
        return {
            "model": self.label,
            "picks": self.picks,
            "mean_rank": round(self.mean_rank, 2),
            "median_rank": round(self.median_rank, 1),
            "top1": round(self.top1, 3),
            "top5": round(self.top5, 3),
            "top10": round(self.top10, 3),
        }


def historical_players(
    store: HistoryStore, rules: ScoringRules, season: int
) -> dict[int, Player]:
    """Player objects for one past season, carrying that season's consensus ADP.

    Reusing the real `Player` type means the evaluation exercises exactly the
    same `pick_key` code the simulator uses, rather than a reimplementation
    that could quietly drift from it.
    """
    scored = store.scored_season(season, rules)
    adp = store.adp(season)
    if scored.empty:
        return {}

    adp_by_norm = {}
    if not adp.empty:
        adp_by_norm = dict(zip(adp["norm"], adp["adp"]))

    out: dict[int, Player] = {}
    for _, r in scored.iterrows():
        pid = int(r["espn_id"])
        name = str(r["name"]) if pd.notna(r["name"]) else f"player-{pid}"
        out[pid] = Player(
            id=pid,
            name=name,
            position=str(r["position"]) if pd.notna(r["position"]) else "UNKNOWN",
            pro_team="",
            average_draft_position=adp_by_norm.get(normalize_name(name)),
            blended_points=float(r["points"]),
        )
    return out


def evaluate_model(
    model: OpponentModel,
    store: HistoryStore,
    rules: ScoringRules,
    seasons: list[int],
    label: str,
    exclude_team: int | None = None,
) -> EvalResult:
    """Replay drafts and score the model on where real picks ranked.

    `exclude_team` drops our own picks, so we're measuring how well we predict
    *opponents* -- which is what the simulator actually needs.
    """
    ranks: list[int] = []

    for season in seasons:
        picks = store.draft_picks(season)
        if picks.empty:
            continue
        players = historical_players(store, rules, season)
        if not players:
            continue

        # Board rank fallback for players with no consensus ADP.
        ordered = sorted(
            players.values(), key=lambda p: p.average_draft_position or 9999
        )
        board_rank = {p.id: i + 1 for i, p in enumerate(ordered)}

        available = dict(players)
        rounds_total = int(picks["round"].max() or 17)
        teams = picks["team_id"].nunique() or 12

        for _, pick in picks.sort_values("overall").iterrows():
            pid = int(pick["espn_id"])
            team_id = int(pick["team_id"])
            overall = int(pick["overall"])
            round_no = int(pick["round"])

            actual = available.get(pid)
            if actual is None or actual.position not in SKILL:
                available.pop(pid, None)
                continue

            if exclude_team is None or team_id != exclude_team:
                pool = [p for p in available.values() if p.position in SKILL]
                # Only the plausible top of the board; ranking 400 players
                # measures nothing useful and costs a lot.
                pool.sort(key=lambda p: (p.average_draft_position or 9999))
                pool = pool[:80]
                if actual not in pool:
                    pool.append(actual)

                ranked = model.rank(pool, team_id, overall, round_no, board_rank)
                position = next(
                    (i for i, p in enumerate(ranked) if p.id == pid), len(ranked)
                )
                ranks.append(position + 1)

            available.pop(pid, None)

    if not ranks:
        return EvalResult(label, 0, float("nan"), float("nan"), 0.0, 0.0, 0.0)

    arr = np.array(ranks, dtype=float)
    return EvalResult(
        label=label,
        picks=len(ranks),
        mean_rank=float(arr.mean()),
        median_rank=float(np.median(arr)),
        top1=float((arr <= 1).mean()),
        top5=float((arr <= 5).mean()),
        top10=float((arr <= 10).mean()),
    )


def fit_profiles(
    store: HistoryStore, rules: ScoringRules, seasons: list[int]
) -> dict[int, ManagerProfile]:
    """Turn measured manager tendencies into profiles the model can use."""
    from .studies import manager_profiles as measure

    df = measure(store, rules, seasons)
    if df.empty:
        return {}

    league_reach = df["mean_reach"].mean()
    out: dict[int, ManagerProfile] = {}
    for _, r in df.iterrows():
        first = {}
        for pos in SKILL:
            v = r.get(f"first_{pos}")
            if pd.notna(v):
                first[pos] = float(v)
        out[int(r["team_id"])] = ManagerProfile(
            team_id=int(r["team_id"]),
            name=str(r.get("team") or ""),
            first_round_by_pos=first,
            # Centre on the league: the absolute level is an artifact of
            # measuring a keeper league against redraft ADP.
            reach_bias=float(r["mean_reach"] - league_reach)
            if pd.notna(r["mean_reach"])
            else 0.0,
            picks_observed=int(r["picks"]),
        )
    return out


def tune_and_evaluate(
    store: HistoryStore,
    rules: ScoringRules,
    seasons: list[int],
    exclude_team: int | None = None,
) -> tuple[pd.DataFrame, dict, dict]:
    """Sweep the opponent-model weights and compare against generic ADP.

    Returns (comparison table, best tuning, profiles as a serialisable dict).
    """
    from ..calibration import load_calibration

    cal = load_calibration()
    profiles = fit_profiles(store, rules, seasons)

    results: list[dict] = []

    generic = OpponentModel(calibration=cal, profiles={}, use_profiles=False)
    base = evaluate_model(generic, store, rules, seasons, "generic (ADP only)", exclude_team)
    results.append(base.row())

    # `positional_weight` is the only knob `rank` responds to. A manager's
    # measured reach is folded into `pick_key` at a fixed weight rather than
    # exposed as a separate multiplier, and `noise_scale` is switched off
    # inside `rank` by design (evaluation must be deterministic), so sweeping
    # either here would just re-measure the same model under different labels.
    # This used to sweep a `reach_weight` that `OpponentModel` no longer
    # accepts, which made the whole function raise TypeError on first call.
    best_score, best_tuning = -1.0, {"positional_weight": 0.0}
    for pw in (0.0, 3.0, 6.0, 10.0, 15.0, 20.0):
        if pw == 0.0:
            continue  # that's the generic model, already measured
        model = OpponentModel(
            calibration=cal,
            profiles=profiles,
            use_profiles=True,
            positional_weight=pw,
        )
        res = evaluate_model(
            model, store, rules, seasons, f"pos={pw:g}", exclude_team
        )
        results.append(res.row())
        # Optimise top-5: predicting the exact pick is mostly luck, but
        # "in the small set they're choosing from" is what the simulator
        # needs to get right.
        if res.top5 > best_score:
            best_score, best_tuning = res.top5, {"positional_weight": pw}

    table = pd.DataFrame(results)
    improvement = best_score - base.top5
    best_tuning["top5"] = round(best_score, 4)
    best_tuning["generic_top5"] = round(base.top5, 4)
    best_tuning["improvement"] = round(improvement, 4)
    # If the calibrated model isn't actually better, say so and neutralise it.
    best_tuning["use_profiles"] = bool(improvement > 0.005)

    serialisable = {
        str(tid): {
            "name": p.name,
            "first_round_by_pos": {k: round(v, 2) for k, v in p.first_round_by_pos.items()},
            "reach_bias": round(p.reach_bias, 2),
            "picks": p.picks_observed,
        }
        for tid, p in profiles.items()
    }
    return table, best_tuning, serialisable
