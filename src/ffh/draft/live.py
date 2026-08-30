"""Live draft tracking.

Two ways to know what's been picked:

* **espn**   -- poll the league's draft detail view. Zero effort, but ESPN's
               draft room can lag a few seconds behind the actual pick.
* **manual** -- you (or the UI) log each pick locally. Always available, works
               for offline/in-person drafts and for mocking scenarios.

Both produce the same `DraftState`, so the recommendation engine doesn't care
which one you use. The manual log is also the override: anything logged there
wins, so you can correct ESPN if it misreports.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..config import PROJECT_ROOT, Config, load_config
from ..espn.client import ESPNClient, ESPNError
from ..valuation import Board
from .engine import DraftPick, DraftState
from .keepers import evaluate_keepers, kept_player_ids, pick_number

log = logging.getLogger(__name__)

DRAFT_LOG = PROJECT_ROOT / "data" / "draft_log.json"


# --- manual log -------------------------------------------------------------
def load_manual_log(path: Path | None = None) -> list[DraftPick]:
    p = path or DRAFT_LOG
    if not p.exists():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        log.warning("draft log at %s is unreadable; starting empty", p)
        return []
    return [DraftPick(**entry) for entry in raw.get("picks", [])]


def save_manual_log(picks: list[DraftPick], path: Path | None = None) -> None:
    p = path or DRAFT_LOG
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(
        json.dumps({"picks": [asdict(x) for x in picks]}, indent=2), encoding="utf-8"
    )


def log_pick(
    board: Board,
    player_name: str,
    team_id: int | str,
    path: Path | None = None,
) -> DraftPick | None:
    picks = load_manual_log(path)
    player = board.by_name(player_name)
    if player is None:
        return None
    pick = DraftPick(
        overall=len(picks) + 1,
        team_id=team_id,
        player_id=player.id,
        player_name=player.name,
    )
    picks.append(pick)
    save_manual_log(picks, path)
    return pick


def undo_pick(path: Path | None = None) -> DraftPick | None:
    picks = load_manual_log(path)
    if not picks:
        return None
    removed = picks.pop()
    save_manual_log(picks, path)
    return removed


def reset_log(path: Path | None = None) -> None:
    save_manual_log([], path)


# --- espn sync --------------------------------------------------------------
@dataclass
class DraftMeta:
    """Everything ESPN knows about the draft's shape, before a pick is made."""

    teams: int
    rounds: int
    slots: dict[int, int]                    # team id -> draft slot (1-indexed)
    snake: bool = True
    in_progress: bool = False
    completed: bool = False
    # (team id, round, overall pick) that ESPN has reserved for a keeper.
    reserved_keepers: list[tuple[int, int, int]] = field(default_factory=list)
    pick_owner: dict[int, int] = field(default_factory=dict)

    def slot_of(self, team_id: int | None) -> int | None:
        return self.slots.get(int(team_id)) if team_id is not None else None

    def picks_for(self, team_id: int | None) -> list[int]:
        """Every overall pick a team owns, per ESPN's own schedule.

        This is the only trade-aware source of pick ownership we have. Snake
        math from a draft slot is right only for a team that has traded
        nothing -- and in this league ESPN already shows picks that have
        changed hands. Returns [] when the schedule is unreadable, so callers
        can fall back to slot math.
        """
        if team_id is None:
            return []
        tid = int(team_id)
        return sorted(o for o, owner in self.pick_owner.items() if owner == tid)


def draft_meta_from_espn(client: ESPNClient) -> DraftMeta | None:
    """Read the draft schedule: size, rounds, slot order, keeper reservations.

    ESPN publishes the *entire* pick schedule before the draft starts, as
    placeholder rows with ``playerId: -1``. That's a gift -- it gives us the
    exact slot order and any keeper-reserved picks well in advance -- but it
    also means pick rows cannot be taken at face value as picks that happened.
    """
    data = client.draft_detail(use_cache=False)
    detail = data.get("draftDetail", {}) or {}
    rows = detail.get("picks", []) or []
    if not rows:
        return None

    first_round = sorted(
        (r for r in rows if int(r.get("roundId") or 0) == 1),
        key=lambda r: int(r.get("roundPickNumber") or 0),
    )
    slots = {
        int(r["teamId"]): i + 1 for i, r in enumerate(first_round) if r.get("teamId")
    }
    if not slots:
        order = data.get("settings", {}).get("draftSettings", {}).get("pickOrder") or []
        slots = {int(t): i + 1 for i, t in enumerate(order)}

    teams = len(slots) or len(first_round)
    rounds = max((int(r.get("roundId") or 0) for r in rows), default=0)

    # Snake if round 2 runs in the reverse order of round 1.
    second = sorted(
        (r for r in rows if int(r.get("roundId") or 0) == 2),
        key=lambda r: int(r.get("roundPickNumber") or 0),
    )
    snake = True
    if second and first_round:
        snake = [r["teamId"] for r in second] == [
            r["teamId"] for r in reversed(first_round)
        ]

    reserved = [
        (int(r["teamId"]), int(r.get("roundId") or 0), int(r.get("overallPickNumber") or 0))
        for r in rows
        if (r.get("keeper") or r.get("reservedForKeeper")) and r.get("teamId")
    ]
    reserved.sort(key=lambda x: x[2])

    pick_owner: dict[int, int] = {}
    for r in rows:
        overall = int(r.get("overallPickNumber") or 0)
        if overall > 0 and r.get("teamId"):
            pick_owner[overall] = int(r["teamId"])

    # Every row that disagrees with snake math is a pick that changed hands.
    # Worth saying out loud: it is the difference between knowing when we're
    # on the clock and guessing.
    if slots and teams:
        traded = [
            o
            for o, owner in sorted(pick_owner.items())
            if slots.get(owner) is not None
            and pick_number(_round_of(o, teams), slots[owner], teams, snake) != o
        ]
        if traded:
            log.info(
                "%d picks have changed hands per ESPN's schedule: %s",
                len(traded),
                ", ".join(str(o) for o in traded[:12]),
            )

    return DraftMeta(
        teams=teams,
        rounds=rounds,
        slots=slots,
        snake=snake,
        in_progress=bool(detail.get("inProgress")),
        completed=bool(detail.get("drafted")),
        reserved_keepers=reserved,
        pick_owner=pick_owner,
    )


def _round_of(overall: int, teams: int) -> int:
    return (overall - 1) // teams + 1


def picks_from_espn(client: ESPNClient) -> tuple[list[DraftPick], dict[int, int], bool]:
    """Returns (picks actually made, team_id -> draft slot, draft_in_progress)."""
    data = client.draft_detail(use_cache=False)
    detail = data.get("draftDetail", {}) or {}

    picks: list[DraftPick] = []
    for raw in detail.get("picks", []) or []:
        player_id = raw.get("playerId")
        # ESPN seeds the full schedule with playerId -1 placeholders. Counting
        # those as picks makes an undrafted league look completely drafted.
        if player_id is None or int(player_id) <= 0:
            continue
        picks.append(
            DraftPick(
                overall=int(raw.get("overallPickNumber") or 0),
                team_id=raw.get("teamId"),
                player_id=int(player_id),
                round_no=int(raw.get("roundId") or 0),
                keeper=bool(raw.get("keeper") or raw.get("reservedForKeeper")),
            )
        )
    picks.sort(key=lambda p: p.overall)

    meta = draft_meta_from_espn(client)
    slots = meta.slots if meta else {}
    in_progress = bool(detail.get("inProgress"))
    return picks, slots, in_progress


def _seed_keeper_rosters(state, board, cfg, client, verdicts, counted: set[int]) -> None:
    """Put each team's keeper onto that team's roster -- ours included.

    A keeper is a player you already own. Two things follow, and before
    2026-08-28 neither happened:

    * He fills one of that team's starting slots, so a team that kept a
      receiver needs one fewer. Without this the field's positional demand is
      overstated and every survival estimate drifts with it.
    * If the team is *us*, he belongs in `state.my_roster` from pick 1. He is
      not in `picks` -- ESPN has only reserved the pick, not spent it -- so
      the ordinary pick loop never sees him, and the engine spent the whole
      pre-draft thinking we owned nothing. That directly mispriced our first
      pick: the roster-aware plan did not know we already held an RB.

    `counted` holds players already tallied from real pick rows, so a keeper
    is not double-counted once ESPN starts publishing him as an ordinary row.

    Never fatal: if the team list is unavailable we lose resolution on
    positional need rather than failing the draft state.
    """
    if client is None or not verdicts:
        return
    try:
        from ..league import load_teams

        from .keepers import resolve_team_ids

        teams = load_teams(client, board, cfg)
        ids = resolve_team_ids([v.entry for v in verdicts], teams, cfg)
    except Exception as exc:  # noqa: BLE001 - resolution is best-effort
        log.info("team list unavailable for keeper seeding (%s)", exc)
        return

    mine = int(cfg.my_team_id) if cfg.my_team_id is not None else None
    for i, v in enumerate(verdicts):
        tid = ids.get(i)
        if v.player is None or tid is None or v.player.id in counted:
            continue
        counted.add(v.player.id)
        counts = state.team_positions.setdefault(tid, {})
        counts[v.player.position] = counts.get(v.player.position, 0) + 1
        if mine is not None and tid == mine:
            if all(p.id != v.player.id for p in state.my_roster):
                state.my_roster.append(v.player)


def build_state(
    board: Board,
    config: Config | None = None,
    client: ESPNClient | None = None,
    source: str = "auto",
) -> DraftState:
    """Assemble the current draft state from whichever source is live."""
    cfg = config or load_config()
    teams = cfg.num_teams
    rounds = int(cfg.get("draft.rounds", 15))
    my_slot = int(cfg.get("draft.my_slot") or 1)
    snake = str(cfg.get("draft.type", "snake")).lower() == "snake"
    my_team_id = cfg.my_team_id

    espn_picks: list[DraftPick] = []
    slots: dict[int, int] = {}
    espn_meta: DraftMeta | None = None
    if source in ("auto", "espn") and client is not None:
        try:
            espn_picks, slots, _ = picks_from_espn(client)
            meta = draft_meta_from_espn(client)
            if meta:
                espn_meta = meta
                # ESPN's own schedule beats anything hand-entered in config --
                # league size, round count and slot order all come from there.
                teams = meta.teams or teams
                rounds = meta.rounds or rounds
                snake = meta.snake
        except ESPNError as exc:
            log.info("ESPN draft detail unavailable (%s); using manual log", exc)

    manual_picks = load_manual_log()

    # Manual log wins when it has more information -- it's the human override.
    picks = manual_picks if len(manual_picks) >= len(espn_picks) else espn_picks

    if my_team_id is not None and my_team_id in slots:
        my_slot = slots[my_team_id]

    state = DraftState(
        teams=teams, rounds=rounds, my_slot=my_slot, snake=snake, picks=picks
    )

    # Which picks are *ours* comes from ESPN's schedule, not from snake math off
    # a slot: a traded pick makes slot math silently wrong, and every survival
    # probability in the engine is measured against `target_pick()`.
    if espn_meta is not None:
        owned = espn_meta.picks_for(my_team_id)
        if owned:
            # Drop the picks ESPN has reserved for our own keeper. They are
            # ours, but we never get to choose with them -- the keeper is
            # assigned there. Leaving them in costs twice over: the engine
            # plans a selection we will not make, and every "will he last?"
            # question between the pick before and the pick after is measured
            # against a turn that never happens, so the survival window is too
            # short exactly where the gap is longest. We hold 17 picks and make
            # 16 selections; pick 93 is Etienne.
            reserved = {
                o for t, _r, o in espn_meta.reserved_keepers
                if my_team_id is not None and t == my_team_id
            }
            usable = [o for o in owned if o not in reserved]
            state.own_picks = usable or owned

    # Keepers are off the board before pick 1.
    verdicts = []
    if cfg.get("keepers.enabled", True):
        try:
            verdicts = evaluate_keepers(board, cfg)
            state.taken_ids |= kept_player_ids(verdicts)
        except Exception as exc:  # noqa: BLE001
            log.warning("keeper parsing failed: %s", exc)

    # Who owns each remaining pick, so the survival simulation knows which
    # manager is actually on the clock between now and our turn.
    if espn_meta is not None and espn_meta.pick_owner:
        state.pick_owner = dict(espn_meta.pick_owner)

    counted: set[int] = set()
    for pick in picks:
        if pick.player_id:
            state.taken_ids.add(int(pick.player_id))
            # What every team already holds, by position. The survival
            # simulation reads this so a team that is full at a position stops
            # competing for it -- see `simulate_availability`.
            p = board.by_id(int(pick.player_id))
            if p and pick.team_id is not None:
                try:
                    tid = int(pick.team_id)
                except (TypeError, ValueError):
                    tid = None
                if tid is not None:
                    counted.add(p.id)
                    counts = state.team_positions.setdefault(tid, {})
                    counts[p.position] = counts.get(p.position, 0) + 1
            if my_team_id is not None and pick.team_id == my_team_id and p:
                state.my_roster.append(p)

    # A keeper is already ON that team's roster, so it fills one of their
    # starting slots. Without this a team that kept a receiver still reads as
    # needing two, which overstates receiver demand in the picks ahead of us
    # and, through `team_positions`, in every survival estimate. Runs AFTER
    # the pick loop so `counted` can suppress the double count once ESPN
    # starts publishing keepers as ordinary pick rows.
    if verdicts:
        try:
            _seed_keeper_rosters(state, board, cfg, client, verdicts, counted)
        except Exception as exc:  # noqa: BLE001 - never fatal
            log.info("keeper roster seeding skipped: %s", exc)

    # If we're tracking manually and don't know team ids, infer my picks by slot.
    if not state.my_roster and picks:
        my_pick_numbers = set(state.my_pick_numbers())
        for pick in picks:
            if pick.overall in my_pick_numbers and pick.player_id:
                p = board.by_id(int(pick.player_id))
                if p:
                    state.my_roster.append(p)

    return state
