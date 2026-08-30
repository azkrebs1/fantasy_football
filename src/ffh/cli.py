"""`ffh` command line.

This is the agents' hands: every skill and subagent drives the model through
these commands rather than reimplementing logic in prose. Most commands take
`--json` so an agent can consume structured output.
"""

from __future__ import annotations

import json as jsonlib
import logging
import sys
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from .config import load_config, reload_config
from .espn.client import ESPNClient, ESPNError

app = typer.Typer(add_completion=False, help="Fantasy football harness for ESPN leagues.")
league_app = typer.Typer(help="League info: teams, scoring, settings.")
draft_app = typer.Typer(help="Draft prep, live recommendations, pick logging.")
weekly_app = typer.Typer(help="In-season: lineups, waivers, trades, briefings.")
news_app = typer.Typer(help="Injury and market signal from Sleeper's public feed.")
research_app = typer.Typer(help="Historical research: measure the model's constants.")
app.add_typer(league_app, name="league")
app.add_typer(draft_app, name="draft")
app.add_typer(weekly_app, name="weekly")
app.add_typer(news_app, name="news")
app.add_typer(research_app, name="research")


def _force_utf8_stdio() -> None:
    """Windows consoles still default to cp1252, which cannot encode the em
    dashes and arrows in our reports -- and rich raises rather than degrading.
    Reconfiguring with errors='replace' keeps output readable everywhere."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass


_force_utf8_stdio()
console = Console()
logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
log = logging.getLogger(__name__)


def _board(use_cache: bool = True, limit: int = 700):
    from .valuation import build_board

    cfg = reload_config()
    missing = cfg.missing_required()
    if missing:
        console.print(
            f"[red]Missing configuration:[/red] {', '.join(missing)}\n"
            "Run [bold]ffh doctor[/bold] for setup help."
        )
        raise typer.Exit(code=1)
    return cfg, build_board(cfg, player_limit=limit, use_cache=use_cache)


def _scoring_conflicts(cfg, client) -> list[str]:
    """Flag any scoring override that contradicts the league's real settings.

    Silently overriding a value ESPN already knows is the most expensive
    mistake available here: every projection, tier, VORP and keeper verdict is
    downstream of it, and nothing looks broken while it's wrong.
    """
    if str(cfg.get("scoring.mode", "overrides")).lower() != "overrides":
        return []
    overrides = cfg.get("scoring.overrides") or {}
    if not overrides:
        return []

    from .espn.constants import OVERRIDE_STAT_IDS
    from .scoring import _from_league_settings

    try:
        real = _from_league_settings(client.settings())
    except ESPNError:
        return []
    if real.source != "espn":
        return []

    problems = []
    for key, value in overrides.items():
        if value is None:
            continue
        stat_ids = OVERRIDE_STAT_IDS.get(key)
        if not stat_ids:
            continue
        actual = real.points.get(stat_ids[0])
        if actual is not None and abs(float(actual) - float(value)) > 1e-9:
            problems.append(
                f"scoring.overrides.{key} is {value}, but ESPN says this league "
                f"uses {actual}. The override wins, so every valuation is being "
                f"computed on {value}. Either set scoring.mode to 'espn', or "
                f"change the override to {actual}."
            )
    return problems


# --- top level --------------------------------------------------------------
@app.command()
def doctor() -> None:
    """Check configuration, credentials and ESPN connectivity."""
    cfg = reload_config()
    console.print(f"[bold]config[/bold]  {cfg.path}")
    console.print(f"[bold]league[/bold]  {cfg.describe()}")

    problems: list[str] = []
    if cfg.league_id is None:
        problems.append(
            "league.id is not set. Open your league on fantasy.espn.com and copy "
            "the leagueId from the URL into config/league.yaml."
        )
    if cfg.is_private and not cfg.credentials.available:
        problems.append(
            "This league is marked private but ESPN_S2 / SWID are missing. "
            "Copy .env.example to .env and paste both cookie values in "
            "(DevTools > Application > Cookies > espn.com)."
        )
    if cfg.my_team_id is None:
        problems.append(
            "league.my_team_id is not set -- weekly advice needs to know which "
            "team is yours. Run `ffh league teams` once the league loads."
        )
    if not cfg.get("draft.my_slot"):
        problems.append("draft.my_slot is not set -- the VONA engine needs your draft position.")

    if cfg.league_id is not None:
        with ESPNClient(cfg) as client:
            health = client.healthcheck()
            if health.get("ok"):
                console.print(
                    f"[green]ESPN OK[/green] -- '{health.get('league_name')}' "
                    f"({health.get('teams')} teams)"
                )
                problems.extend(_scoring_conflicts(cfg, client))
            else:
                problems.append(f"ESPN request failed: {health.get('error')}")

    if problems:
        console.print("\n[yellow]To fix:[/yellow]")
        for p in problems:
            console.print(f"  - {p}")
        raise typer.Exit(code=1)
    console.print("\n[green]All checks passed.[/green]")


@app.command()
def demo(
    ppr: float = typer.Option(0.2, "--ppr", help="Points per reception to demo with."),
    slot: int = typer.Option(4, "--slot", help="Your draft position."),
) -> None:
    """Run the full engine on synthetic data -- no league or cookies needed.

    Useful for seeing what a scoring change does before you trust it: run this
    at --ppr 0 and again at --ppr 1 and watch the board reorder.
    """
    from .draft.engine import DraftState, recommend, render_recommendations
    from .testing import FakeESPNClient
    from .valuation import build_board, summarize

    cfg = load_config()
    cfg.raw.setdefault("scoring", {})["mode"] = "overrides"
    cfg.raw["scoring"]["overrides"] = {"receptions": ppr}
    cfg.raw.setdefault("draft", {})["my_slot"] = slot
    cfg.raw.setdefault("data", {})["use_sleeper"] = False

    board = build_board(cfg, client=FakeESPNClient(cfg), player_limit=400)
    console.print(f"[bold]Synthetic league — {ppr} PPR, 10 teams, slot {slot}[/bold]\n")
    console.print(summarize(board, top=12))

    state = DraftState(teams=10, rounds=15, my_slot=slot, snake=True)
    console.print("\n")
    console.print(render_recommendations(recommend(board, state, cfg, top_n=5, n_sims=200), state))
    console.print(
        "\n[dim]This is fabricated data with invented player names. "
        "Point it at your real league with `ffh doctor`.[/dim]"
    )


@app.command()
def prep(
    scenarios: int = typer.Option(300, "--scenarios", help="Scenario drafts to run. 0 skips."),
    fresh: bool = typer.Option(True, "--fresh/--cached", help="Refetch from ESPN."),
) -> None:
    """One-shot pre-draft refresh, reporting what changed since last time.

    Safe to run on a schedule. Most of the value is in the diff -- a quiet
    report means nothing moved and the plan still stands.
    """
    from .draft.keeper_predict import forecast_keepers, render_forecast
    from .draft.keepers import load_keeper_entries, resolve_team_ids
    from .league import load_teams
    from .prep import diff_against_last, render_diff

    cfg = reload_config()
    if fresh:
        with ESPNClient(cfg) as client:
            client.cache.clear()

    _, board = _board(use_cache=not fresh)

    with ESPNClient(cfg) as client:
        teams = load_teams(client, board, cfg)

    declared: dict[int, str] = {}
    # Resolve by team id, not name -- names get changed hours before a draft
    # and a silent miss here drops a real declaration. See resolve_team_ids.
    entries = load_keeper_entries()
    for i, tid in resolve_team_ids(entries, teams, cfg).items():
        declared[tid] = entries[i].player_name

    diff = diff_against_last(board, sorted(declared.values()), cfg)
    console.print(render_diff(diff))

    forecast = forecast_keepers(board, teams, cfg, declared=declared)
    console.print("\n[bold]Keeper forecast[/bold]")
    console.print(render_forecast(forecast, limit=12))

    mine = forecast.by_team.get(cfg.my_team_id or -1)
    if mine:
        best = mine[0]
        console.print(
            f"\n[bold]Our keeper:[/bold] {best.player.name} at a round-"
            f"{best.cost_round} cost, surplus {best.surplus:+.1f}"
        )

    if scenarios > 0:
        from .draft.scenarios import render, run_scenarios

        console.print(f"\n[dim]Running {scenarios} scenario drafts…[/dim]")
        result = run_scenarios(board, cfg, forecast, runs=scenarios)
        console.print(render(result, picks=3))


@app.command()
def serve(
    host: str = "127.0.0.1",
    port: int = 8765,
    reload: bool = typer.Option(False, "--reload"),
    demo_mode: bool = typer.Option(
        False, "--demo", help="Serve synthetic data — browse the UI with no league set up."
    ),
) -> None:
    """Run the local web UI."""
    import os

    import uvicorn

    if demo_mode:
        os.environ["FFH_DEMO"] = "1"
        console.print("[yellow]demo mode — synthetic players, no ESPN calls[/yellow]")
    console.print(f"[green]ffh UI[/green] -> http://{host}:{port}")
    uvicorn.run("ffh.api:app", host=host, port=port, reload=reload)


@app.command("cache")
def cache_cmd(action: str = typer.Argument("clear")) -> None:
    """Manage the ESPN response cache (`clear`)."""
    cfg = reload_config()
    with ESPNClient(cfg) as client:
        if action == "clear":
            n = client.cache.clear()
            console.print(f"Cleared {n} cached responses.")
        else:
            console.print(f"Unknown action '{action}'.")


# --- league -----------------------------------------------------------------
@league_app.command("teams")
def league_teams(json_out: bool = typer.Option(False, "--json")) -> None:
    """List teams with their ids (use this to set league.my_team_id)."""
    cfg = reload_config()
    with ESPNClient(cfg) as client:
        from .league import load_teams

        teams = load_teams(client, None, cfg)

    if json_out:
        print(jsonlib.dumps(
            [{"id": t.id, "name": t.name, "abbrev": t.abbrev, "owner": t.owner,
              "roster_size": len(t.roster)} for t in teams], indent=2))
        return

    table = Table(title=f"Teams -- league {cfg.league_id} ({cfg.season})")
    for col in ("id", "name", "abbrev", "owner", "players"):
        table.add_column(col)
    for t in teams:
        marker = " [green](you)[/green]" if t.id == cfg.my_team_id else ""
        table.add_row(str(t.id), t.name + marker, t.abbrev, t.owner, str(len(t.roster)))
    console.print(table)


@league_app.command("scoring")
def league_scoring() -> None:
    """Show the effective scoring table, including your overrides."""
    cfg = reload_config()
    with ESPNClient(cfg) as client:
        try:
            settings = client.settings()
        except ESPNError as exc:
            console.print(f"[yellow]{exc}[/yellow]")
            settings = None
    from .scoring import build_scoring

    rules = build_scoring(cfg, settings)
    console.print(f"[bold]{rules.describe()}[/bold]\n")

    table = Table()
    for col in ("stat", "id", "points"):
        table.add_column(col)
    for name, sid, pts in rules.as_table():
        style = "green" if name in (cfg.get("scoring.overrides") or {}) else ""
        table.add_row(name, str(sid), f"{pts:g}", style=style)
    console.print(table)
    console.print(
        "\n[dim]Green rows come from scoring.overrides in config/league.yaml.[/dim]"
    )


# --- board ------------------------------------------------------------------
@app.command("board")
def board_cmd(
    position: Optional[str] = typer.Option(None, "--pos", "-p"),
    top: int = typer.Option(30, "--top", "-n"),
    json_out: bool = typer.Option(False, "--json"),
    fresh: bool = typer.Option(False, "--fresh", help="Bypass the response cache."),
) -> None:
    """The ranked, tiered, risk-adjusted draft board."""
    cfg, board = _board(use_cache=not fresh)
    players = board.ranked(position=position.upper() if position else None, limit=top)

    if json_out:
        print(jsonlib.dumps([
            {"rank": i + 1, "id": p.id, "name": p.name, "position": p.position,
             "team": p.pro_team, "projected": p.blended_points, "vorp": p.vorp,
             "tier": p.tier, "adp": p.average_draft_position, "stdev": p.stdev,
             "injury": p.injury_status, "note": p.adjustment_note}
            for i, p in enumerate(players)], indent=2))
        return

    table = Table(title=f"Draft board -- {board.rules.describe() if board.rules else ''}")
    for col in ("#", "player", "pos", "tm", "tier", "proj", "vorp", "adp", "note"):
        table.add_column(col)
    for i, p in enumerate(players, 1):
        table.add_row(
            str(i), p.name, p.position, p.pro_team,
            str(p.tier or "-"), f"{p.blended_points:.1f}", f"{p.vorp:.1f}",
            f"{p.average_draft_position:.0f}" if p.average_draft_position else "-",
            (p.adjustment_note or "")[:38],
        )
    console.print(table)
    console.print(
        "[dim]Replacement level: "
        + ", ".join(f"{k}={v:.0f}" for k, v in sorted(board.replacement.items()))
        + "[/dim]"
    )


# --- draft ------------------------------------------------------------------
@draft_app.command("keepers")
def draft_keepers(json_out: bool = typer.Option(False, "--json")) -> None:
    """Evaluate every declared keeper: is it worth the pick it costs?"""
    cfg, board = _board()
    from .draft.keepers import evaluate_keepers, keeper_report
    from .draft.live import draft_meta_from_espn
    from .league import load_teams

    # Price each keeper against the pick its owner actually holds.
    team_slots: dict[str, int] = {}
    try:
        with ESPNClient(cfg) as client:
            meta = draft_meta_from_espn(client)
            if meta:
                names = {t.id: t.name for t in load_teams(client, None, cfg)}
                team_slots = {
                    names[tid]: slot for tid, slot in meta.slots.items() if tid in names
                }
    except ESPNError as exc:
        console.print(f"[dim]draft order unavailable ({exc}); using mid-round picks[/dim]")

    verdicts = evaluate_keepers(board, cfg, team_slots=team_slots)
    if json_out:
        print(jsonlib.dumps([
            {"team": v.entry.team, "player": v.entry.player_name,
             "cost_round": v.cost_round, "player_value": v.player_value,
             "pick_value": v.pick_value, "surplus": v.surplus,
             "eligible": v.eligible, "reason": v.reason,
             "recommendation": v.recommendation}
            for v in verdicts], indent=2))
        return
    console.print(keeper_report(verdicts))


@draft_app.command("order")
def draft_order(json_out: bool = typer.Option(False, "--json")) -> None:
    """The draft order, read straight from ESPN, plus your slot.

    ESPN publishes the full pick schedule before the draft starts, so this
    works well in advance -- there's nothing to enter by hand.
    """
    cfg = reload_config()
    from .draft.live import draft_meta_from_espn
    from .league import load_teams

    with ESPNClient(cfg) as client:
        meta = draft_meta_from_espn(client)
        teams = load_teams(client, None, cfg)

    if meta is None:
        console.print(
            "[yellow]ESPN hasn't published a draft schedule for this league yet.[/yellow]\n"
            "Set draft.my_slot manually in config/league.yaml once the order is known."
        )
        raise typer.Exit(code=1)

    names = {t.id: t.name for t in teams}
    if json_out:
        print(jsonlib.dumps({
            "teams": meta.teams, "rounds": meta.rounds, "snake": meta.snake,
            "my_slot": meta.slot_of(cfg.my_team_id),
            "order": [{"slot": s, "team_id": tid, "team": names.get(tid, str(tid))}
                      for tid, s in sorted(meta.slots.items(), key=lambda kv: kv[1])],
            "reserved_keeper_picks": [
                {"team_id": t, "team": names.get(t, str(t)), "round": r, "overall": o}
                for t, r, o in meta.reserved_keepers],
        }, indent=2))
        return

    table = Table(
        title=f"Draft order -- {meta.teams} teams, {meta.rounds} rounds, "
              f"{'snake' if meta.snake else 'linear'}"
    )
    for col in ("slot", "team", "id", "r1 pick", "r2 pick"):
        table.add_column(col)
    for tid, slot in sorted(meta.slots.items(), key=lambda kv: kv[1]):
        mine = tid == cfg.my_team_id
        r2 = meta.teams - slot + 1 if meta.snake else slot
        table.add_row(
            str(slot),
            names.get(tid, str(tid)) + (" [green](you)[/green]" if mine else ""),
            str(tid), str(slot), str(meta.teams + r2),
        )
    console.print(table)

    my_slot = meta.slot_of(cfg.my_team_id)
    if my_slot:
        console.print(f"\nYour slot: [bold]{my_slot}[/bold]")
        if str(cfg.get("draft.my_slot") or "") != str(my_slot):
            console.print(
                f"[yellow]config/league.yaml has draft.my_slot="
                f"{cfg.get('draft.my_slot')} -- set it to {my_slot}.[/yellow]"
            )

    if meta.reserved_keepers:
        console.print("\n[bold]Picks ESPN has reserved for keepers[/bold]")
        for tid, rnd, overall in meta.reserved_keepers:
            console.print(f"  R{rnd} (pick {overall})  {names.get(tid, tid)}")
        console.print(
            "[dim]Cross-check these against config/keepers.yaml -- ESPN knows the "
            "round each keeper costs, but not which player.[/dim]"
        )


@draft_app.command("forecast-keepers")
def draft_forecast_keepers(
    json_out: bool = typer.Option(False, "--json"),
    top: int = typer.Option(14, "--top", "-n"),
) -> None:
    """Predict the keepers that haven't been declared yet.

    A team keeps whoever gives them the most surplus: player value minus what
    the forfeited pick would normally buy. ESPN tells us who is rostered and
    the league's own draft history tells us what round each of them cost, so
    this is computable rather than guesswork -- but it is still a forecast, and
    the probabilities say how confident it is.
    """
    cfg, board = _board()
    from .draft.keeper_predict import forecast_keepers, render_forecast
    from .draft.keepers import load_keeper_entries, resolve_team_ids
    from .league import load_teams

    with ESPNClient(cfg) as client:
        teams = load_teams(client, board, cfg)

    # Anything already declared in keepers.yaml is fact, not forecast.
    declared: dict[int, str] = {}
    # Resolve by team id, not name -- names get changed hours before a draft
    # and a silent miss here drops a real declaration. See resolve_team_ids.
    entries = load_keeper_entries()
    for i, tid in resolve_team_ids(entries, teams, cfg).items():
        declared[tid] = entries[i].player_name

    forecast = forecast_keepers(board, teams, cfg, declared=declared)

    if json_out:
        print(jsonlib.dumps({
            "declared": declared,
            "forecast": [c.as_dict() for c in forecast.most_likely()],
            "by_team": {
                str(tid): [c.as_dict() for c in cands]
                for tid, cands in forecast.by_team.items()
            },
        }, indent=2))
        return

    console.print(render_forecast(forecast, limit=top))
    console.print(
        f"\n[dim]{len(declared)} declared, {len(forecast.by_team)} forecast. "
        "Probabilities come from a softmax over surplus -- a team with one "
        "obvious keeper scores near 100%, one with several similar options "
        "spreads out.[/dim]"
    )

    mine = forecast.by_team.get(cfg.my_team_id or -1)
    if mine:
        best = mine[0]
        console.print(
            f"\n[bold]Your keeper:[/bold] {best.player.name} "
            f"({best.player.position}) at a round-{best.cost_round} cost — "
            f"surplus {best.surplus:+.1f}."
        )
        for alt in mine[1:3]:
            console.print(
                f"  [dim]alternative: {alt.player.name} (R{alt.cost_round}, "
                f"{alt.surplus:+.1f})[/dim]"
            )


@draft_app.command("status")
def draft_status() -> None:
    """Where the draft stands right now."""
    cfg, board = _board()
    from .draft.live import build_state

    with ESPNClient(cfg) as client:
        state = build_state(board, cfg, client)
    console.print(
        f"pick [bold]{state.current_pick}[/bold] of {state.teams * state.rounds} "
        f"(round {state.current_round}) | your slot {state.my_slot} | "
        f"{len(state.taken_ids)} players off the board"
    )
    console.print(f"your roster ({len(state.my_roster)}): " + ", ".join(
        f"{p.name} ({p.position})" for p in state.my_roster) or "empty")
    nxt = state.next_pick_for_me()
    if nxt:
        console.print(f"your next pick: #{nxt} ({state.picks_until_my_next()} away)")


@draft_app.command("room")
def draft_room(json_out: bool = typer.Option(False, "--json")) -> None:
    """Who is gone, who is left, and what the field still needs.

    The half of the edge that is not projections. Pure arithmetic over the
    current draft state -- no simulation -- so it is safe to read on the clock,
    and it answers the question a static cheat sheet cannot: which position the
    teams picking before us still have to fill, and therefore what is about to
    disappear.
    """
    cfg, board = _board()
    from .draft.live import build_state
    from .draft.room import read_room, render
    from .league import load_teams

    names: dict[int, str] = {}
    with ESPNClient(cfg) as client:
        state = build_state(board, cfg, client)
        try:
            names = {t.id: t.name for t in load_teams(client, board, cfg)}
        except Exception as exc:  # noqa: BLE001 - names are cosmetic
            log.info("team names unavailable (%s)", exc)

    room = read_room(board, state, names)
    if json_out:
        print(jsonlib.dumps(room.as_dict(), indent=2))
        return
    console.print(render(room, board))


@draft_app.command("recommend")
def draft_recommend(
    top: int = typer.Option(8, "--top", "-n"),
    sims: int = typer.Option(300, "--sims"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Who to take right now, with reasoning."""
    cfg, board = _board()
    from .draft.engine import recommend, render_recommendations
    from .draft.live import build_state

    with ESPNClient(cfg) as client:
        state = build_state(board, cfg, client)
    recs = recommend(board, state, cfg, top_n=top, n_sims=sims)

    if json_out:
        print(jsonlib.dumps({
            "pick": state.current_pick, "round": state.current_round,
            "my_turn": state.is_my_turn(),
            "picks_until_my_next": state.picks_until_my_next(),
            "my_roster": [p.name for p in state.my_roster],
            "recommendations": [r.as_dict() for r in recs]}, indent=2))
        return
    console.print(render_recommendations(recs, state))


@draft_app.command("pick")
def draft_pick(
    player: str = typer.Argument(..., help="Player name (fuzzy match)."),
    team: str = typer.Option("other", "--team", "-t", help="Team id, or 'me'."),
) -> None:
    """Log a pick to the local draft log."""
    cfg, board = _board()
    from .draft.live import log_pick

    team_id = cfg.my_team_id if team == "me" else team
    pick = log_pick(board, player, team_id)
    if pick is None:
        console.print(f"[red]No player matching '{player}'.[/red]")
        raise typer.Exit(code=1)
    console.print(f"Logged #{pick.overall}: [bold]{pick.player_name}[/bold] -> {team}")


@draft_app.command("undo")
def draft_undo() -> None:
    """Remove the most recent logged pick."""
    from .draft.live import undo_pick

    removed = undo_pick()
    console.print(f"Removed {removed.player_name}" if removed else "Draft log is empty.")


@draft_app.command("reset")
def draft_reset(
    yes: bool = typer.Option(False, "--yes", help="Skip the confirmation prompt.")
) -> None:
    """Clear the local draft log."""
    from .draft.live import DRAFT_LOG, load_manual_log, reset_log

    existing = load_manual_log()
    if existing and not yes:
        typer.confirm(
            f"Delete {len(existing)} logged picks from {DRAFT_LOG}?", abort=True
        )
    reset_log()
    console.print("Draft log cleared.")


def _parse_picks(raw: str) -> list[int]:
    return [int(x) for x in str(raw).replace(" ", "").split(",") if x]


@draft_app.command("trade")
def draft_trade(
    give: str = typer.Option(..., "--give", help="Overall picks we send, e.g. 19,54"),
    get: str = typer.Option(..., "--get", help="Overall picks we receive, e.g. 9,99"),
    runs: int = typer.Option(400, "--runs", help="Drafts per seed."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Price a draft-pick trade against thousands of paired mock drafts."""
    cfg, board = _board()
    from .draft.live import draft_meta_from_espn
    from .draft.trade_picks import evaluate_pick_trade

    # Which picks we own comes from ESPN, so a pick that has already changed
    # hands is priced against reality rather than against snake math.
    own: list[int] | None = None
    try:
        with ESPNClient(cfg) as client:
            meta = draft_meta_from_espn(client)
        if meta:
            own = meta.picks_for(cfg.my_team_id) or None
    except Exception as exc:  # noqa: BLE001 - fall back to slot math
        log.info("draft schedule unavailable (%s); using slot math", exc)

    try:
        result = evaluate_pick_trade(
            board, _parse_picks(give), _parse_picks(get), cfg,
            runs=runs, own_picks=own,
        )
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from exc

    if json_out:
        print(jsonlib.dumps(result.as_dict(), indent=2))
        return
    console.print(result.render())


@draft_app.command("plan")
def draft_plan(
    runs: int = typer.Option(2000, "--runs", help="Drafts to simulate."),
    build: bool = typer.Option(False, "--build", help="Recompute and save."),
    at: Optional[int] = typer.Option(None, "--at", help="Advise for this pick."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """The precomputed draft-day plan: build it now, read it on the clock.

    `--build` runs the simulations and saves them. Without it the saved plan is
    read back, which is a dictionary lookup rather than a simulation -- fast
    enough to consult while you are on the clock.
    """
    cfg, board = _board()
    from .draft.live import build_state, draft_meta_from_espn
    from .draft.plan import DraftPlan, build_plan, render_plan

    if build:
        own = None
        try:
            with ESPNClient(cfg) as client:
                meta = draft_meta_from_espn(client)
            if meta:
                own = meta.picks_for(cfg.my_team_id) or None
                # Our keeper-reserved pick is ours but is not a selection --
                # ESPN assigns the keeper there. Simulating a choice at it
                # plans a pick we never make and shortens the survival window
                # around it. See build_state for the same filter.
                reserved = {
                    o for t, _r, o in meta.reserved_keepers
                    if cfg.my_team_id is not None and t == cfg.my_team_id
                }
                if own and reserved:
                    own = [o for o in own if o not in reserved] or own
                    console.print(
                        f"[dim]excluding keeper-reserved pick(s) "
                        f"{sorted(reserved)} -- {len(own)} real selections[/dim]"
                    )
        except Exception as exc:  # noqa: BLE001
            log.info("draft schedule unavailable (%s); using slot math", exc)
        console.print(f"[dim]Simulating {runs} drafts…[/dim]")
        plan = build_plan(board, cfg, runs=runs, own_picks=own)
        dest = plan.save()
        console.print(f"[dim]saved -> {dest}[/dim]")
    else:
        plan = DraftPlan.load()
        if plan is None:
            console.print(
                "[red]No saved plan. Run `ffh draft plan --build` first.[/red]"
            )
            raise typer.Exit(code=1)
        current: set[int] | None = None
        try:
            from .draft.keepers import evaluate_keepers, kept_player_ids

            current = kept_player_ids(evaluate_keepers(board, cfg))
        except Exception:  # noqa: BLE001 - fall back to the mtime checks alone
            current = None
        stale = plan.staleness(current)
        if stale:
            console.print(
                f"[yellow]WARNING: this plan predates a change to "
                f"{', '.join(stale)}. Its simulations answer a question about "
                "a different board -- rebuild with `ffh draft plan --build` "
                "before trusting it.[/yellow]"
            )

    if at is not None:
        # Conditional on who is actually gone right now, and on the roster we
        # actually hold. Still a lookup plus a handful of lineup evaluations --
        # no simulation, so it stays usable on the clock.
        taken: set[str] = set()
        mine: list = []
        try:
            with ESPNClient(cfg) as client:
                state = build_state(board, cfg, client)
            taken = {
                p.name for p in board.players if p.id in state.taken_ids
            }
            mine = list(state.my_roster)
        except Exception as exc:  # noqa: BLE001 - the prior is still useful
            log.info("live state unavailable (%s); showing the prior", exc)
            # ESPN is optional here: the manual log alone still tells us who is
            # gone, and on draft day that is the fallback that matters.
            try:
                from .draft.live import load_manual_log

                logged = load_manual_log()
                taken = {
                    p.name
                    for p in board.players
                    if p.id in {int(x.player_id) for x in logged if x.player_id}
                }
            except Exception:  # noqa: BLE001
                pass

        rows = plan.advise(
            at, taken, my_roster=mine or None, roster=board.roster, board=board
        )
        # Does the plan have an opinion at all here?
        #
        # `mean_gain` is a starting-lineup delta in VORP space, so a
        # replacement-level player scores exactly 0 by construction. From about
        # round 6 every remaining candidate is at or below replacement and the
        # column goes flat -- at our picks 76 and 102 every candidate scores
        # 0.0 and the ordering below is arbitrary. Reading the top row off it
        # is inventing a preference the model does not hold, so say so. The
        # same flag is on `/api/draft/warroom`; keep the two consistent, since
        # an agent falling back to this command must not get a confident answer
        # the UI would have refused to give.
        gains = [float(r["mean_gain"]) for r in rows] or [0.0]
        discriminating = max(gains) > 1.0 and (max(gains) - min(gains)) > 1.0

        if json_out:
            print(jsonlib.dumps({"pick": at, "off_board": len(taken),
                                 "my_roster": [p.name for p in mine],
                                 "discriminating": discriminating,
                                 "top_gain": round(max(gains), 2),
                                 "advice": rows}, indent=2))
            return
        console.print(
            f"[bold]Pick {at}[/bold] -- {len(taken)} players off the board"
            + (f", {len(mine)} on our roster" if mine else "")
        )
        if not discriminating:
            console.print(
                "[yellow]The plan has NO PREFERENCE at this pick.[/yellow] Every "
                f"candidate is replacement level (best gain {max(gains):.1f}), so "
                "the order below is arbitrary -- treat it as a shortlist, not a "
                "ranking, and use `ffh draft recommend`, whose upside term still "
                "discriminates here."
            )
        for r in rows:
            prior = (
                f"  (prior {r['prior_gain']:+.1f})" if "prior_gain" in r else ""
            )
            console.print(
                f"  {r['name']:<24} {r['position']:<4} t{r['tier']:<2} "
                f"gain {r['mean_gain']:6.1f}   prior avail "
                f"{r['p_available']:.0%}{prior}"
            )
        return

    if json_out:
        print(jsonlib.dumps(plan.as_dict(), indent=2))
        return
    console.print(render_plan(plan))


@draft_app.command("scenarios")
def draft_scenarios(
    runs: int = typer.Option(300, "--runs"),
    picks: int = typer.Option(4, "--picks", help="How many of our picks to detail."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Thousands of drafts, sampling over who gets kept.

    A single mock assumes one version of the world. With ten keepers still
    undeclared that assumption is doing most of the work, so this samples
    keeper sets from the forecast and integrates over them.
    """
    cfg, board = _board()
    from .draft.keeper_predict import forecast_keepers
    from .draft.keepers import load_keeper_entries, resolve_team_ids
    from .draft.scenarios import render, run_scenarios
    from .league import load_teams

    with ESPNClient(cfg) as client:
        teams = load_teams(client, board, cfg)

    declared: dict[int, str] = {}
    # Resolve by team id, not name -- names get changed hours before a draft
    # and a silent miss here drops a real declaration. See resolve_team_ids.
    entries = load_keeper_entries()
    for i, tid in resolve_team_ids(entries, teams, cfg).items():
        declared[tid] = entries[i].player_name

    forecast = forecast_keepers(board, teams, cfg, declared=declared)
    console.print(f"[dim]Running {runs} drafts with sampled keepers…[/dim]")
    result = run_scenarios(board, cfg, forecast, runs=runs)

    if json_out:
        print(jsonlib.dumps(result.as_dict(), indent=2))
        return
    console.print(render(result, picks=picks))


@draft_app.command("mock")
def draft_mock(
    runs: int = typer.Option(50, "--runs"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Simulate the draft from your slot to see what typically falls to you."""
    cfg, board = _board()
    from .draft.simulate import mock_draft

    result = mock_draft(board, cfg, runs=runs)
    if json_out:
        print(jsonlib.dumps(result.as_dict(), indent=2))
        return
    console.print(result.render())


@research_app.command("preseason")
def research_preseason(
    limit: int = typer.Option(20, "--limit", "-n"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Preseason usage: sleepers with a real role, and the handcuff map.

    Deliberately a report and not a projection input. Preseason production
    against second-string defenses says nothing about a starter's season, but
    it is the only public evidence of what a *backup's* role will be -- which
    is the population the board prices worst and the one that matters when a
    starter goes down in October.
    """
    cfg, board = _board()
    from .history.preseason_study import find_sleepers, handcuff_map, render

    sleepers = find_sleepers(board, limit=limit)
    cuffs = handcuff_map(board)
    if json_out:
        print(jsonlib.dumps({
            "sleepers": [s.as_dict() for s in sleepers],
            "handcuffs": [c.as_dict() for c in cuffs]}, indent=2))
        return
    if not sleepers and not cuffs:
        console.print(
            "[yellow]No preseason data available.[/yellow] ESPN publishes "
            "preseason box scores once games are final."
        )
        return
    console.print(render(sleepers, cuffs))


# --- weekly -----------------------------------------------------------------
@weekly_app.command("report")
def weekly_report(
    week: Optional[int] = typer.Option(None, "--week", "-w"),
    save: bool = typer.Option(True, "--save/--no-save"),
) -> None:
    """Full weekly briefing: matchup, lineup, waivers, trades."""
    cfg = reload_config()
    from .weekly.report import build_weekly_report, save_report

    text = build_weekly_report(week, cfg)
    console.print(text)
    if save and week:
        console.print(f"\n[dim]saved -> {save_report(text, week)}[/dim]")


@weekly_app.command("lineup")
def weekly_lineup(week: Optional[int] = typer.Option(None, "--week", "-w")) -> None:
    """Optimal starting lineup for a week."""
    cfg, board = _board()
    from .league import current_week, load_teams, my_team
    from .weekly.lineup import optimize_lineup
    from .weekly.report import week_scorer

    with ESPNClient(cfg) as client:
        week = week or current_week(client, cfg)
        teams = load_teams(client, board, cfg)
    me = my_team(teams, cfg)
    if me is None:
        console.print("[red]Set league.my_team_id first (`ffh league teams`).[/red]")
        raise typer.Exit(code=1)
    scorer = week_scorer(board.rules, cfg.season, week)
    console.print(optimize_lineup(me.roster, board.roster, scorer).render())


@weekly_app.command("trades")
def weekly_trades(top: int = typer.Option(10, "--top", "-n")) -> None:
    """Mutually beneficial trades worth proposing."""
    cfg, board = _board()
    from .league import load_teams, my_team
    from .weekly.trades import find_trades

    with ESPNClient(cfg) as client:
        teams = load_teams(client, board, cfg)
    me = my_team(teams, cfg)
    if me is None:
        console.print("[red]Set league.my_team_id first (`ffh league teams`).[/red]")
        raise typer.Exit(code=1)
    proposals = find_trades(me, [t for t in teams if t.id != me.id], board.roster, cfg, top_n=top)
    if not proposals:
        console.print("No mutually beneficial trades above your threshold.")
        return
    for t in proposals:
        console.print(t.describe() + "\n")


@weekly_app.command("waivers")
def weekly_waivers(week: Optional[int] = typer.Option(None, "--week", "-w")) -> None:
    """Free agents who'd actually improve your starting lineup."""
    cfg, board = _board()
    from .league import current_week, load_teams, my_team
    from .models import parse_player
    from .weekly.report import week_scorer
    from .weekly.waivers import rank_waivers

    with ESPNClient(cfg) as client:
        week = week or current_week(client, cfg)
        teams = load_teams(client, board, cfg)
        raw = client.free_agents(week)
    me = my_team(teams, cfg)
    if me is None:
        console.print("[red]Set league.my_team_id first (`ffh league teams`).[/red]")
        raise typer.Exit(code=1)

    fas = [p for p in (parse_player(e, cfg.season) for e in raw) if p]
    fas = [board.by_id(p.id) or p for p in fas]
    scorer = week_scorer(board.rules, cfg.season, week)
    for t in rank_waivers(me, fas, board.roster, cfg, scorer=scorer):
        console.print(f"[bold]{t.player.name}[/bold] ({t.player.position}) -- {t.reason}")


# --- news -------------------------------------------------------------------
@news_app.command("trending")
def news_trending(
    direction: str = typer.Option("add", "--direction", "-d", help="add | drop"),
    hours: int = typer.Option(24, "--hours"),
    limit: int = typer.Option(20, "--limit", "-n"),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """What the wider fantasy market is adding or dropping right now."""
    from .sources.sleeper import SleeperSource

    cfg = reload_config()
    rows = SleeperSource(cfg).trending(direction, hours=hours, limit=limit)
    if json_out:
        print(jsonlib.dumps([r.as_dict() for r in rows], indent=2))
        return
    if not rows:
        console.print("[yellow]No trending data returned.[/yellow]")
        return
    table = Table(title=f"Trending {direction}s -- last {hours}h")
    for col in ("player", "pos", "tm", "count", "injury"):
        table.add_column(col)
    for r in rows:
        table.add_row(r.name, r.position, r.team or "-", f"{r.count:,}", r.injury_status or "")
    console.print(table)


@news_app.command("injuries")
def news_injuries(
    mine: bool = typer.Option(False, "--mine", help="Only players on your roster."),
    json_out: bool = typer.Option(False, "--json"),
) -> None:
    """Current injury designations, with body part and practice participation."""
    from .sources.sleeper import SleeperSource

    cfg, board = _board()
    players = board.players
    if mine:
        from .league import load_teams, my_team

        with ESPNClient(cfg) as client:
            teams = load_teams(client, board, cfg)
        me = my_team(teams, cfg)
        if me is None:
            console.print("[red]Set league.my_team_id first.[/red]")
            raise typer.Exit(code=1)
        players = me.roster

    rows = SleeperSource(cfg).injury_report(players)
    if json_out:
        print(jsonlib.dumps(rows, indent=2))
        return
    if not rows:
        console.print("[green]No injury designations on that list.[/green]")
        return
    table = Table(title="Injury report")
    for col in ("player", "pos", "tm", "status", "body part", "practice"):
        table.add_column(col)
    for r in rows[:40]:
        table.add_row(
            r["name"], r["position"], r["team"], r["status"] or "",
            r["body_part"] or "", r["practice"] or "",
        )
    console.print(table)


# --- research ---------------------------------------------------------------
@research_app.command("run")
def research_run(
    seasons: Optional[str] = typer.Option(
        None, "--seasons", help="Comma-separated, e.g. 2023,2024,2025. Default: all available."
    ),
    save: bool = typer.Option(True, "--save/--no-save"),
) -> None:
    """Measure the model's constants from this league's own draft history.

    Joins past drafts to actual production, scores it under your real rules,
    and writes config/calibration.yaml. Everything downstream then uses the
    measured values instead of the shipped priors.
    """
    cfg = reload_config()
    with ESPNClient(cfg) as client:
        rules = None
        try:
            from .scoring import build_scoring

            rules = build_scoring(cfg, client.settings())
        except ESPNError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from exc

    season_list = (
        [int(s.strip()) for s in seasons.split(",") if s.strip()] if seasons else None
    )
    console.print("[dim]Fetching history (first run downloads ~15MB, then cached)…[/dim]")

    from .history.report import run_research, save_report

    text, summary = run_research(cfg, rules, season_list)
    console.print(text)
    if save:
        console.print(f"\n[dim]saved -> {save_report(text)}[/dim]")


@research_app.command("league-book")
def research_league_book(
    save: bool = typer.Option(True, "--save/--no-save"),
) -> None:
    """Profile the other managers from five seasons of their real drafts.

    When each of them takes their first QB/RB/WR/TE, how fast each position
    leaves the board, and what that means for our picks. Writes
    research/league-book.md.
    """
    cfg = reload_config()
    with ESPNClient(cfg) as client:
        from .scoring import build_scoring

        rules = build_scoring(cfg, client.settings())

    from .history.league_book import build_league_book, save_league_book

    text = build_league_book(cfg, rules)
    console.print(text)
    if save:
        console.print(f"\n[dim]saved -> {save_league_book(text)}[/dim]")


@research_app.command("backtest")
def research_backtest(
    slot: int = typer.Option(0, "--slot", help="Draft slot to test. 0 = your configured slot."),
    runs: int = typer.Option(15, "--runs"),
    rounds: int = typer.Option(14, "--rounds"),
) -> None:
    """Replay past drafts under different strategies, scored on real results.

    Compares best-player-available, VORP, positional-need and VONA from your
    slot, against opponents who follow ADP with this league's measured noise.
    """
    import warnings

    cfg = reload_config()
    slot = slot or int(cfg.get("draft.my_slot") or 1)
    with ESPNClient(cfg) as client:
        from .scoring import build_scoring

        rules = build_scoring(cfg, client.settings())

    from .history import HistoryStore
    from .history.backtest import backtest, summarize

    store = HistoryStore(cfg)
    seasons = store.available_seasons()
    if not seasons:
        console.print("[red]No historical seasons available.[/red]")
        raise typer.Exit(code=1)

    console.print(f"[dim]Replaying {seasons} from slot {slot}, {runs} runs each…[/dim]")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        df = backtest(store, rules, cfg, seasons, slot=slot, runs=runs, rounds=rounds)
    if df.empty:
        console.print("[yellow]Not enough data to backtest.[/yellow]")
        raise typer.Exit(code=1)

    summary = summarize(df)
    base = float(summary[summary["strategy"] == "bpa"]["mean_points"].iloc[0])

    table = Table(title=f"Strategy backtest — slot {slot}, seasons {seasons}")
    for col in ("strategy", "mean lineup pts", "sd", "vs bpa"):
        table.add_column(col)
    for _, r in summary.iterrows():
        delta = (r["mean_points"] / base - 1) * 100
        table.add_row(
            r["strategy"], f"{r['mean_points']:.0f}", f"{r['sd']:.0f}", f"{delta:+.1f}%"
        )
    console.print(table)
    console.print(
        "\n[dim]Season-to-season spread is around 100 points, so differences "
        "under ~3% are noise. Opponents here follow ADP, which structurally "
        "favours best-player-available; read this as 'VONA is not proven "
        "better', not as 'VONA is worse'.[/dim]"
    )


@research_app.command("show")
def research_show() -> None:
    """Show the constants currently in force, measured or prior."""
    from .calibration import PRIOR_CV, reload_calibration
    from .draft.engine import adp_noise

    cal = reload_calibration()
    console.print(f"[bold]{cal.describe()}[/bold]\n")

    table = Table(title="Positional volatility (CV)")
    for col in ("position", "in force", "prior", "source"):
        table.add_column(col)
    for pos in ("QB", "RB", "WR", "TE", "K", "D/ST"):
        measured = cal.is_measured and pos not in ("K", "D/ST")
        table.add_row(
            pos, f"{cal.cv(pos):.3f}", f"{PRIOR_CV[pos]:.3f}",
            "measured" if measured else "prior",
        )
    console.print(table)

    t2 = Table(title="ADP deviation (sd, in picks)")
    for col in ("pick", "in force"):
        t2.add_column(col)
    for pk in (1, 6, 12, 24, 48, 72, 96, 120, 160, 200):
        t2.add_row(str(pk), f"{adp_noise(pk):.1f}")
    console.print(t2)

    if cal.manager_reach:
        t3 = Table(title="Manager reach (+ = drafts earlier than consensus)")
        for col in ("manager", "mean reach"):
            t3.add_column(col)
        for name, val in sorted(cal.manager_reach.items(), key=lambda kv: -kv[1]):
            t3.add_row(name, f"{val:+.2f}")
        console.print(t3)


if __name__ == "__main__":
    app()
