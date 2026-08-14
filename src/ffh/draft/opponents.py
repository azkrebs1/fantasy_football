"""How the other eleven managers pick.

The generic model -- "everyone drafts near ADP with Gaussian noise" -- is what
every draft simulator uses, and it is wrong in a specific, exploitable way: it
assumes the field is positionally neutral. This league is not. Its own history
shows receivers exhausted a round before running backs, quarterbacks going
around round 6, and individual managers who reliably take a tight end early or
let value fall to them.

This module fits an opponent from that history and scores candidates as::

    key = adp + noise + reach_bias + positional_pressure

Lower key = picked sooner. Every term is measured; nothing is hand-tuned.

The model is validated in `history/opponent_eval.py` by replaying real drafts
and asking where the actually-picked player ranked in the model's ordering. If
the calibrated model doesn't beat generic ADP on that, it isn't worth its
complexity and the code says so.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..calibration import Calibration, load_calibration
from ..models import Player

SKILL = ("QB", "RB", "WR", "TE")

# Roster sanity: nobody takes a fourth quarterback.
POSITION_LIMITS = {"QB": 2, "RB": 7, "WR": 7, "TE": 2, "K": 1, "D/ST": 1}

# Kickers and defenses are streamed. Before this round, opponents essentially
# never take one -- confirmed by five seasons of this league's drafts.
STREAM_POSITIONS = ("K", "D/ST")
STREAM_ROUNDS_FROM_END = 3


@dataclass
class ManagerProfile:
    """One manager's measured drafting habits."""

    team_id: int
    name: str = ""
    # Median round in which they take their first player at each position.
    first_round_by_pos: dict[str, float] = field(default_factory=dict)
    # Consensus ADP minus actual pick, centred on the league. Positive means
    # they habitually reach; negative means they let value come.
    reach_bias: float = 0.0
    picks_observed: int = 0

    @property
    def is_reliable(self) -> bool:
        return self.picks_observed >= 30


@dataclass
class OpponentModel:
    """Scores how attractive each available player is to a given manager."""

    calibration: Calibration = field(default_factory=load_calibration)
    profiles: dict[int, ManagerProfile] = field(default_factory=dict)
    use_profiles: bool = True
    # How hard a manager's positional timing pulls their pick. Fitted, not
    # guessed -- see `history/opponent_eval.py` which sweeps this.
    positional_weight: float = 6.0
    # Multiplier on the measured ADP-deviation noise.
    #
    # The calibration measures the standard deviation of (consensus ADP -
    # actual pick), which is a *marginal* statistic. Feeding it straight into
    # an argmin over candidates is wrong: taking the minimum of many noisy
    # draws concentrates removal onto the top of the board far more tightly
    # than real drafts do. Measured against five seasons, the raw value made
    # the engine claim a 1.4% survival chance for players who actually survived
    # 36% of the time. This scale is fitted so the simulation reproduces the
    # observed survival curve -- see `history/survival_eval.fit_noise_scale`.
    noise_scale: float = 1.0

    def profile(self, team_id: int | None) -> ManagerProfile | None:
        if not self.use_profiles or team_id is None:
            return None
        p = self.profiles.get(int(team_id))
        return p if (p and p.is_reliable) else None

    def positional_pressure(
        self, profile: ManagerProfile | None, position: str, round_no: int
    ) -> float:
        """Pick-number nudge from how early this manager wants this position.

        A manager whose first tight end usually arrives in round 3 is more
        likely than the field to take one in round 3. Expressed in pick units
        so it composes with ADP: negative pulls the player earlier.
        """
        if profile is None:
            return 0.0
        target = profile.first_round_by_pos.get(position)
        if target is None:
            return 0.0
        # Strongest pull at their usual round, decaying either side of it.
        distance = abs(round_no - target)
        return -self.positional_weight * max(0.0, 1.0 - distance / 3.0)

    def pick_key(
        self,
        player: Player,
        team_id: int | None,
        overall_pick: int,
        round_no: int,
        board_rank: dict[int, int],
        rng: random.Random,
    ) -> float:
        adp = player.average_draft_position
        if not adp or adp <= 0:
            # No consensus ADP: fall back to our own ranking, pushed later
            # since the market evidently isn't excited about them.
            adp = board_rank.get(player.id, 500) + 12.0

        noise = max(self.calibration.noise_at(overall_pick) * self.noise_scale, 0.5)
        prof = self.profile(team_id)

        # Deliberately no per-manager reach term. A manager's overall reach bias
        # is a single constant, so inside one pick it shifts every candidate's
        # key by the same amount and cannot change which player they take. It
        # measured as exactly inert (identical metrics at every weight) and was
        # removed rather than left in as a knob that does nothing. Reach only
        # becomes usable if measured per position, which five seasons is too
        # thin to support.
        key = adp + rng.gauss(0, noise)
        key += self.positional_pressure(prof, player.position, round_no)
        return key

    def choose(
        self,
        available: list[Player],
        team_id: int | None,
        overall_pick: int,
        round_no: int,
        rounds_total: int,
        roster_counts: dict[str, int],
        board_rank: dict[int, int],
        rng: random.Random,
        consider: int = 45,
    ) -> Player | None:
        """The player this manager takes, given who's left."""
        if not available:
            return None

        stream_round = max(1, rounds_total - STREAM_ROUNDS_FROM_END + 1)
        # Filter first, truncate second. Late in the draft the top of the
        # available list is all kickers and defenses, so truncating first
        # leaves nothing eligible and the fallback drafts them anyway.
        pool = [
            p
            for p in available
            if roster_counts.get(p.position, 0) < POSITION_LIMITS.get(p.position, 5)
            and not (p.position in STREAM_POSITIONS and round_no < stream_round)
        ][:consider]
        if not pool:
            pool = available[:consider] or available

        return min(
            pool,
            key=lambda p: self.pick_key(
                p, team_id, overall_pick, round_no, board_rank, rng
            ),
        )

    def rank(
        self,
        available: list[Player],
        team_id: int | None,
        overall_pick: int,
        round_no: int,
        board_rank: dict[int, int],
    ) -> list[Player]:
        """Deterministic ordering (no noise) -- used for evaluation."""
        rng = _ZeroRandom()
        return sorted(
            available,
            key=lambda p: self.pick_key(
                p, team_id, overall_pick, round_no, board_rank, rng
            ),
        )


class _ZeroRandom(random.Random):
    """Random with the noise switched off, so ranking is reproducible."""

    def gauss(self, mu: float = 0.0, sigma: float = 1.0) -> float:  # noqa: D102
        return mu


def load_profiles(calibration: Calibration | None = None) -> dict[int, ManagerProfile]:
    """Build manager profiles from the stored calibration."""
    cal = calibration or load_calibration()
    out: dict[int, ManagerProfile] = {}
    for key, data in (cal.manager_profiles or {}).items():
        try:
            team_id = int(key)
        except (TypeError, ValueError):
            continue
        out[team_id] = ManagerProfile(
            team_id=team_id,
            name=str(data.get("name") or ""),
            first_round_by_pos={
                p: float(v)
                for p, v in (data.get("first_round_by_pos") or {}).items()
                if v is not None
            },
            reach_bias=float(data.get("reach_bias") or 0.0),
            picks_observed=int(data.get("picks") or 0),
        )
    return out


def build_model(use_profiles: bool = True, **kw) -> OpponentModel:
    cal = load_calibration()
    profiles = load_profiles(cal) if use_profiles else {}
    tuned = cal.opponent_tuning or {}
    return OpponentModel(
        calibration=cal,
        profiles=profiles,
        use_profiles=use_profiles,
        positional_weight=float(
            kw.get("positional_weight", tuned.get("positional_weight", 6.0))
        ),
        noise_scale=float(kw.get("noise_scale", tuned.get("noise_scale", 1.0))),
    )
