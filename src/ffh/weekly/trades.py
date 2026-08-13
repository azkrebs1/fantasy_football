"""Trade discovery.

A trade only happens if the other manager also thinks they won it. So ffh
searches for *mutually* beneficial swaps: packages where both teams' optimal
starting lineups improve. That usually means trading from a position where
you're deep into a position where you're thin, against a team whose imbalance
mirrors yours.

Value is measured the same way as everywhere else -- change in optimal starting
lineup points -- so it automatically understands that your RB4 is nearly
worthless to you and possibly an RB1 for someone else.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations

from ..config import Config, load_config
from ..models import FantasyTeam, Player, RosterSettings
from .lineup import lineup_points


@dataclass
class TradeProposal:
    partner: FantasyTeam
    give: list[Player] = field(default_factory=list)
    receive: list[Player] = field(default_factory=list)
    my_gain: float = 0.0
    their_gain: float = 0.0

    @property
    def fairness(self) -> float:
        """How balanced the win-win is; 1.0 = both sides gain equally."""
        total = self.my_gain + self.their_gain
        if total <= 0:
            return 0.0
        return 1.0 - abs(self.my_gain - self.their_gain) / total

    def describe(self) -> str:
        give = ", ".join(f"{p.name} ({p.position})" for p in self.give)
        recv = ", ".join(f"{p.name} ({p.position})" for p in self.receive)
        return (
            f"With {self.partner.name}: send {give}  ->  get {recv}\n"
            f"    you {self.my_gain:+.1f} / them {self.their_gain:+.1f} "
            f"starting-lineup pts (balance {self.fairness:.0%})"
        )

    def as_dict(self) -> dict:
        return {
            "partner": self.partner.name,
            "partner_id": self.partner.id,
            "give": [{"name": p.name, "position": p.position, "id": p.id} for p in self.give],
            "receive": [
                {"name": p.name, "position": p.position, "id": p.id} for p in self.receive
            ],
            "my_gain": round(self.my_gain, 2),
            "their_gain": round(self.their_gain, 2),
            "fairness": round(self.fairness, 3),
        }


def _packages(roster: list[Player], max_size: int, pool: int) -> list[tuple[Player, ...]]:
    """Candidate packages, drawn from a team's most valuable tradeable players."""
    ranked = sorted(roster, key=lambda p: p.blended_points, reverse=True)[:pool]
    out: list[tuple[Player, ...]] = []
    for size in range(1, max_size + 1):
        out.extend(combinations(ranked, size))
    return out


def find_trades(
    my_team: FantasyTeam,
    other_teams: list[FantasyTeam],
    roster: RosterSettings,
    config: Config | None = None,
    max_per_side: int = 2,
    pool: int = 10,
    top_n: int = 12,
    scorer=None,
) -> list[TradeProposal]:
    cfg = config or load_config()
    min_edge = float(cfg.get("weekly.trade_min_edge", 5.0))

    my_base = lineup_points(my_team.roster, roster, scorer)
    proposals: list[TradeProposal] = []

    for partner in other_teams:
        their_base = lineup_points(partner.roster, roster, scorer)
        my_packages = _packages(my_team.roster, max_per_side, pool)
        their_packages = _packages(partner.roster, max_per_side, pool)

        for give in my_packages:
            for receive in their_packages:
                # Lopsided player counts leave someone with a roster-spot problem.
                if abs(len(give) - len(receive)) > 1:
                    continue

                my_after = lineup_points(
                    [p for p in my_team.roster if p.id not in {g.id for g in give}]
                    + list(receive),
                    roster,
                    scorer,
                )
                their_after = lineup_points(
                    [p for p in partner.roster if p.id not in {r.id for r in receive}]
                    + list(give),
                    roster,
                    scorer,
                )
                my_gain = my_after - my_base
                their_gain = their_after - their_base

                if my_gain < min_edge or their_gain <= 0:
                    continue
                proposals.append(
                    TradeProposal(
                        partner=partner,
                        give=list(give),
                        receive=list(receive),
                        my_gain=my_gain,
                        their_gain=their_gain,
                    )
                )

    # Prefer big wins for you, but break ties toward trades they'd actually take.
    proposals.sort(key=lambda t: (t.my_gain + 0.5 * t.their_gain), reverse=True)

    # De-duplicate near-identical packages so the list stays readable.
    seen: set[tuple] = set()
    unique: list[TradeProposal] = []
    for t in proposals:
        key = (
            t.partner.id,
            tuple(sorted(p.id for p in t.give)),
            tuple(sorted(p.id for p in t.receive)),
        )
        if key in seen:
            continue
        seen.add(key)
        unique.append(t)
        if len(unique) >= top_n:
            break
    return unique


def evaluate_trade(
    my_team: FantasyTeam,
    partner: FantasyTeam,
    give_names: list[str],
    receive_names: list[str],
    roster: RosterSettings,
    scorer=None,
) -> TradeProposal | None:
    """Score a specific trade someone offered you."""
    def find(team: FantasyTeam, name: str) -> Player | None:
        key = "".join(c for c in name.lower() if c.isalnum())
        return next(
            (
                p
                for p in team.roster
                if key in "".join(c for c in p.name.lower() if c.isalnum())
            ),
            None,
        )

    give = [p for p in (find(my_team, n) for n in give_names) if p]
    receive = [p for p in (find(partner, n) for n in receive_names) if p]
    if len(give) != len(give_names) or len(receive) != len(receive_names):
        return None

    my_base = lineup_points(my_team.roster, roster, scorer)
    their_base = lineup_points(partner.roster, roster, scorer)
    my_after = lineup_points(
        [p for p in my_team.roster if p.id not in {g.id for g in give}] + receive,
        roster,
        scorer,
    )
    their_after = lineup_points(
        [p for p in partner.roster if p.id not in {r.id for r in receive}] + give,
        roster,
        scorer,
    )
    return TradeProposal(
        partner=partner,
        give=give,
        receive=receive,
        my_gain=my_after - my_base,
        their_gain=their_after - their_base,
    )
