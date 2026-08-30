"""The draft-room read: who is gone, who is left, and what the field still needs.

This is the half of the edge that has nothing to do with projections. We are
not going to out-project ESPN. What we can do, and what no generic cheat sheet
does, is know at every moment exactly which players are off the board, which
teams pick before we do, and what those teams still have to fill -- and read
the next twelve picks off that rather than off a static ranking.

Everything here is arithmetic over the current `DraftState`. No simulation, no
network beyond the state we were handed, so it is safe to call on the clock.

The three questions it answers, in the order they matter:

* **What is about to get raided?** The teams between us and our next pick have
  unfilled starting slots. Twelve teams needing six receivers is a receiver run
  that has not happened yet, and it is visible before it starts.
* **What is left?** Not "who is best" -- how many bodies remain in each tier.
  A position with two players left in its tier is a cliff; the same position
  with nine is somebody else's problem.
* **What did the room just do?** A run in progress changes what reaches us far
  faster than any prior does.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

from ..models import Player, RosterSettings
from ..valuation import Board
from .engine import DraftState

# Positions worth reporting need for. K and D/ST are streamed and always
# available, so counting them as "needs" just adds noise to the run forecast.
NEED_POSITIONS = ("QB", "RB", "WR", "TE")

# How many picks back counts as "just now" when detecting a run.
RUN_WINDOW = 12


@dataclass
class TeamShape:
    team_id: int
    name: str
    counts: dict[str, int] = field(default_factory=dict)
    needs: dict[str, int] = field(default_factory=dict)
    picks_before_us: int = 0

    @property
    def total_need(self) -> int:
        return sum(self.needs.values())


@dataclass
class RoomState:
    current_pick: int
    round_no: int
    our_next: int | None
    gap: int
    off_board: int
    teams: list[TeamShape] = field(default_factory=list)
    # position -> how many starting slots the field must still fill before our
    # next pick, weighted by how many picks each team has in that window.
    incoming_demand: dict[str, float] = field(default_factory=dict)
    # position -> [(tier, players left in it)]
    tiers_left: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    best_left: dict[str, list[Player]] = field(default_factory=dict)
    recent_runs: dict[str, int] = field(default_factory=dict)
    our_counts: dict[str, int] = field(default_factory=dict)
    our_needs: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "current_pick": self.current_pick,
            "round": self.round_no,
            "our_next_pick": self.our_next,
            "picks_until_ours": self.gap,
            "off_board": self.off_board,
            "incoming_demand": {k: round(v, 2) for k, v in self.incoming_demand.items()},
            "recent_runs": self.recent_runs,
            "our_counts": self.our_counts,
            "our_needs": self.our_needs,
            "tiers_left": {k: [list(t) for t in v] for k, v in self.tiers_left.items()},
            "best_left": {
                pos: [
                    {"name": p.name, "tier": p.tier, "vorp": round(p.vorp, 1),
                     "adp": p.average_draft_position}
                    for p in players
                ]
                for pos, players in self.best_left.items()
            },
            "teams": [
                {"team_id": t.team_id, "name": t.name, "counts": t.counts,
                 "needs": t.needs, "picks_before_us": t.picks_before_us}
                for t in self.teams
            ],
        }


def _needs(counts: dict[str, int], roster: RosterSettings) -> dict[str, int]:
    """Unfilled *starting* slots, by position.

    Rounded up from `starting_count`, which apportions FLEX across RB/WR/TE.
    A team that has to start two receivers and owns one needs one, and that is
    a far stronger predictor of their next pick than their ADP preferences.
    """
    out: dict[str, int] = {}
    for pos in NEED_POSITIONS:
        want = int(round(roster.starting_count(pos)))
        have = counts.get(pos, 0)
        if want > have:
            out[pos] = want - have
    return out


def read_room(
    board: Board,
    state: DraftState,
    team_names: dict[int, str] | None = None,
    top_per_position: int = 5,
) -> RoomState:
    roster: RosterSettings = board.roster or RosterSettings(teams=state.teams)
    names = team_names or {}
    # The window that decides what we actually get to choose from -- measured
    # to `target_pick()`, never to `next_pick_for_me()`.
    #
    # This is the same trap the survival model documents. While we are ON THE
    # CLOCK `next_pick_for_me()` is the pick we are making right now, so the
    # window `range(current_pick, our_next)` is EMPTY and the whole room reads
    # "nothing pending" -- at the one moment the question matters. What we
    # actually want to know while picking is what the field takes before our
    # NEXT turn, which is exactly what `target_pick()` returns.
    our_next = state.target_pick()
    if our_next is None:
        window: list[int] = []
    else:
        window = [
            o for o in range(state.current_pick, our_next)
            if o not in set(state.my_pick_numbers())
        ]

    picks_in_window: dict[int, int] = defaultdict(int)
    for o in window:
        owner = (state.pick_owner or {}).get(o)
        if owner is not None:
            picks_in_window[owner] += 1

    shapes: list[TeamShape] = []
    demand: dict[str, float] = defaultdict(float)
    for tid, counts in sorted((state.team_positions or {}).items()):
        need = _needs(counts, roster)
        n_picks = picks_in_window.get(tid, 0)
        shapes.append(
            TeamShape(team_id=tid, name=names.get(tid, f"team {tid}"),
                      counts=dict(counts), needs=need, picks_before_us=n_picks)
        )
        if n_picks:
            total = sum(need.values()) or 1
            for pos, k in need.items():
                # A team with one pick before us and three unfilled slots fills
                # at most one of them; spread its single pick over what it
                # needs rather than counting all three as certain demand.
                demand[pos] += min(n_picks, total) * (k / total)
    # Teams that have not picked at all still have a full slate of needs.
    for tid, n_picks in picks_in_window.items():
        if tid in (state.team_positions or {}):
            continue
        need = _needs({}, roster)
        shapes.append(
            TeamShape(team_id=tid, name=names.get(tid, f"team {tid}"),
                      counts={}, needs=need, picks_before_us=n_picks)
        )
        total = sum(need.values()) or 1
        for pos, k in need.items():
            demand[pos] += min(n_picks, total) * (k / total)

    available = [p for p in board.ranked() if p.id not in state.taken_ids]

    tiers: dict[str, list[tuple[int, int]]] = {}
    best: dict[str, list[Player]] = {}
    for pos in NEED_POSITIONS + ("K", "D/ST"):
        pool = [p for p in available if p.position == pos]
        best[pos] = pool[:top_per_position]
        by_tier: dict[int, int] = defaultdict(int)
        for p in pool:
            if p.tier:
                by_tier[p.tier] += 1
        tiers[pos] = sorted(by_tier.items())[:4]

    recent: dict[str, int] = defaultdict(int)
    for pick in state.picks[-RUN_WINDOW:]:
        if pick.player_id:
            p = board.by_id(int(pick.player_id))
            if p:
                recent[p.position] += 1

    our_counts: dict[str, int] = defaultdict(int)
    for p in state.my_roster:
        our_counts[p.position] += 1

    return RoomState(
        current_pick=state.current_pick,
        round_no=state.current_round,
        our_next=our_next,
        gap=len(window),
        off_board=len(state.taken_ids),
        teams=sorted(shapes, key=lambda t: -t.picks_before_us),
        incoming_demand=dict(demand),
        tiers_left=tiers,
        best_left=best,
        recent_runs=dict(recent),
        our_counts=dict(our_counts),
        our_needs=_needs(our_counts, roster),
    )


def render(room: RoomState, board: Board) -> str:
    lines: list[str] = []
    nxt = f"#{room.our_next}" if room.our_next else "none left"
    lines.append(
        f"pick {room.current_pick} (round {room.round_no}) | "
        f"{room.off_board} off the board | our next {nxt}, {room.gap} picks away"
    )

    if room.our_counts:
        have = ", ".join(f"{k} {v}" for k, v in sorted(room.our_counts.items()))
        lines.append(f"we hold: {have}")
    if room.our_needs:
        want = ", ".join(f"{k} {v}" for k, v in sorted(room.our_needs.items()))
        lines.append(f"our unfilled starting slots: {want}")

    if room.recent_runs:
        hot = ", ".join(
            f"{p} {n}" for p, n in sorted(room.recent_runs.items(), key=lambda kv: -kv[1])
        )
        lines.append(f"last {RUN_WINDOW} picks: {hot}")

    if room.incoming_demand:
        lines.append("")
        lines.append(
            f"--- what the {room.gap} picks before us still NEED to start ---"
        )
        for pos, d in sorted(room.incoming_demand.items(), key=lambda kv: -kv[1]):
            left = len([p for p in board.ranked() if p.position == pos])
            bar = "#" * min(int(round(d)), 30)
            lines.append(f"   {pos:<4} {d:5.1f} starting slots  {bar}")
        lines.append(
            "   (demand above supply at a position is the run that has not "
            "happened yet)"
        )

    lines.append("")
    lines.append("--- who is left ---")
    for pos in NEED_POSITIONS:
        pool = room.best_left.get(pos) or []
        if not pool:
            continue
        tier_txt = " ".join(f"t{t}:{n}" for t, n in room.tiers_left.get(pos, []))
        lines.append(f"   {pos:<4} {tier_txt}")
        for p in pool[:3]:
            lines.append(
                f"        {p.name:<24} t{p.tier or 0:<2} vorp {p.vorp:6.1f} "
                f"adp {p.average_draft_position or 0:5.1f}"
            )

    upcoming = [t for t in room.teams if t.picks_before_us]
    if upcoming:
        lines.append("")
        lines.append("--- teams picking before us ---")
        for t in upcoming:
            have = ",".join(f"{k}{v}" for k, v in sorted(t.counts.items())) or "-"
            need = ",".join(f"{k}{v}" for k, v in sorted(t.needs.items())) or "set"
            lines.append(
                f"   {t.name[:24]:<24} x{t.picks_before_us}  has {have:<22} needs {need}"
            )
    return "\n".join(lines)
