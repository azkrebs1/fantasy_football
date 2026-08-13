"""Local web UI backend.

Runs on your machine, talks to ESPN read-only, and never exposes your cookies
to the page. The board is expensive to build (a few hundred players re-scored
and re-ranked), so it's memoized with a short TTL and invalidated whenever you
change config or log a pick.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import CONFIG_DIR, load_config, reload_config
from .espn.client import ESPNClient, ESPNError

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent / "web"
app = FastAPI(title="ffh", docs_url="/api/docs")

_board_cache: dict[str, Any] = {"board": None, "at": 0.0}
BOARD_TTL = 600

# `ffh serve --demo` sets this so the whole UI is browsable on synthetic data
# before a league is configured. Nothing here touches the network.
DEMO = os.getenv("FFH_DEMO") == "1"


def _apply_demo_defaults(cfg):
    """Demo mode has no league.yaml to read, so fill in the gaps that would
    otherwise make the UI look broken rather than empty."""
    cfg.raw.setdefault("data", {})["use_sleeper"] = False
    draft = cfg.raw.setdefault("draft", {})
    # Slot 1 makes every survival probability 100% and demonstrates nothing.
    if not draft.get("my_slot"):
        draft["my_slot"] = 4
    cfg.raw.setdefault("league", {}).setdefault("my_team_id", 1)
    return cfg


def _cfg(fresh: bool = False):
    """The config every route should use — demo defaults applied consistently."""
    cfg = reload_config() if fresh else load_config()
    return _apply_demo_defaults(cfg) if DEMO else cfg


def _client(cfg):
    if DEMO:
        from .testing import FakeESPNClient

        return FakeESPNClient(cfg)
    return ESPNClient(cfg)


def get_board(force: bool = False):
    from .valuation import build_board

    now = time.time()
    if (
        not force
        and _board_cache["board"] is not None
        and now - _board_cache["at"] < BOARD_TTL
    ):
        return _board_cache["board"]

    cfg = _cfg(fresh=True)
    if DEMO:
        board = build_board(cfg, client=_client(cfg), player_limit=400)
    else:
        board = build_board(cfg, use_cache=not force)
    _board_cache.update({"board": board, "at": now})
    return board


def invalidate() -> None:
    _board_cache.update({"board": None, "at": 0.0})


def _player_dict(p) -> dict:
    return {
        "id": p.id,
        "name": p.name,
        "position": p.position,
        "team": p.pro_team,
        "tier": p.tier,
        "projected": p.blended_points,
        "vorp": p.vorp,
        "stdev": p.stdev,
        "adp": p.average_draft_position,
        "injury": p.injury_status,
        "percent_owned": round(p.percent_owned, 1),
        "note": p.adjustment_note,
    }


# --- status -----------------------------------------------------------------
@app.get("/api/status")
def status() -> dict:
    cfg = _cfg(fresh=True)
    out: dict[str, Any] = {
        "league_id": cfg.league_id,
        "season": cfg.season,
        "teams": cfg.num_teams,
        "ppr": cfg.ppr,
        "my_team_id": cfg.my_team_id,
        "my_slot": cfg.get("draft.my_slot"),
        "draft_type": cfg.get("draft.type"),
        "draft_date": cfg.get("draft.date"),
        "keepers_enabled": cfg.get("keepers.enabled"),
        "missing": cfg.missing_required(),
        "demo": DEMO,
    }
    if DEMO:
        out["espn"] = {"ok": True, "league_name": "Demo league (synthetic data)"}
    elif cfg.league_id is not None:
        try:
            with _client(cfg) as client:
                out["espn"] = client.healthcheck()
        except ESPNError as exc:
            out["espn"] = {"ok": False, "error": str(exc)}
    else:
        out["espn"] = {"ok": False, "error": "league.id not configured"}
    return out


# --- board ------------------------------------------------------------------
@app.get("/api/board")
def board(pos: str | None = None, top: int = 100, fresh: bool = False) -> dict:
    b = get_board(force=fresh)
    players = b.ranked(position=pos.upper() if pos else None, limit=top)
    return {
        "generated_at": b.generated_at.isoformat(),
        "scoring": b.rules.describe() if b.rules else "",
        "replacement": {k: round(v, 1) for k, v in b.replacement.items()},
        "targets": b.targets,
        "avoid": b.avoid,
        "players": [_player_dict(p) for p in players],
    }


@app.get("/api/keepers")
def keepers() -> dict:
    from .draft.keepers import evaluate_keepers

    cfg = _cfg()
    verdicts = evaluate_keepers(get_board(), cfg)
    return {
        "keepers": [
            {
                "team": v.entry.team,
                "player": v.entry.player_name,
                "drafted_round": v.entry.drafted_round,
                "cost_round": v.cost_round,
                "player_value": v.player_value,
                "pick_value": v.pick_value,
                "surplus": v.surplus,
                "eligible": v.eligible,
                "reason": v.reason,
                "recommendation": v.recommendation,
            }
            for v in verdicts
        ]
    }


# --- draft ------------------------------------------------------------------
def _state():
    from .draft.live import build_state

    cfg = _cfg()
    b = get_board()
    with _client(cfg) as client:
        return cfg, b, build_state(b, cfg, client)


@app.get("/api/draft/state")
def draft_state() -> dict:
    _, b, state = _state()
    return {
        "pick": state.current_pick,
        "round": state.current_round,
        "my_turn": state.is_my_turn(),
        "my_slot": state.my_slot,
        "picks_until_my_next": state.picks_until_my_next(),
        "next_pick": state.next_pick_for_me(),
        "pick_after_next": state.pick_after_next(),
        "taken": len(state.taken_ids),
        "my_roster": [_player_dict(p) for p in state.my_roster],
        "recent": [
            {
                "overall": p.overall,
                "team": str(p.team_id),
                "player": p.player_name
                or (b.by_id(p.player_id).name if p.player_id and b.by_id(p.player_id) else "?"),
            }
            for p in state.picks[-12:]
        ],
    }


@app.get("/api/draft/recommend")
def draft_recommend(top: int = 8, sims: int = 250) -> dict:
    from .draft.engine import recommend

    cfg, b, state = _state()
    recs = recommend(b, state, cfg, top_n=top, n_sims=sims)
    return {
        "pick": state.current_pick,
        "round": state.current_round,
        "my_turn": state.is_my_turn(),
        "picks_until_my_next": state.picks_until_my_next(),
        "recommendations": [r.as_dict() for r in recs],
    }


@app.get("/api/draft/available")
def draft_available(pos: str | None = None, top: int = 60, q: str = "") -> dict:
    _, b, state = _state()
    players = b.available(state.taken_ids, position=pos.upper() if pos else None)
    if q:
        needle = q.lower()
        players = [p for p in players if needle in p.name.lower()]
    return {"players": [_player_dict(p) for p in players[:top]]}


class PickIn(BaseModel):
    player: str
    team: str = "other"


@app.post("/api/draft/pick")
def post_pick(body: PickIn) -> dict:
    from .draft.live import log_pick

    cfg = _cfg()
    team_id = cfg.my_team_id if body.team == "me" else body.team
    pick = log_pick(get_board(), body.player, team_id)
    if pick is None:
        raise HTTPException(404, f"no player matching '{body.player}'")
    return {"ok": True, "pick": pick.overall, "player": pick.player_name}


@app.post("/api/draft/undo")
def post_undo() -> dict:
    from .draft.live import undo_pick

    removed = undo_pick()
    return {"ok": bool(removed), "removed": removed.player_name if removed else None}


@app.post("/api/draft/reset")
def post_reset() -> dict:
    from .draft.live import reset_log

    reset_log()
    return {"ok": True}


@app.get("/api/draft/mock")
def draft_mock(runs: int = 30) -> dict:
    from .draft.simulate import mock_draft

    cfg = _cfg()
    return mock_draft(get_board(), cfg, runs=runs).as_dict()


# --- weekly -----------------------------------------------------------------
@app.get("/api/teams")
def teams() -> dict:
    from .league import load_teams

    cfg = _cfg()
    b = get_board()
    with _client(cfg) as client:
        ts = load_teams(client, b, cfg)
    return {
        "teams": [
            {
                "id": t.id,
                "name": t.name,
                "abbrev": t.abbrev,
                "owner": t.owner,
                "is_me": t.id == cfg.my_team_id,
                "roster": [_player_dict(p) for p in t.roster],
            }
            for t in ts
        ]
    }


@app.get("/api/weekly/report")
def weekly_report(week: int | None = None) -> dict:
    from .weekly.report import build_weekly_report

    if DEMO:
        raise HTTPException(
            400,
            "The weekly briefing needs a real league — it reads live rosters and "
            "matchups. Set league.id and my_team_id, then restart without --demo.",
        )
    cfg = _cfg()
    return {"markdown": build_weekly_report(week, cfg, get_board())}


@app.get("/api/weekly/lineup")
def weekly_lineup(week: int | None = None) -> dict:
    from .league import current_week, load_teams, my_team
    from .weekly.lineup import optimize_lineup
    from .weekly.report import week_scorer

    cfg = _cfg()
    b = get_board()
    with _client(cfg) as client:
        week = week or current_week(client, cfg)
        ts = load_teams(client, b, cfg)
    me = my_team(ts, cfg)
    if me is None:
        raise HTTPException(400, "league.my_team_id is not set")
    lineup = optimize_lineup(me.roster, b.roster, week_scorer(b.rules, cfg.season, week))
    return {
        "week": week,
        "total": round(lineup.total, 1),
        "slots": [
            {
                "slot": a.slot,
                "player": _player_dict(a.player) if a.player else None,
                "points": round(a.points, 1),
            }
            for a in lineup.assignments
        ],
        "bench": [_player_dict(p) for p in lineup.bench],
    }


@app.get("/api/weekly/trades")
def weekly_trades(top: int = 10) -> dict:
    from .league import load_teams, my_team
    from .weekly.trades import find_trades

    cfg = _cfg()
    b = get_board()
    with _client(cfg) as client:
        ts = load_teams(client, b, cfg)
    me = my_team(ts, cfg)
    if me is None:
        raise HTTPException(400, "league.my_team_id is not set")
    proposals = find_trades(me, [t for t in ts if t.id != me.id], b.roster, cfg, top_n=top)
    return {"trades": [t.as_dict() for t in proposals]}


# --- config editing ---------------------------------------------------------
class ConfigPatch(BaseModel):
    ppr: float | None = None
    my_slot: int | None = None
    my_team_id: int | None = None
    league_id: int | None = None
    draft_rounds: int | None = None
    risk_aversion: float | None = None


@app.post("/api/config")
def patch_config(body: ConfigPatch) -> dict:
    """Edit the handful of knobs that are worth changing mid-session."""
    path = CONFIG_DIR / "league.yaml"
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    if body.ppr is not None:
        raw.setdefault("scoring", {}).setdefault("overrides", {})["receptions"] = body.ppr
    if body.my_slot is not None:
        raw.setdefault("draft", {})["my_slot"] = body.my_slot
    if body.draft_rounds is not None:
        raw.setdefault("draft", {})["rounds"] = body.draft_rounds
    if body.my_team_id is not None:
        raw.setdefault("league", {})["my_team_id"] = body.my_team_id
    if body.league_id is not None:
        raw.setdefault("league", {})["id"] = body.league_id
    if body.risk_aversion is not None:
        raw.setdefault("model", {})["risk_aversion"] = body.risk_aversion

    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    reload_config()
    invalidate()
    return {"ok": True}


@app.get("/api/research")
def research() -> dict:
    """Whatever the agents have written to config/adjustments.yaml."""
    from .valuation import load_adjustments

    adjustments, targets, avoid = load_adjustments()
    raw = yaml.safe_load(
        (CONFIG_DIR / "adjustments.yaml").read_text(encoding="utf-8")
    ) or {}
    return {
        "adjustments": [
            {
                "name": a.name,
                "points_multiplier": a.points_multiplier,
                "points_delta": a.points_delta,
                "risk": a.risk,
                "note": a.note,
                "source": a.source,
            }
            for a in adjustments.values()
        ],
        "targets": targets,
        "avoid": avoid,
        "strategy_notes": raw.get("strategy_notes", ""),
    }


@app.get("/api/news/trending")
def news_trending(direction: str = "add", hours: int = 24, limit: int = 20) -> dict:
    from .sources.sleeper import SleeperSource

    rows = SleeperSource(_cfg()).trending(direction, hours=hours, limit=limit)
    return {"direction": direction, "hours": hours, "players": [r.as_dict() for r in rows]}


@app.get("/api/news/injuries")
def news_injuries(mine: bool = False) -> dict:
    from .sources.sleeper import SleeperSource

    cfg = _cfg()
    b = get_board()
    players = b.players
    if mine and cfg.my_team_id is not None:
        from .league import load_teams, my_team

        with _client(cfg) as client:
            ts = load_teams(client, b, cfg)
        me = my_team(ts, cfg)
        if me:
            players = me.roster
    return {"injuries": SleeperSource(cfg).injury_report(players)}


@app.exception_handler(ESPNError)
def espn_error_handler(_request, exc: ESPNError):
    return JSONResponse(status_code=502, content={"error": str(exc)})


# --- static -----------------------------------------------------------------
if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")
