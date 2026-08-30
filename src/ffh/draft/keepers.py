"""Keeper valuation.

A keeper is only good if the player is worth more than whatever you'd get with
the pick you're giving up. So:

    surplus = value(player) - value(the player you'd expect at that pick)

Everything hinges on `expected_value_at_pick`, which reads the ADP-ordered board
to answer "who is realistically still on the table at pick 37?".
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import yaml

from ..config import CONFIG_DIR, Config, load_config
from ..models import Player
from ..valuation import Board, _norm

log = logging.getLogger(__name__)


@dataclass
class KeeperEntry:
    team: str
    player_name: str
    drafted_round: int | None
    years_kept: int = 0
    cost_round_override: int | None = None
    is_me: bool = False
    # Optional explicit ESPN team id. Names get changed days before a draft;
    # ids do not. See `resolve_team_ids`.
    team_id: int | None = None


@dataclass
class KeeperVerdict:
    entry: KeeperEntry
    player: Player | None
    cost_round: int | None
    cost_pick: int | None
    player_value: float
    pick_value: float
    surplus: float
    eligible: bool
    reason: str

    @property
    def recommendation(self) -> str:
        if not self.eligible:
            return "INELIGIBLE"
        if self.surplus >= 25:
            return "STRONG KEEP"
        if self.surplus >= 8:
            return "KEEP"
        if self.surplus >= -5:
            return "TOSS-UP"
        return "DO NOT KEEP"


def pick_number(round_no: int, slot: int, teams: int, snake: bool = True) -> int:
    """1-indexed overall pick number for (round, draft slot)."""
    round_no = max(1, round_no)
    slot = max(1, min(slot, teams))
    if snake and round_no % 2 == 0:
        slot = teams - slot + 1
    return (round_no - 1) * teams + slot


def load_keeper_entries(path: Any = None) -> list[KeeperEntry]:
    p = path or CONFIG_DIR / "keepers.yaml"
    if not p.exists():
        return []
    raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}

    entries: list[KeeperEntry] = []
    for team_block in raw.get("teams") or []:
        if not isinstance(team_block, dict):
            continue
        team = team_block.get("team")
        if not team:
            continue
        is_me = bool(team_block.get("is_me"))
        team_id = team_block.get("team_id")
        for keep in team_block.get("keeps") or []:
            if not isinstance(keep, dict) or not keep.get("player"):
                continue
            entries.append(
                KeeperEntry(
                    team=str(team),
                    player_name=str(keep["player"]),
                    drafted_round=keep.get("drafted_round"),
                    years_kept=int(keep.get("years_kept", 0) or 0),
                    cost_round_override=keep.get("cost_round"),
                    is_me=is_me,
                    team_id=int(team_id) if team_id is not None else None,
                )
            )
    return entries


def resolve_team_ids(
    entries: list[KeeperEntry], teams, config: Config
) -> dict[int, int]:
    """entry index -> ESPN team id, by id first and name only as a fallback.

    Team *ids* are stable in this league; team *names* are not, and managers
    rename in the days before a draft. On 2026-08-28 our own team went from
    "hAberZ" to "hAZy ipa" a few hours before the draft, and every call site
    that mapped `entry.team` through a name dictionary silently dropped our
    declaration -- which meant our keeper was correctly taken off the board
    but was NOT counted onto our roster, so the engine thought we still needed
    two starting running backs when we already owned one.

    Resolution order: an explicit `team_id` in keepers.yaml, then `is_me`
    against the configured team id, then a case-folded name match. Anything
    still unresolved is logged loudly rather than dropped in silence -- a
    keeper that vanishes quietly is the worst possible failure here.
    """
    by_name = {}
    for t in teams or []:
        by_name[str(t.name).strip().lower()] = t.id
    known = {t.id for t in teams or []}

    out: dict[int, int] = {}
    for i, entry in enumerate(entries):
        tid = None
        if entry.team_id is not None and (not known or entry.team_id in known):
            tid = entry.team_id
        elif entry.is_me and config.my_team_id is not None:
            tid = int(config.my_team_id)
        else:
            tid = by_name.get(entry.team.strip().lower())
        if tid is None:
            log.warning(
                "keeper entry for team %r (%s) matches no ESPN team -- it will "
                "be off the board but not counted onto anyone's roster. Add a "
                "`team_id:` to config/keepers.yaml, or fix the name.",
                entry.team, entry.player_name,
            )
            continue
        out[i] = int(tid)
    return out


def keeper_cost_round(entry: KeeperEntry, config: Config) -> int | None:
    """Which round's pick this keeper burns, per the league's keeper rule."""
    if entry.cost_round_override is not None:
        return int(entry.cost_round_override)

    rule = str(config.get("keepers.cost_rule", "round_drafted"))
    undrafted = int(config.get("keepers.undrafted_keeper_round", 10))
    penalty = int(config.get("keepers.round_penalty", 1))
    rounds = int(config.get("draft.rounds", 15))

    base = entry.drafted_round if entry.drafted_round is not None else undrafted

    if rule == "none":
        return None
    if rule == "fixed_round":
        return int(config.get("keepers.fixed_round", undrafted))
    if rule == "round_drafted_minus":
        return max(1, min(rounds, base - penalty))
    return max(1, min(rounds, base))


def expected_value_at_pick(board: Board, pick_no: int, position: str | None = None) -> float:
    """VORP of the player you'd realistically land at a given overall pick.

    Uses ADP where ESPN provides it and falls back to our own ranking, then
    averages a small window around the pick so one outlier doesn't swing it.
    """
    pool = [p for p in board.players if position is None or p.position == position]
    if not pool:
        return 0.0

    def sort_key(p: Player) -> float:
        if p.average_draft_position:
            return p.average_draft_position
        # No ADP -> place them by our own ranking, pushed slightly later.
        return 1000.0 - p.vorp

    ordered = sorted(pool, key=sort_key)
    idx = max(0, min(len(ordered) - 1, pick_no - 1))
    window = ordered[max(0, idx - 2) : idx + 3] or [ordered[idx]]
    return sum(p.vorp for p in window) / len(window)


def evaluate_keepers(
    board: Board,
    config: Config | None = None,
    entries: list[KeeperEntry] | None = None,
    team_slots: dict[str, int] | None = None,
) -> list[KeeperVerdict]:
    """Value every declared keeper against the pick it costs.

    `team_slots` maps team name -> draft slot. Pass it when the draft order is
    known (`ffh draft order` reads it from ESPN) so each keeper is priced
    against the pick that team actually holds, rather than a mid-round guess.
    """
    cfg = config or load_config()
    entries = entries if entries is not None else load_keeper_entries()
    # The board knows the real league size from ESPN's settings; config can drift.
    teams = (board.roster.teams if board.roster else 0) or cfg.num_teams
    snake = str(cfg.get("draft.type", "snake")).lower() == "snake"
    max_years = cfg.get("keepers.max_consecutive_years")
    slot_by_team = {k.strip().lower(): v for k, v in (team_slots or {}).items()}

    verdicts: list[KeeperVerdict] = []
    for entry in entries:
        player = board.by_name(entry.player_name)
        cost_round = keeper_cost_round(entry, cfg)

        eligible, reason = True, "eligible"
        if max_years is not None and entry.years_kept >= int(max_years):
            eligible = False
            reason = f"already kept {entry.years_kept} consecutive seasons (max {max_years})"
        if player is None:
            reason = f"'{entry.player_name}' not found in the ESPN player pool"

        # Which pick does the keeping team actually spend? Use their real draft
        # slot when we know it; otherwise the middle of the round, which is the
        # right expectation for an unknown slot.
        slot = slot_by_team.get(entry.team.strip().lower()) or teams // 2
        if entry.is_me and cfg.get("draft.my_slot"):
            slot = int(cfg.get("draft.my_slot"))

        if cost_round is None:
            cost_pick, pick_value = None, 0.0
        else:
            cost_pick = pick_number(cost_round, slot, teams, snake)
            pick_value = expected_value_at_pick(board, cost_pick)

        player_value = player.vorp if player else 0.0
        verdicts.append(
            KeeperVerdict(
                entry=entry,
                player=player,
                cost_round=cost_round,
                cost_pick=cost_pick,
                player_value=round(player_value, 1),
                pick_value=round(pick_value, 1),
                surplus=round(player_value - pick_value, 1),
                eligible=eligible and player is not None,
                reason=reason,
            )
        )

    verdicts.sort(key=lambda v: v.surplus, reverse=True)
    return verdicts


def kept_player_ids(verdicts: list[KeeperVerdict], only_confirmed: bool = True) -> set[int]:
    """Player ids that will be off the board on draft day."""
    ids: set[int] = set()
    for v in verdicts:
        if v.player is None:
            continue
        if only_confirmed or v.recommendation in ("KEEP", "STRONG KEEP"):
            ids.add(v.player.id)
    return ids


def keeper_report(verdicts: list[KeeperVerdict]) -> str:
    if not verdicts:
        return (
            "No keepers configured yet. Fill in config/keepers.yaml -- this is the "
            "one input the ESPN API can't give us."
        )
    lines = [
        f"{'PLAYER':<24}{'TEAM':<18}{'COST':<8}{'VALUE':>8}{'PICK':>8}{'SURPLUS':>9}  VERDICT",
        "-" * 92,
    ]
    for v in verdicts:
        cost = f"R{v.cost_round}" if v.cost_round else "free"
        lines.append(
            f"{v.entry.player_name:<24}{v.entry.team[:17]:<18}{cost:<8}"
            f"{v.player_value:>8.1f}{v.pick_value:>8.1f}{v.surplus:>9.1f}  "
            f"{v.recommendation}"
        )
        if not v.eligible:
            lines.append(f"{'':<24}^ {v.reason}")
    return "\n".join(lines)
