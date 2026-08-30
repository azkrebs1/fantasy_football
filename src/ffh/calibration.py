"""Measured constants, loaded from config/calibration.yaml.

The model ships with reasoned priors for things like positional volatility and
how far managers stray from ADP. Those priors are guesses. `ffh research run`
measures them from this league's own history and writes them here; everything
downstream then prefers the measured value and falls back to the prior only
when the calibration file is absent or stale.

Keeping them in a separate generated file (rather than editing the source
constants) means the provenance of every number stays visible: the file records
which seasons it was fitted on and when.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from .config import CONFIG_DIR

log = logging.getLogger(__name__)

CALIBRATION_PATH = CONFIG_DIR / "calibration.yaml"

# Priors, used when nothing has been measured yet. These are the original
# hand-reasoned values; they are deliberately kept so the code still runs
# standalone and so the diff against measurement stays legible.
PRIOR_CV = {"QB": 0.22, "RB": 0.35, "WR": 0.32, "TE": 0.35, "K": 0.18, "D/ST": 0.25}
PRIOR_NOISE_INTERCEPT = 1.5
PRIOR_NOISE_SLOPE = 0.12


def isotonic(points: list[tuple[float, float]],
             weights: list[float] | None = None) -> list[tuple[float, float]]:
    """Nearest non-decreasing fit to (x, y) pairs -- pool adjacent violators.

    A survival calibration curve MUST be non-decreasing. It is fitted by
    binning simulated probabilities and taking the observed rate in each bin,
    and with only a few hundred historical picks spread over ten bins the
    middle bins carry n ~ 60 each. That is easily enough sampling noise to
    invert two neighbouring bins -- and the fitted curve really did invert:
    raw 0.14 mapped to 0.446 while raw 0.353 mapped to 0.284, so a player the
    simulation thought 2.5x more likely to survive was REPORTED as 16 points
    less likely to survive.

    That is not a cosmetic wiggle. `recommend()` walks down each position in
    value order accumulating `remaining * survival * marginal` to decide what
    it expects to still be there next turn, so an inverted survival ordering
    mis-ranks the alternatives and corrupts VONA -- and it does it in the
    0.15-0.35 band, which is exactly where "reach now or wait?" is a live
    question rather than an obvious one.

    Same family of bug as the `_risk_sign` cliff in `valuation`: a monotone
    relationship encoded in a way that let noise reverse its sign. Weighted by
    bin count so a 300-pick bin is not overruled by a 50-pick one.
    """
    if not points:
        return []
    pairs = sorted(points)
    w = list(weights) if weights else [1.0] * len(pairs)
    if len(w) != len(pairs):
        w = [1.0] * len(pairs)
    # Each block holds (sum of w*y, sum of w, how many original points).
    blocks: list[list[float]] = []
    for (_, y), wi in zip(pairs, w):
        wi = max(float(wi), 1e-9)
        blocks.append([y * wi, wi, 1])
        while len(blocks) > 1 and (
            blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]
        ):
            hi = blocks.pop()
            lo = blocks.pop()
            blocks.append([lo[0] + hi[0], lo[1] + hi[1], lo[2] + hi[2]])
    out: list[tuple[float, float]] = []
    i = 0
    for total, weight, count in blocks:
        level = max(0.0, min(1.0, total / weight))
        for _ in range(int(count)):
            out.append((pairs[i][0], level))
            i += 1
    return out


@dataclass
class Calibration:
    cv_by_position: dict[str, float] = field(default_factory=lambda: dict(PRIOR_CV))
    noise_curve: list[tuple[int, float]] = field(default_factory=list)
    noise_intercept: float = PRIOR_NOISE_INTERCEPT
    noise_slope: float = PRIOR_NOISE_SLOPE
    manager_reach: dict[str, float] = field(default_factory=dict)
    replacement_points: dict[str, float] = field(default_factory=dict)
    hit_rate_by_round: dict[int, float] = field(default_factory=dict)
    # team_id -> {name, first_round_by_pos, reach_bias, picks}
    manager_profiles: dict[str, dict] = field(default_factory=dict)
    # Fitted weights for the opponent model, chosen by held-out evaluation.
    opponent_tuning: dict = field(default_factory=dict)
    # (predicted, observed) pairs mapping raw simulated survival onto the rate
    # actually observed in past drafts.
    survival_calibration: list[tuple[float, float]] = field(default_factory=list)
    seasons: list[int] = field(default_factory=list)
    fitted_at: str | None = None
    source: str = "prior"

    @property
    def is_measured(self) -> bool:
        return self.source == "measured"

    def noise_at(self, pick: int) -> float:
        """Standard deviation, in picks, of deviation from consensus ADP.

        Interpolates the measured curve where it exists. Past the calibrated
        range the curve is held flat rather than extrapolated -- late-round
        drafting is genuinely chaotic, but the measured spread out there is
        inflated by which players happen to have a consensus ADP at all.
        """
        pick = max(1, int(pick))
        curve = self.noise_curve
        if not curve:
            return self.noise_intercept + self.noise_slope * pick

        if pick <= curve[0][0]:
            # Below the first bucket, fall back to the fitted line so round one
            # doesn't inherit the first bucket's midpoint value.
            return max(
                0.5, min(curve[0][1], self.noise_intercept + self.noise_slope * pick)
            )
        if pick >= curve[-1][0]:
            return curve[-1][1]

        for (x0, y0), (x1, y1) in zip(curve, curve[1:]):
            if x0 <= pick <= x1:
                t = (pick - x0) / (x1 - x0) if x1 != x0 else 0.0
                return y0 + t * (y1 - y0)
        return curve[-1][1]

    def cv(self, position: str) -> float:
        return self.cv_by_position.get(position, PRIOR_CV.get(position, 0.3))

    def calibrate_survival(self, p: float) -> float:
        """Map a raw simulated survival probability onto the observed rate.

        Even after fitting the noise scale, the simulation stays overconfident
        at the extremes -- it says 3% for players who historically survive
        about a third of the time. Since these probabilities are shown to the
        user and drive every VONA number, they are corrected against what
        actually happened rather than reported raw.

        Piecewise-linear through the fitted (predicted, observed) pairs, with
        the ends held flat. Identity when nothing has been fitted.
        """
        curve = self.survival_calibration
        if not curve:
            return max(0.0, min(1.0, p))
        p = max(0.0, min(1.0, p))
        if p <= curve[0][0]:
            return curve[0][1]
        if p >= curve[-1][0]:
            return curve[-1][1]
        for (x0, y0), (x1, y1) in zip(curve, curve[1:]):
            if x0 <= p <= x1:
                t = (p - x0) / (x1 - x0) if x1 != x0 else 0.0
                return max(0.0, min(1.0, y0 + t * (y1 - y0)))
        return p

    def describe(self) -> str:
        if not self.is_measured:
            return "calibration: priors (run `ffh research run` to measure)"
        return (
            f"calibration: measured on {self.seasons} at {self.fitted_at} | "
            f"cv={ {k: round(v, 2) for k, v in self.cv_by_position.items()} }"
        )


def _to_dict(raw: Any, key: str, cast=float) -> dict:
    section = (raw or {}).get(key) or {}
    out = {}
    for k, v in section.items():
        try:
            out[k] = cast(v)
        except (TypeError, ValueError):
            continue
    return out


@lru_cache(maxsize=1)
def load_calibration(path: str | Path | None = None) -> Calibration:
    p = Path(path) if path else CALIBRATION_PATH
    if not p.exists():
        return Calibration()

    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        log.warning("calibration.yaml is unreadable (%s); using priors", exc)
        return Calibration()

    cal = Calibration(source="measured")
    cal.cv_by_position = {**PRIOR_CV, **_to_dict(raw, "cv_by_position")}

    noise = raw.get("noise") or {}
    cal.noise_intercept = float(noise.get("intercept", PRIOR_NOISE_INTERCEPT))
    cal.noise_slope = float(noise.get("slope", PRIOR_NOISE_SLOPE))
    cal.noise_curve = [
        (int(x), float(y)) for x, y in (noise.get("curve") or []) if y is not None
    ]
    cal.noise_curve.sort()

    cal.manager_reach = _to_dict(raw, "manager_reach")
    cal.replacement_points = _to_dict(raw, "replacement_points")
    cal.hit_rate_by_round = {
        int(k): float(v) for k, v in (raw.get("hit_rate_by_round") or {}).items()
    }
    cal.manager_profiles = {
        str(k): v for k, v in (raw.get("manager_profiles") or {}).items()
        if isinstance(v, dict)
    }
    cal.opponent_tuning = raw.get("opponent_tuning") or {}
    # Enforced on read as well as on write. `ffh research run` now fits this
    # monotonically, but a calibration.yaml generated before that fix (or hand
    # -edited, which it should never be) would otherwise silently reintroduce
    # the inversion. Cheap, and it makes the invariant true of every curve the
    # engine can ever see rather than only of freshly fitted ones.
    cal.survival_calibration = isotonic(
        sorted(
            (float(x), float(y))
            for x, y in (raw.get("survival_calibration") or [])
            if x is not None and y is not None
        )
    )
    cal.seasons = [int(s) for s in (raw.get("seasons") or [])]
    cal.fitted_at = raw.get("fitted_at")
    return cal


def reload_calibration() -> Calibration:
    load_calibration.cache_clear()
    return load_calibration()


def write_calibration(
    cv_by_position: dict[str, float],
    noise: dict,
    manager_reach: dict[str, float],
    replacement_points: dict[str, float],
    hit_rate_by_round: dict[int, float],
    seasons: list[int],
    manager_profiles: dict | None = None,
    opponent_tuning: dict | None = None,
    survival_calibration: list | None = None,
    path: Path | None = None,
) -> Path:
    p = path or CALIBRATION_PATH
    payload = {
        "_comment": (
            "GENERATED by `ffh research run` -- do not hand-edit; rerun instead. "
            "Every number here was measured from this league's own draft history "
            "joined to actual production, scored under the league's real rules."
        ),
        "fitted_at": dt.datetime.now().isoformat(timespec="seconds"),
        "seasons": sorted(seasons),
        "cv_by_position": {k: round(float(v), 3) for k, v in cv_by_position.items()},
        "noise": noise,
        "manager_reach": {k: round(float(v), 2) for k, v in manager_reach.items()},
        "replacement_points": {
            k: round(float(v), 1) for k, v in replacement_points.items()
        },
        "hit_rate_by_round": {int(k): round(float(v), 3) for k, v in hit_rate_by_round.items()},
        "manager_profiles": manager_profiles or {},
        "opponent_tuning": opponent_tuning or {},
        "survival_calibration": survival_calibration or [],
    }
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    reload_calibration()
    return p
