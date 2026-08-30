"""Is the survival probability the draft engine reports actually correct?

This is the quantity that drives every recommendation. When the engine says
"only 18% likely to last until pick 41", that number should be right: of all
the players it calls 18%, about 18% should survive.

Predicting *which* player a given manager takes is close to hopeless and mostly
irrelevant. What matters is the aggregate: how many, and which kinds, of players
disappear before our next turn. A model can be poor at the former and well
calibrated on the latter, so that is what we measure here.

Method
------
Replay each past draft. At each of our picks, simulate the opponents' picks
forward to our next turn many times, producing a survival probability for every
available player. Then check against what actually happened.

Scored with the Brier score (mean squared error of the probability), decomposed
into reliability and resolution, plus a calibration table. Brier alone can be
gamed by always predicting the base rate, so the calibration table -- do the
players we call 20% actually survive 20% of the time? -- is the honest view.
"""

from __future__ import annotations

import logging
import random
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..draft.opponents import OpponentModel
from ..models import Player
from ..scoring import ScoringRules
from .opponent_eval import historical_players
from .store import HistoryStore
from .studies import SKILL

log = logging.getLogger(__name__)


@dataclass
class SurvivalEval:
    label: str
    n: int
    brier: float
    base_rate: float
    baseline_brier: float          # always predicting the base rate
    calibration: pd.DataFrame

    @property
    def skill(self) -> float:
        """Brier skill score vs. always predicting the base rate.

        Positive means the model beats a constant guess; 0 means it adds
        nothing; negative means it is actively worse.
        """
        if self.baseline_brier <= 0:
            return 0.0
        return 1.0 - self.brier / self.baseline_brier

    def row(self) -> dict:
        return {
            "model": self.label,
            "n": self.n,
            "brier": round(self.brier, 4),
            "baseline": round(self.baseline_brier, 4),
            "skill": round(self.skill, 4),
            "base_rate": round(self.base_rate, 3),
        }


def _simulate_survival(
    model: OpponentModel,
    available: list[Player],
    team_order: list[int],
    start_pick: int,
    round_of: dict[int, int],
    rounds_total: int,
    board_rank: dict[int, int],
    n_sims: int,
    seed: int,
    seed_rosters: dict[int, dict[str, int]] | None = None,
    team_blind: bool = False,
    calibrate=None,
) -> dict[int, float]:
    """P(each player survives the intervening picks), by Monte Carlo.

    `seed_rosters` starts each team's positional counts from what they had
    ALREADY drafted, rather than from empty. `team_blind` throws the owner
    away entirely. Both exist so the shipped engine can be measured against
    the information it actually has -- see `compare_information`.

    `calibrate` optionally maps the raw simulated rate through the survival
    calibration curve, which is what `engine.simulate_availability` reports.
    Left off by default: the curve is fitted FROM these raw numbers, so
    applying it here and scoring on the same seasons is circular.
    """
    if not team_order:
        return {p.id: 1.0 for p in available}

    survived: dict[int, int] = {p.id: 0 for p in available}
    for s in range(n_sims):
        rng = random.Random(seed + s)
        pool = list(available)
        counts: dict[object, dict[str, int]] = {}
        gone: set[int] = set()

        for offset, team_id in enumerate(team_order):
            overall = start_pick + offset
            key = f"slot{offset}" if team_blind else team_id
            start = {} if team_blind else dict((seed_rosters or {}).get(team_id, {}))
            pick = model.choose(
                sorted(pool, key=lambda p: (p.average_draft_position or 9999)),
                None if team_blind else team_id,
                overall,
                round_of.get(overall, 1),
                rounds_total,
                counts.setdefault(key, start),
                board_rank,
                rng,
            )
            if pick is None:
                break
            gone.add(pick.id)
            counts[key][pick.position] = counts[key].get(pick.position, 0) + 1
            pool = [p for p in pool if p.id != pick.id]

        for p in available:
            if p.id not in gone:
                survived[p.id] += 1

    return {pid: n / n_sims for pid, n in survived.items()}


def evaluate_survival(
    model: OpponentModel,
    store: HistoryStore,
    rules: ScoringRules,
    seasons: list[int],
    our_team_id: int,
    label: str,
    n_sims: int = 60,
    pool_size: int = 60,
    seed: int = 11,
    seed_rosters: bool = True,
    team_blind: bool = False,
) -> SurvivalEval:
    preds: list[float] = []
    actuals: list[int] = []

    for season in seasons:
        picks = store.draft_picks(season).sort_values("overall")
        if picks.empty:
            continue
        players = historical_players(store, rules, season)
        if not players:
            continue

        ordered = sorted(
            players.values(), key=lambda p: p.average_draft_position or 9999
        )
        board_rank = {p.id: i + 1 for i, p in enumerate(ordered)}
        round_of = dict(zip(picks["overall"], picks["round"]))
        rounds_total = int(picks["round"].max() or 17)

        rows = picks.to_dict("records")
        our_indices = [i for i, r in enumerate(rows) if int(r["team_id"]) == our_team_id]

        # Keepers are off the board from pick 1, even though their pick row
        # appears in the round they cost. Leaving them in the pool inflates
        # measured survival for exactly the top-of-board players the engine
        # cares most about.
        taken: set[int] = {int(r["espn_id"]) for r in rows if r.get("keeper")}
        # What each team already holds, by position, as the draft replays.
        # This is information a live draft always has and the shipped engine
        # was throwing away; `seed_rosters=False` reproduces the old behaviour.
        held: dict[int, dict[str, int]] = {}
        for idx, row in enumerate(rows):
            # Before processing this pick, if it's ours, make a prediction.
            if int(row["team_id"]) == our_team_id:
                nxt = next((j for j in our_indices if j > idx), None)
                if nxt is not None:
                    between = rows[idx + 1 : nxt]
                    if between:
                        pool = [
                            p
                            for pid, p in players.items()
                            if pid not in taken and p.position in SKILL
                        ]
                        pool.sort(key=lambda p: (p.average_draft_position or 9999))
                        pool = pool[:pool_size]
                        if pool:
                            probs = _simulate_survival(
                                model,
                                pool,
                                [int(r["team_id"]) for r in between],
                                int(between[0]["overall"]),
                                round_of,
                                rounds_total,
                                board_rank,
                                n_sims,
                                seed,
                                seed_rosters=held if seed_rosters else None,
                                team_blind=team_blind,
                            )
                            gone_between = {int(r["espn_id"]) for r in between}
                            for p in pool:
                                preds.append(probs.get(p.id, 1.0))
                                actuals.append(0 if p.id in gone_between else 1)
            taken.add(int(row["espn_id"]))
            picked = players.get(int(row["espn_id"]))
            if picked is not None:
                counts = held.setdefault(int(row["team_id"]), {})
                counts[picked.position] = counts.get(picked.position, 0) + 1

    if not preds:
        return SurvivalEval(label, 0, float("nan"), 0.0, float("nan"), pd.DataFrame())

    pred = np.array(preds)
    act = np.array(actuals, dtype=float)
    brier = float(((pred - act) ** 2).mean())
    base = float(act.mean())
    baseline = float(((base - act) ** 2).mean())

    bins = np.linspace(0, 1, 11)
    idx = np.clip(np.digitize(pred, bins) - 1, 0, 9)
    cal_rows = []
    for b in range(10):
        mask = idx == b
        if mask.sum() < 10:
            continue
        cal_rows.append(
            {
                "predicted": round(float(pred[mask].mean()), 3),
                "actual": round(float(act[mask].mean()), 3),
                "n": int(mask.sum()),
            }
        )

    return SurvivalEval(
        label=label,
        n=len(pred),
        brier=brier,
        base_rate=base,
        baseline_brier=baseline,
        calibration=pd.DataFrame(cal_rows),
    )


def empirical_survival_curve(
    store: HistoryStore,
    rules: ScoringRules,
    seasons: list[int],
    gaps: tuple[int, ...] = (6, 12, 18),
    ranks: tuple[int, ...] = (1, 2, 3, 5, 8, 12, 16, 20),
) -> pd.DataFrame:
    """Observed P(survive N picks) by a player's rank among available.

    Keepers are removed from the pool at the *start* of the draft. They appear
    in the pick log at the round they cost their owner, but they were never
    actually draftable -- leaving them in makes the best available player look
    like he survives half the time, which is nonsense and was hiding the real
    shape of this curve.
    """
    from collections import defaultdict

    counts: dict[tuple[int, int], list[int]] = defaultdict(lambda: [0, 0])
    for season in seasons:
        picks = store.draft_picks(season).sort_values("overall")
        players = historical_players(store, rules, season)
        if picks.empty or not players:
            continue
        rows = picks.to_dict("records")
        taken = {int(r["espn_id"]) for r in rows if r.get("keeper")}

        for i, row in enumerate(rows):
            pool = [
                p
                for pid, p in players.items()
                if pid not in taken and p.position in SKILL
            ]
            pool.sort(key=lambda p: (p.average_draft_position or 9999))
            for gap in gaps:
                future = {int(r["espn_id"]) for r in rows[i : i + gap]}
                for k, p in enumerate(pool[: max(ranks)], 1):
                    if k not in ranks:
                        continue
                    counts[(gap, k)][1] += 1
                    if p.id not in future:
                        counts[(gap, k)][0] += 1
            taken.add(int(row["espn_id"]))

    return pd.DataFrame(
        [
            {"gap": g, "rank": k, "survived": v[0], "n": v[1], "rate": v[0] / v[1]}
            for (g, k), v in sorted(counts.items())
            if v[1]
        ]
    )


def simulated_survival_curve(
    model: OpponentModel,
    store: HistoryStore,
    rules: ScoringRules,
    seasons: list[int],
    gaps: tuple[int, ...] = (6, 12, 18),
    ranks: tuple[int, ...] = (1, 2, 3, 5, 8, 12, 16, 20),
    n_sims: int = 30,
    sample_every: int = 6,
    seed: int = 5,
) -> pd.DataFrame:
    """The same curve, but produced by the simulator, for comparison."""
    from collections import defaultdict

    acc: dict[tuple[int, int], list[float]] = defaultdict(list)
    for season in seasons:
        picks = store.draft_picks(season).sort_values("overall")
        players = historical_players(store, rules, season)
        if picks.empty or not players:
            continue
        rows = picks.to_dict("records")
        ordered = sorted(
            players.values(), key=lambda p: p.average_draft_position or 9999
        )
        board_rank = {p.id: i + 1 for i, p in enumerate(ordered)}
        round_of = dict(zip(picks["overall"], picks["round"]))
        rounds_total = int(picks["round"].max() or 17)
        taken = {int(r["espn_id"]) for r in rows if r.get("keeper")}

        for i, row in enumerate(rows):
            if i % sample_every == 0:
                pool = [
                    p
                    for pid, p in players.items()
                    if pid not in taken and p.position in SKILL
                ]
                pool.sort(key=lambda p: (p.average_draft_position or 9999))
                pool = pool[:60]
                for gap in gaps:
                    between = rows[i : i + gap]
                    if not between or not pool:
                        continue
                    probs = _simulate_survival(
                        model,
                        pool,
                        [int(r["team_id"]) for r in between],
                        int(between[0]["overall"]),
                        round_of,
                        rounds_total,
                        board_rank,
                        n_sims,
                        seed,
                    )
                    for k, p in enumerate(pool[: max(ranks)], 1):
                        if k in ranks:
                            acc[(gap, k)].append(probs.get(p.id, 1.0))
            taken.add(int(row["espn_id"]))

    return pd.DataFrame(
        [
            {"gap": g, "rank": k, "rate": float(np.mean(v)), "n": len(v)}
            for (g, k), v in sorted(acc.items())
            if v
        ]
    )


def fit_noise_scale(
    store: HistoryStore,
    rules: ScoringRules,
    seasons: list[int],
    candidates: tuple[float, ...] = (1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0),
    n_sims: int = 25,
) -> tuple[float, pd.DataFrame]:
    """Pick the noise multiplier whose simulated survival matches reality.

    This is the calibration that matters most: survival probability is what
    every draft recommendation is built on, so it should be fitted directly
    against observed survival rather than inherited from a proxy statistic.
    """
    from ..calibration import load_calibration

    from .opponent_eval import fit_profiles

    cal = load_calibration()
    profiles = fit_profiles(store, rules, seasons)
    target = empirical_survival_curve(store, rules, seasons)
    if target.empty:
        return 1.0, pd.DataFrame()

    rows = []
    best, best_err = 1.0, float("inf")
    for scale in candidates:
        model = OpponentModel(
            calibration=cal,
            profiles=profiles,
            use_profiles=True,
            positional_weight=6.0,
            noise_scale=scale,
        )
        sim = simulated_survival_curve(
            model, store, rules, seasons, n_sims=n_sims
        )
        if sim.empty:
            continue
        merged = target.merge(sim, on=["gap", "rank"], suffixes=("_actual", "_sim"))
        err = float(np.sqrt(((merged["rate_actual"] - merged["rate_sim"]) ** 2).mean()))
        rows.append({"noise_scale": scale, "rmse": round(err, 4)})
        if err < best_err:
            best, best_err = scale, err

    return best, pd.DataFrame(rows)


def compare_models(
    store: HistoryStore,
    rules: ScoringRules,
    seasons: list[int],
    our_team_id: int,
    n_sims: int = 60,
) -> tuple[pd.DataFrame, dict[str, SurvivalEval]]:
    from ..calibration import load_calibration

    from .opponent_eval import fit_profiles

    cal = load_calibration()
    profiles = fit_profiles(store, rules, seasons)

    variants = {
        "generic (ADP only)": OpponentModel(
            calibration=cal, profiles={}, use_profiles=False
        ),
        "calibrated (pos=6)": OpponentModel(
            calibration=cal, profiles=profiles, use_profiles=True, positional_weight=6.0
        ),
        "calibrated (pos=12)": OpponentModel(
            calibration=cal, profiles=profiles, use_profiles=True, positional_weight=12.0
        ),
    }

    results: dict[str, SurvivalEval] = {}
    rows = []
    for label, model in variants.items():
        res = evaluate_survival(
            model, store, rules, seasons, our_team_id, label, n_sims=n_sims
        )
        results[label] = res
        rows.append(res.row())
    return pd.DataFrame(rows), results
