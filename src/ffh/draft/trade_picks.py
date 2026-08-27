"""What a draft-pick trade is actually worth.

Summing board VORP at each pick is the obvious approach and it is wrong here.
It assumes the board falls off steeply between consecutive picks, but this is a
keeper league: roughly a dozen elite players are gone before pick 1, so the top
of round one is a long flat shelf. Measured over 2021-2025, picks 6 and 9 in
this league return the *same* expected points. A method that prices "move up
ten spots in round one" as a tier jump will talk you into paying a real
mid-round starter for nothing.

So we answer it twice, independently:

* `curve_delta` -- what picks at those numbers have historically returned in
  this league (`studies.value_curve`, measured rather than modelled).
* `sim_delta`   -- paired mock drafts. The same seed is run with each side's
  pick set, so both drafts face the identical sequence of opponent noise and
  the difference between them is the trade rather than the variance. That
  matters: the run-to-run spread is ~110 points, so an unpaired comparison
  would need tens of thousands of runs to resolve a 20-point effect.

Only the simulation can see roster construction -- that two elite backs
back-to-back overlap in what they add to a *starting lineup*, and that the pick
you gave away was the one returning your flex.
"""

from __future__ import annotations

import statistics as st
from dataclasses import dataclass, field

from ..config import Config, load_config
from ..valuation import Board
from .keepers import pick_number
from .simulate import mock_draft

DEFAULT_SEEDS = (20260829, 7717, 424242)


@dataclass
class PickTradeResult:
    give: list[int]
    get: list[int]
    picks_before: list[int]
    picks_after: list[int]
    runs: int
    sim_delta: float
    sim_stderr: float
    sim_median: float
    win_rate: float
    per_seed: list[float]
    raw_delta: float = 0.0
    raw_stderr: float = 0.0
    curve_delta: float | None = None
    curve_points: dict[int, float] = field(default_factory=dict)
    shape_before: dict[str, float] = field(default_factory=dict)
    shape_after: dict[str, float] = field(default_factory=dict)
    by_pick_before: dict[int, list] = field(default_factory=dict)
    by_pick_after: dict[int, list] = field(default_factory=dict)

    @property
    def verdict(self) -> str:
        """Two standard errors is the bar. Inside it, the trade is a coin flip."""
        if abs(self.sim_delta) < 2 * max(self.sim_stderr, 0.1):
            return "wash"
        return "accept" if self.sim_delta > 0 else "decline"

    def as_dict(self) -> dict:
        return {
            "give": self.give,
            "get": self.get,
            "picks_before": self.picks_before,
            "picks_after": self.picks_after,
            "verdict": self.verdict,
            "runs": self.runs,
            "sim_delta": round(self.sim_delta, 1),
            "sim_stderr": round(self.sim_stderr, 1),
            "sim_median": round(self.sim_median, 1),
            "raw_delta": round(self.raw_delta, 1),
            "raw_stderr": round(self.raw_stderr, 1),
            "win_rate": round(self.win_rate, 3),
            "per_seed": [round(x, 1) for x in self.per_seed],
            "curve_delta": (
                None if self.curve_delta is None else round(self.curve_delta, 1)
            ),
            "curve_points": {k: round(v, 1) for k, v in self.curve_points.items()},
            "shape_before": self.shape_before,
            "shape_after": self.shape_after,
            "by_pick_before": self.by_pick_before,
            "by_pick_after": self.by_pick_after,
        }

    def render(self) -> str:
        headline = {
            "accept": "ACCEPT",
            "decline": "DECLINE",
            "wash": "WASH -- no measurable edge",
        }
        lines = [
            f"Pick trade: give {', '.join(map(str, self.give))}"
            f"  ->  get {', '.join(map(str, self.get))}",
            "=" * 62,
            f"  verdict: {headline[self.verdict]}",
            "",
            f"  simulated  {self.sim_delta:+.1f} +/- {self.sim_stderr:.1f} pts of "
            f"starting lineup over replacement",
            f"             ({self.raw_delta:+.1f} +/- {self.raw_stderr:.1f} in raw "
            "points, which every team pays a QB baseline for)",
            f"             ({self.runs} paired drafts; better in "
            f"{self.win_rate:.0%} of worlds)",
        ]
        if self.curve_delta is not None:
            lines.append(
                f"  history    {self.curve_delta:+.1f} pts -- what these pick "
                "numbers have actually returned here"
            )
        lines.append("")
        lines.append("  what the mock hands us at the picks that change:")
        changed = set(self.give) | set(self.get)
        for label, table, picks in (
            ("keep ", self.by_pick_before, self.picks_before),
            ("after", self.by_pick_after, self.picks_after),
        ):
            for pk in [p for p in picks if p in changed]:
                rows = table.get(pk) or []
                top = ", ".join(f"{n} {c:.0%}" for n, c in rows[:2])
                lines.append(f"    {label} #{pk:<4} {top}")
        lines.append("")
        b, a = self.shape_before, self.shape_after
        shape = "  ".join(
            f"{pos} {b.get(pos, 0.0):.1f}->{a.get(pos, 0.0):.1f}"
            for pos in ("RB", "WR", "TE", "QB")
        )
        lines.append(f"  roster shape: {shape}")
        return "\n".join(lines)


def _curve_points(config: Config, picks: list[int]) -> dict[int, float]:
    """Expected points at each pick, from this league's own drafts.

    Supplemental and non-fatal: it needs league history and nflverse, and the
    trade is still answerable from the simulation alone.
    """
    try:
        from ..history.store import HistoryStore
        from ..history.studies import value_curve
        from ..scoring import build_scoring

        store = HistoryStore(config)
        seasons = store.available_seasons()
        if not seasons:
            return {}
        curve = value_curve(store, build_scoring(config), seasons)
        if curve.by_pick.empty:
            return {}
        return {p: float(curve.expected_at(p)) for p in picks}
    except Exception:  # noqa: BLE001 - history is optional
        return {}


def evaluate_pick_trade(
    board: Board,
    give: list[int],
    get: list[int],
    config: Config | None = None,
    runs: int = 400,
    seeds: tuple[int, ...] = DEFAULT_SEEDS,
    own_picks: list[int] | None = None,
) -> PickTradeResult:
    """Price giving away `give` and receiving `get`, both as overall picks."""
    cfg = config or load_config()
    teams = cfg.num_teams
    rounds = int(cfg.get("draft.rounds", 15))
    slot = int(cfg.get("draft.my_slot") or 1)
    snake = str(cfg.get("draft.type", "snake")).lower() == "snake"

    before = sorted(
        own_picks or [pick_number(r, slot, teams, snake) for r in range(1, rounds + 1)]
    )
    missing = sorted(set(give) - set(before))
    if missing:
        raise ValueError(f"we do not own pick(s) {missing}; our picks are {before}")
    overlap = sorted(set(get) & set(before))
    if overlap:
        raise ValueError(f"we already own pick(s) {overlap}")
    after = sorted(set(before) - set(give) | set(get))

    deltas: list[float] = []
    raw_deltas: list[float] = []
    per_seed: list[float] = []
    res_b = res_a = None
    for seed in seeds:
        b = mock_draft(board, cfg, runs=runs, seed=seed, own_picks=before)
        a = mock_draft(board, cfg, runs=runs, seed=seed, own_picks=after)
        # Judged over replacement: that is the objective the mock optimises,
        # and it drops the ~110-point spread between quarterbacks that every
        # team pays regardless and no decision in this trade controls.
        deltas += [x - y for x, y in zip(a.roster_vorp, b.roster_vorp)]
        raw_deltas += [x - y for x, y in zip(a.roster_points, b.roster_points)]
        per_seed.append(st.mean(a.roster_vorp) - st.mean(b.roster_vorp))
        res_b, res_a = b, a

    n = len(deltas) or 1
    curve = _curve_points(cfg, sorted(set(before) | set(after)))
    curve_delta = None
    if curve:
        curve_delta = sum(curve.get(p, 0.0) for p in after) - sum(
            curve.get(p, 0.0) for p in before
        )

    def shape(res):
        return {k: round(v / res.runs, 2) for k, v in res.final_positions.most_common()}

    def by_pick(res, picks):
        return {
            p: [[nm, round(c / res.runs, 2)] for nm, c in res.by_pick[p].most_common(4)]
            for p in picks
        }

    return PickTradeResult(
        give=sorted(give),
        get=sorted(get),
        picks_before=before,
        picks_after=after,
        runs=n,
        sim_delta=st.mean(deltas) if deltas else 0.0,
        sim_stderr=st.pstdev(deltas) / n**0.5 if n > 1 else 0.0,
        sim_median=st.median(deltas) if deltas else 0.0,
        win_rate=sum(1 for d in deltas if d > 0) / n,
        raw_delta=st.mean(raw_deltas) if raw_deltas else 0.0,
        raw_stderr=st.pstdev(raw_deltas) / n**0.5 if n > 1 else 0.0,
        per_seed=per_seed,
        curve_delta=curve_delta,
        curve_points={p: curve[p] for p in sorted(curve)} if curve else {},
        shape_before=shape(res_b) if res_b else {},
        shape_after=shape(res_a) if res_a else {},
        by_pick_before=by_pick(res_b, before) if res_b else {},
        by_pick_after=by_pick(res_a, after) if res_a else {},
    )
