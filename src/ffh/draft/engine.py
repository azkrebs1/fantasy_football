"""The draft brain: who to take right now, and why.

The central quantity is VONA (Value Over Next Available), not raw ranking. What
matters at pick 37 isn't "who is best" but "who will still be gone by the time
I pick again". A great WR you can get in two rounds is worth less right now than
a good TE who's the last of his tier.

Availability is estimated by Monte Carlo: simulate the opponents' picks between
now and your next turn, many times, and count how often each player survives.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..config import Config, load_config
from ..models import Player, RosterSettings
from ..valuation import Board
from ..weekly.lineup import marginal_value
from .keepers import pick_number


@dataclass
class DraftPick:
    overall: int
    team_id: int | str
    player_id: int | None
    player_name: str = ""
    round_no: int = 0
    keeper: bool = False


@dataclass
class DraftState:
    teams: int = 10
    rounds: int = 15
    my_slot: int = 1
    snake: bool = True
    picks: list[DraftPick] = field(default_factory=list)
    my_roster: list[Player] = field(default_factory=list)
    taken_ids: set[int] = field(default_factory=set)
    own_picks: list[int] | None = None

    @property
    def current_pick(self) -> int:
        return len(self.picks) + 1

    @property
    def current_round(self) -> int:
        return (self.current_pick - 1) // self.teams + 1

    def my_pick_numbers(self) -> list[int]:
        """The overall picks we own, in order.

        Every "will he last?" question in this file is measured against these
        numbers, so a wrong answer here is not a small error -- it silently
        misprices the whole board. `own_picks` is ESPN's per-pick ownership,
        which reflects trades; the snake fallback is right only for a team
        that has traded nothing.
        """
        if self.own_picks:
            return sorted(self.own_picks)
        return [
            pick_number(r, self.my_slot, self.teams, self.snake)
            for r in range(1, self.rounds + 1)
        ]

    def next_pick_for_me(self) -> int | None:
        return next(
            (p for p in self.my_pick_numbers() if p >= self.current_pick), None
        )

    def pick_after_next(self) -> int | None:
        upcoming = [p for p in self.my_pick_numbers() if p >= self.current_pick]
        return upcoming[1] if len(upcoming) > 1 else None

    def is_my_turn(self) -> bool:
        return self.next_pick_for_me() == self.current_pick

    def picks_until_my_next(self) -> int:
        nxt = self.next_pick_for_me()
        return 0 if nxt is None else max(0, nxt - self.current_pick)

    def picks_between_my_turns(self) -> int:
        nxt, after = self.next_pick_for_me(), self.pick_after_next()
        if nxt is None or after is None:
            return 0
        return after - nxt - 1

    def target_pick(self) -> int | None:
        """The pick that "will he still be there?" is measured against.

        On the clock, waiting means waiting until your *next* turn, so the
        target is the pick after this one. Otherwise it's your upcoming turn.
        """
        return self.pick_after_next() if self.is_my_turn() else self.next_pick_for_me()

    def relevant_gap(self) -> int:
        """Opponent picks between now and that target pick.

        Using `picks_until_my_next` here would be zero while you're on the
        clock, making every player 100% likely to survive and collapsing VONA
        to nothing at the exact moment it matters most.
        """
        target = self.target_pick()
        if target is None:
            return 0
        if self.is_my_turn():
            return max(0, target - self.current_pick - 1)
        return max(0, target - self.current_pick)


@dataclass
class Recommendation:
    player: Player
    marginal: float          # starting-lineup improvement right now
    vona: float              # ... minus what you'd get at your next turn
    survival: float          # P(still on the board at your next pick)
    score: float
    rationale: str

    def as_dict(self) -> dict:
        return {
            "player_id": self.player.id,
            "name": self.player.name,
            "position": self.player.position,
            "team": self.player.pro_team,
            "tier": self.player.tier,
            "projected": self.player.blended_points,
            "vorp": self.player.vorp,
            "adp": self.player.average_draft_position,
            "marginal": round(self.marginal, 2),
            "vona": round(self.vona, 2),
            "survival": round(self.survival, 3),
            "score": round(self.score, 2),
            "rationale": self.rationale,
            "note": self.player.adjustment_note,
        }


# --- opponent model ---------------------------------------------------------
POSITION_LIMITS = {"QB": 3, "RB": 7, "WR": 7, "TE": 3, "K": 1, "D/ST": 2}


def adp_noise(pick: int) -> float:
    """Standard deviation, in picks, of how far managers stray from ADP.

    Scales with where you are in the draft rather than with the round number.
    Round one is followed tightly -- the consensus 1.01 goes first overall
    almost every time -- while by round ten managers are drafting handcuffs,
    kickers and hunches, and ADP barely constrains anything. A flat or
    slowly-growing noise term makes early-round survival probabilities far too
    pessimistic, which pushes the engine into reaching.

    Prefers the curve measured from this league's own drafts when one has been
    fitted (`ffh research run`); otherwise falls back to the reasoned prior.
    """
    from ..calibration import load_calibration

    return load_calibration().noise_at(pick)


def _adp_key(p: Player, board_rank: dict[int, int]) -> float:
    if p.average_draft_position and p.average_draft_position > 0:
        return p.average_draft_position
    # No ADP: fall back to our ranking, nudged later since the market
    # evidently isn't excited about them.
    return board_rank.get(p.id, 500) + 12.0


def simulate_availability(
    board: Board,
    state: DraftState,
    candidates: list[Player],
    n_sims: int = 300,
    noise: float = 0.0,
    seed: int | None = None,
) -> dict[int, float]:
    """P(each candidate is still available at your next pick).

    Opponents are modelled as drafting near ADP with Gumbel-ish noise that
    widens as the draft goes on (early rounds are far more predictable).
    """
    gap = state.relevant_gap()
    if gap <= 0 or not candidates:
        return {p.id: 1.0 for p in candidates}

    from ..calibration import load_calibration
    from .opponents import build_model

    cal = load_calibration()
    model = build_model()
    if noise:
        # Explicit override (tests, sensitivity analysis): express it as a
        # scale on the measured curve at this pick.
        base = max(cal.noise_at(state.current_pick), 0.5)
        model.noise_scale = noise / base

    ranked = board.ranked()
    board_rank = {p.id: i + 1 for i, p in enumerate(ranked)}

    pool = [p for p in board.players if p.id not in state.taken_ids]
    if not pool:
        return {p.id: 1.0 for p in candidates}

    survived: dict[int, int] = {p.id: 0 for p in candidates}
    candidate_ids = set(survived)
    ordered_pool = sorted(pool, key=lambda p: (p.average_draft_position or 9999))
    rounds_total = state.rounds

    for s in range(n_sims):
        rng = random.Random((seed if seed is not None else 0) + s)
        remaining = list(ordered_pool)
        gone: set[int] = set()
        counts: dict[int, dict[str, int]] = {}

        for offset in range(gap):
            overall = state.current_pick + offset
            round_no = (overall - 1) // state.teams + 1
            # We don't know which team owns each intervening pick in the
            # abstract, so give each one its own roster context.
            picker = counts.setdefault(offset, {})
            choice = model.choose(
                remaining, None, overall, round_no, rounds_total, picker,
                board_rank, rng,
            )
            if choice is None:
                break
            gone.add(choice.id)
            picker[choice.position] = picker.get(choice.position, 0) + 1
            remaining = [p for p in remaining if p.id is not choice.id and p.id != choice.id]

        for cid in candidate_ids:
            if cid not in gone:
                survived[cid] += 1

    # Correct the raw simulation onto observed survival rates.
    return {
        cid: cal.calibrate_survival(n / n_sims) for cid, n in survived.items()
    }


# --- recommendation ---------------------------------------------------------
def recommend(
    board: Board,
    state: DraftState,
    config: Config | None = None,
    top_n: int = 10,
    pool_size: int = 60,
    n_sims: int = 300,
    seed: int | None = None,
) -> list[Recommendation]:
    cfg = config or load_config()
    roster: RosterSettings = board.roster or RosterSettings(teams=state.teams)

    available = [p for p in board.ranked() if p.id not in state.taken_ids]
    if not available:
        return []

    candidates = available[:pool_size]

    # Starting-lineup improvement from adding each candidate.
    marginals: dict[int, float] = {
        p.id: marginal_value(state.my_roster, p, roster) for p in candidates
    }

    survival = simulate_availability(
        board, state, candidates, n_sims=n_sims, seed=seed
    )

    # Expected best marginal *at this position* by the time you pick again.
    next_best: dict[str, float] = {}
    for pos in {p.position for p in candidates}:
        pos_players = [p for p in candidates if p.position == pos]
        expected = 0.0
        remaining = 1.0
        # Walk down the position in value order: the first one that survives is
        # what you'd end up with. E[best] = sum over players of
        # P(all better ones gone) * P(this one survives) * value.
        for p in sorted(pos_players, key=lambda x: marginals[x.id], reverse=True):
            s = survival.get(p.id, 1.0)
            expected += remaining * s * marginals[p.id]
            remaining *= 1 - s
            if remaining < 0.01:
                break
        next_best[pos] = expected

    rounds_left = max(1, state.rounds - state.current_round + 1)
    late = state.current_round >= max(8, int(state.rounds * 0.6))
    upside_w = float(cfg.get("model.late_round_upside_bonus", 0.25)) if late else 0.0

    target_names = {t.lower() for t in board.targets}
    avoid_names = {a.lower() for a in board.avoid}

    recs: list[Recommendation] = []
    for p in candidates:
        marginal = marginals[p.id]
        vona = marginal - next_best.get(p.position, 0.0)
        score = vona + 0.15 * p.vorp + upside_w * p.stdev

        nudges = []
        if p.name.lower() in target_names:
            score += 6.0
            nudges.append("flagged as a research TARGET")
        if p.name.lower() in avoid_names:
            score -= 12.0
            nudges.append("flagged AVOID by research")

        recs.append(
            Recommendation(
                player=p,
                marginal=marginal,
                vona=vona,
                survival=survival.get(p.id, 1.0),
                score=score,
                rationale=_rationale(p, marginal, vona, survival.get(p.id, 1.0), state, nudges),
            )
        )

    recs.sort(key=lambda r: r.score, reverse=True)
    return recs[:top_n]


def _rationale(
    p: Player,
    marginal: float,
    vona: float,
    survival: float,
    state: DraftState,
    nudges: list[str],
) -> str:
    bits: list[str] = []
    if p.tier is not None:
        bits.append(f"{p.position} tier {p.tier}")
    bits.append(f"+{marginal:.1f} to your starting lineup")
    target = state.target_pick()
    where = f"pick {target}" if target else "your next turn"
    if survival < 0.35:
        bits.append(f"only {survival:.0%} likely to last until {where} -- this is the window")
    elif survival > 0.8:
        bits.append(f"{survival:.0%} likely to still be there at {where}, so no rush")
    if vona > 8:
        bits.append(f"VONA {vona:+.1f}: a real drop-off behind him")
    elif vona < 2:
        bits.append(f"VONA {vona:+.1f}: comparable value will be available later")
    if p.average_draft_position:
        delta = p.average_draft_position - state.current_pick
        if delta > 8:
            bits.append(f"ADP {p.average_draft_position:.0f} -- reaching by {delta:.0f}")
        elif delta < -8:
            bits.append(f"ADP {p.average_draft_position:.0f} -- falling to you")
    if p.adjustment_note:
        bits.append(f"research: {p.adjustment_note}")
    bits.extend(nudges)
    return "; ".join(bits)


def render_recommendations(recs: list[Recommendation], state: DraftState) -> str:
    if not recs:
        return "No available players -- draft is over or the board is empty."
    head = (
        f"Pick {state.current_pick} (round {state.current_round}), "
        f"{state.picks_until_my_next()} picks until your turn"
        if not state.is_my_turn()
        else f"YOU ARE ON THE CLOCK -- pick {state.current_pick}, round {state.current_round}"
    )
    lines = [head, "=" * len(head), ""]
    for i, r in enumerate(recs, 1):
        p = r.player
        lines.append(
            f"{i:>2}. {p.name:<24} {p.position:<5} {p.pro_team:<4} "
            f"score={r.score:6.1f} vona={r.vona:+6.1f} avail={r.survival:.0%}"
        )
        lines.append(f"    {r.rationale}")
    return "\n".join(lines)
