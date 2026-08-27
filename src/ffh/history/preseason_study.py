"""Read preseason usage against the board: sleepers, and the handcuff map.

Two questions this answers that nothing else in the pipeline can.

**Sleepers.** A player is interesting when the coaching staff gave him real
volume and the market has not paid for it. Both halves matter: preseason
opportunity alone surfaces camp bodies who will be cut, and a low ADP alone
surfaces players who are cheap because they are bad. The intersection --
meaningful carries and targets, a depth-chart slot that implies a role, and a
price near the end of the draft -- is a short, checkable list.

**Handcuffs.** If our starter goes down in October, who takes the carries? That
is a depth-chart question, and the preseason is when the answer is visible: the
backup who took the goal-line work in August is the one who gets it in week 8.
We build the map now, while it is cheap, rather than bidding on it in-season.

Nothing here touches `blended_points`. Preseason production against
second-string defenses is not evidence about a starter's season, and the moment
it is allowed to move projections it will do more harm than the signal is worth.
This is a research report, and anything acted on should be written into
`config/adjustments.yaml` with a source like any other scouting note.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..models import Player
from ..sources.preseason import DepthSlot, PreseasonLine, depth_chart, preseason_lines
from ..valuation import Board

#: Below this board rank a player is already priced; sleepers live past it.
CHEAP_RANK = 110

#: Carries+targets across the preseason that reads as a real role rather than
#: mop-up. Three games at roughly four opportunities a game.
VOLUME_FLOOR = 11

#: Deepest depth-chart slot that still implies a path to snaps. Past this a
#: player needs two injuries ahead of him, which is not a draft-day thesis.
MAX_DEPTH_RANK = 3

SKILL = ("RB", "WR", "TE", "QB")


@dataclass
class Sleeper:
    player: Player
    line: PreseasonLine
    slot: DepthSlot | None
    board_rank: int
    score: float
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "name": self.player.name,
            "position": self.player.position,
            "team": self.player.pro_team,
            "board_rank": self.board_rank,
            "vorp": round(self.player.vorp, 1),
            "adp": self.player.average_draft_position,
            "score": round(self.score, 1),
            "preseason": self.line.as_dict(),
            "depth": self.slot.as_dict() if self.slot else None,
            "reasons": self.reasons,
        }


@dataclass
class Handcuff:
    starter: Player
    backup: Player
    backup_rank: int
    backup_line: PreseasonLine | None
    backup_slot: DepthSlot | None

    def as_dict(self) -> dict:
        return {
            "starter": self.starter.name,
            "starter_rank": None,
            "team": self.starter.pro_team,
            "position": self.starter.position,
            "backup": self.backup.name,
            "backup_rank": self.backup_rank,
            "backup_adp": self.backup.average_draft_position,
            "backup_preseason_opportunities": (
                self.backup_line.opportunities if self.backup_line else 0
            ),
        }


def _ranked(board: Board) -> list[Player]:
    return sorted(board.players, key=lambda p: p.vorp, reverse=True)


def find_sleepers(
    board: Board,
    limit: int = 20,
    cheap_rank: int = CHEAP_RANK,
    volume_floor: int = VOLUME_FLOOR,
    max_depth_rank: int = MAX_DEPTH_RANK,
) -> list[Sleeper]:
    """Cheap players the coaching staff used *and* who have a path to snaps.

    Both conditions are load-bearing, and the first version of this had only
    the volume half. Ranking on preseason opportunities alone returns a list of
    RB4s: teams hand the ball off in the fourth quarter of August games, so
    raw carries measure garbage time, not intent. Kaytron Allen led the league
    at 18 opportunities a game and is his team's fifth back.

    So a depth-chart slot is a hard filter rather than a bonus -- a player with
    nobody to pass is not a sleeper at any volume -- and volume is scored
    relative to what his own position typically sees, so receivers and tight
    ends compete on the same scale as backs instead of being crowded out.
    """
    lines = preseason_lines(config=None)
    slots = depth_chart(config=None)
    if not lines:
        return []

    ranked = _ranked(board)
    rank_of = {p.id: i + 1 for i, p in enumerate(ranked)}

    # Position baselines, from the players who actually appeared. Median rather
    # than mean: the tail of fourth-quarter workhorses is exactly the thing we
    # do not want setting the scale.
    by_pos: dict[str, list[float]] = {}
    for player in board.players:
        line = lines.get(int(player.id))
        if line and line.games and player.position in SKILL:
            by_pos.setdefault(player.position, []).append(
                line.opportunities / line.games
            )
    baseline: dict[str, float] = {}
    for pos, values in by_pos.items():
        values.sort()
        baseline[pos] = max(values[len(values) // 2], 0.5)

    out: list[Sleeper] = []
    for player in ranked:
        rank = rank_of[player.id]
        if rank <= cheap_rank or player.position not in SKILL:
            continue
        line = lines.get(int(player.id))
        if line is None or not line.games or line.opportunities < volume_floor:
            continue

        slot = slots.get(int(player.id))
        # Hard filter: no plausible path to snaps, not a sleeper.
        if slot is None or slot.rank > max_depth_rank:
            continue

        reasons: list[str] = []
        per_game = line.opportunities / line.games
        share = per_game / baseline.get(player.position, 1.0)

        # Volume, but as a multiple of the positional norm.
        score = min(share, 3.0) * 14.0
        reasons.append(
            f"{line.opportunities} opportunities in {line.games} games "
            f"({per_game:.1f}/gm, {share:.1f}x the {player.position} norm)"
        )

        # The depth chart is the spine of the score, not a garnish.
        depth_points = {1: 40.0, 2: 26.0, 3: 12.0}
        score += depth_points.get(slot.rank, 0.0)
        reasons.append(f"{slot.position}{slot.rank} on his team's depth chart")

        if slot.climb > 0:
            score += 12.0 * slot.climb
            reasons.append(f"climbed {slot.climb} on the chart in the last month")
        elif slot.climb < 0:
            score += 8.0 * slot.climb
            reasons.append(f"slipped {-slot.climb} on the chart in the last month")

        if line.tds >= 2:
            score += 7.0
            reasons.append(f"{line.tds} preseason touchdowns")

        # Receiving usage from a back, or heavy target share from a receiver,
        # survives a change in game script better than carries do.
        if line.targets >= 6:
            score += 6.0
            reasons.append(f"{line.targets} targets -- used in the passing game")

        # The cheaper he is, the more the same evidence is worth.
        score += min((rank - cheap_rank) / 14.0, 15.0)

        out.append(
            Sleeper(
                player=player,
                line=line,
                slot=slot,
                board_rank=rank,
                score=score,
                reasons=reasons,
            )
        )

    out.sort(key=lambda s: s.score, reverse=True)
    return out[:limit]


def handcuff_map(board: Board, top_n: int = 24) -> list[Handcuff]:
    """For each early-round RB, the back who inherits the job."""
    slots = depth_chart(config=None)
    lines = preseason_lines(config=None)
    if not slots:
        return []

    ranked = _ranked(board)
    rank_of = {p.id: i + 1 for i, p in enumerate(ranked)}
    by_id = {int(p.id): p for p in board.players}

    # team -> [(rank, player)] for running backs, from the live chart
    chart: dict[str, list[tuple[int, int]]] = {}
    for pid, slot in slots.items():
        if slot.position != "RB":
            continue
        chart.setdefault(slot.team, []).append((slot.rank, pid))
    for rows in chart.values():
        rows.sort()

    out: list[Handcuff] = []
    for player in ranked:
        if player.position != "RB" or len(out) >= top_n:
            continue
        slot = slots.get(int(player.id))
        if slot is None or slot.rank != 1:
            continue
        rows = chart.get(slot.team) or []
        backup_id = next((pid for rank, pid in rows if rank == 2), None)
        backup = by_id.get(backup_id) if backup_id else None
        if backup is None:
            continue
        out.append(
            Handcuff(
                starter=player,
                backup=backup,
                backup_rank=rank_of.get(backup.id, 999),
                backup_line=lines.get(int(backup.id)),
                backup_slot=slots.get(int(backup.id)),
            )
        )
    return out


def render(sleepers: list[Sleeper], cuffs: list[Handcuff]) -> str:
    lines = [
        "Preseason usage -- what the coaches actually did in August",
        "=" * 72,
        "",
        "Preseason production is not evidence about a starter's season. It is the",
        "only public evidence about a backup's role, which is what these are.",
        "",
        "SLEEPERS -- real volume, cheap on the board",
        "-" * 72,
    ]
    if not sleepers:
        lines.append("  (no preseason data available)")
    for s in sleepers:
        adp = s.player.average_draft_position or 0
        lines.append(
            f"  {s.player.name:<24}{s.player.position:<4}{s.player.pro_team:<5}"
            f"board #{s.board_rank:<4} adp {adp:>5.0f}"
        )
        for r in s.reasons:
            lines.append(f"        - {r}")
    lines.append("")
    lines.append("HANDCUFF MAP -- who inherits the job")
    lines.append("-" * 72)
    if not cuffs:
        lines.append("  (no depth chart available)")
    for c in cuffs:
        opp = c.backup_line.opportunities if c.backup_line else 0
        lines.append(
            f"  {c.starter.name:<22} -> {c.backup.name:<22}"
            f"board #{c.backup_rank:<4} {opp:>3} preseason opps"
        )
    return "\n".join(lines)
