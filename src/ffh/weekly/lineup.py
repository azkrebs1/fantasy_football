"""Optimal starting lineups, and the marginal value of adding a player.

Why the greedy assignment is exact here: fantasy lineup slots form a laminar
family (RB ⊂ FLEX ⊂ OP, WR ⊂ WR/TE ⊂ FLEX, ...). For nested eligibility sets,
assigning players in descending score order to the most restrictive open slot
they qualify for is optimal -- no need for a general matching algorithm.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..espn.constants import SLOT_ELIGIBILITY
from ..models import Player, RosterSettings


@dataclass
class LineupSlotAssignment:
    slot: str
    player: Player | None
    points: float = 0.0


@dataclass
class Lineup:
    assignments: list[LineupSlotAssignment] = field(default_factory=list)
    bench: list[Player] = field(default_factory=list)

    @property
    def total(self) -> float:
        return sum(a.points for a in self.assignments)

    @property
    def starters(self) -> list[Player]:
        return [a.player for a in self.assignments if a.player]

    def render(self) -> str:
        rows = [f"{'SLOT':<8}{'PLAYER':<24}{'POS':<5}{'TEAM':<5}{'PROJ':>7}"]
        rows.append("-" * 50)
        for a in self.assignments:
            if a.player:
                rows.append(
                    f"{a.slot:<8}{a.player.name:<24}{a.player.position:<5}"
                    f"{a.player.pro_team:<5}{a.points:>7.1f}"
                )
            else:
                rows.append(f"{a.slot:<8}{'-- EMPTY --':<24}{'':<5}{'':<5}{0.0:>7.1f}")
        rows.append("-" * 50)
        rows.append(f"{'TOTAL':<42}{self.total:>7.1f}")
        return "\n".join(rows)


def _slot_order(slots: dict[str, int]) -> list[str]:
    """Most restrictive slots first."""
    def restrictiveness(slot: str) -> int:
        return len(SLOT_ELIGIBILITY.get(slot, (slot,)))

    expanded: list[str] = []
    for slot, count in slots.items():
        expanded.extend([slot] * int(count))
    expanded.sort(key=restrictiveness)
    return expanded


def optimize_lineup(
    players: list[Player],
    roster: RosterSettings,
    scorer=None,
) -> Lineup:
    """Best legal starting lineup from `players`.

    `scorer` maps a Player to expected points; defaults to season projection.
    """
    score = scorer or (lambda p: p.blended_points)

    slots = _slot_order(roster.slots)
    ranked = sorted(players, key=score, reverse=True)
    used: set[int] = set()
    assignments: list[LineupSlotAssignment] = []

    for slot in slots:
        eligible_positions = SLOT_ELIGIBILITY.get(slot, (slot,))
        pick = next(
            (
                p
                for p in ranked
                if p.id not in used and p.position in eligible_positions
            ),
            None,
        )
        if pick:
            used.add(pick.id)
            assignments.append(LineupSlotAssignment(slot, pick, float(score(pick))))
        else:
            assignments.append(LineupSlotAssignment(slot, None, 0.0))

    bench = [p for p in ranked if p.id not in used]
    return Lineup(assignments=assignments, bench=bench)


def lineup_points(players: list[Player], roster: RosterSettings, scorer=None) -> float:
    return optimize_lineup(players, roster, scorer).total


def marginal_value(
    roster_players: list[Player],
    candidate: Player,
    roster: RosterSettings,
    scorer=None,
) -> float:
    """How much adding `candidate` improves the optimal starting lineup.

    This is what makes the draft engine positionally aware: a third good RB is
    worth less than the first good TE, without hand-tuned position weights.
    """
    before = lineup_points(roster_players, roster, scorer)
    after = lineup_points([*roster_players, candidate], roster, scorer)
    return after - before


def start_sit_advice(
    roster_players: list[Player],
    roster: RosterSettings,
    threshold: float = 0.75,
    scorer=None,
) -> list[str]:
    """Differences between the current ESPN lineup and the optimal one."""
    lineup = optimize_lineup(roster_players, roster, scorer)
    optimal_ids = {p.id for p in lineup.starters}

    score = scorer or (lambda p: p.blended_points)
    notes: list[str] = []
    for a in lineup.assignments:
        if a.player is None:
            notes.append(f"{a.slot}: EMPTY -- you have no eligible player rostered.")

    benched_studs = [
        p for p in lineup.bench if p.id in optimal_ids
    ]
    for p in benched_studs:  # pragma: no cover - defensive
        notes.append(f"Start {p.name} ({p.position}).")

    # Flag close calls so you know where the decision is genuinely a coin flip.
    for a in lineup.assignments:
        if not a.player:
            continue
        alternatives = [
            b
            for b in lineup.bench
            if b.position in SLOT_ELIGIBILITY.get(a.slot, (a.slot,))
        ]
        if not alternatives:
            continue
        best_alt = max(alternatives, key=score)
        gap = a.points - float(score(best_alt))
        if gap < threshold:
            notes.append(
                f"{a.slot} is a coin flip: {a.player.name} ({a.points:.1f}) vs "
                f"{best_alt.name} ({score(best_alt):.1f}) -- only {gap:.1f} apart."
            )
    return notes
