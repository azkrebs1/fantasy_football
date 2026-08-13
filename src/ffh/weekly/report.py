"""The weekly briefing: lineup, start/sit, waivers, trades, matchup.

Produces markdown so it drops straight into research/ and reads well in the UI.
The numbers here are the deterministic half of the weekly workflow; the agents
layer news, matchup context and judgment on top.
"""

from __future__ import annotations

import datetime as dt

from ..config import Config, load_config
from ..espn.client import ESPNClient
from ..league import Matchup, load_matchups, load_teams, my_matchup, my_team
from ..models import FantasyTeam, Player, RosterSettings
from ..scoring import ScoringRules, score_player_week
from ..valuation import Board, build_board
from .lineup import optimize_lineup, start_sit_advice
from .trades import find_trades
from .waivers import rank_waivers


def week_scorer(rules: ScoringRules, season: int, week: int, weeks_total: int = 17):
    """Expected points for a single week, injury-adjusted.

    Uses ESPN's weekly projection when present, otherwise prorates the season
    projection -- which is what you want in the preseason.
    """

    def score(p: Player) -> float:
        weekly = score_player_week(p, rules, season, week)
        if weekly <= 0:
            weekly = p.blended_points / max(1, weeks_total)
        return round(weekly * p.availability, 2)

    return score


def build_weekly_report(
    week: int | None = None,
    config: Config | None = None,
    board: Board | None = None,
    include_trades: bool = True,
) -> str:
    cfg = config or load_config()
    client = ESPNClient(cfg)
    try:
        board = board or build_board(cfg, client)
        rules = board.rules
        roster: RosterSettings = board.roster or RosterSettings(teams=cfg.num_teams)

        from ..league import current_week

        week = week or current_week(client, cfg)
        scorer = week_scorer(rules, cfg.season, week)

        teams = load_teams(client, board, cfg)
        me = my_team(teams, cfg)
        if me is None:
            return (
                "# Weekly report\n\n"
                "`league.my_team_id` isn't set in config/league.yaml. "
                "Run `ffh league teams` to find it.\n"
            )

        others = [t for t in teams if t.id != me.id]
        matchups = load_matchups(client, week, teams)
        mine = my_matchup(matchups, me.id)

        out: list[str] = []
        out.append(f"# Week {week} briefing -- {me.name}")
        out.append(f"_generated {dt.datetime.now():%Y-%m-%d %H:%M} | {rules.describe()}_\n")

        # -- matchup -----------------------------------------------------
        if mine:
            opp_id = mine.away_id if mine.home_id == me.id else mine.home_id
            opp = next((t for t in teams if t.id == opp_id), None)
            out.append("## Matchup\n")
            if opp:
                my_proj = optimize_lineup(me.roster, roster, scorer).total
                opp_proj = optimize_lineup(opp.roster, roster, scorer).total
                edge = my_proj - opp_proj
                verdict = (
                    "you're favored" if edge > 0 else "you're the underdog"
                )
                out.append(
                    f"**{me.name} {my_proj:.1f}** vs **{opp.name} {opp_proj:.1f}** "
                    f"({edge:+.1f}, {verdict}).\n"
                )
                if edge < -12:
                    out.append(
                        "> Large projected deficit. Favour high-variance starts -- "
                        "the safe lineup loses this one.\n"
                    )
                elif edge > 12:
                    out.append(
                        "> Comfortable favourite. Take the floor, not the ceiling.\n"
                    )

        # -- lineup ------------------------------------------------------
        lineup = optimize_lineup(me.roster, roster, scorer)
        out.append("## Optimal lineup\n")
        out.append("```")
        out.append(lineup.render())
        out.append("```\n")

        advice = start_sit_advice(
            me.roster, roster, float(cfg.get("weekly.start_sit_threshold", 0.75)), scorer
        )
        if advice:
            out.append("## Start / sit notes\n")
            out.extend(f"- {a}" for a in advice)
            out.append("")

        injured = [p for p in me.roster if p.availability < 1.0]
        if injured:
            out.append("## Injury watch\n")
            for p in sorted(injured, key=lambda x: x.availability):
                out.append(
                    f"- **{p.name}** ({p.position}, {p.pro_team}) -- "
                    f"{p.injury_status}, availability {p.availability:.0%}"
                )
            out.append("")

        # -- waivers -----------------------------------------------------
        try:
            raw_fa = client.free_agents(week)
            from ..models import parse_player

            free_agents = [
                fa
                for fa in (parse_player(e, cfg.season) for e in raw_fa)
                if fa is not None
            ]
            # Prefer the fully-valued version from the board when we have it.
            free_agents = [board.by_id(fa.id) or fa for fa in free_agents]
            targets = rank_waivers(me, free_agents, roster, cfg, scorer=scorer)
            if targets:
                out.append("## Waiver targets\n")
                for t in targets[:8]:
                    out.append(
                        f"- **{t.player.name}** ({t.player.position}, "
                        f"{t.player.pro_team}) -- {t.reason}"
                        + (f" _drop {t.drop_candidate.name}_" if t.drop_candidate else "")
                    )
                out.append("")
        except Exception as exc:  # noqa: BLE001
            out.append(f"_waiver scan unavailable: {exc}_\n")

        # -- trades ------------------------------------------------------
        if include_trades:
            proposals = find_trades(me, others, roster, cfg, scorer=scorer)
            out.append("## Trade ideas\n")
            if proposals:
                for t in proposals[:6]:
                    out.append(f"- {t.describe()}")
            else:
                out.append(
                    "_No mutually beneficial trades found above the "
                    f"{cfg.get('weekly.trade_min_edge', 5.0)} point threshold._"
                )
            out.append("")

        out.append("---")
        out.append(
            "_Numbers are ffh's; context is the agents'. Run "
            "`/weekly-review` for the researched version._"
        )
        return "\n".join(out)
    finally:
        client.close()


def save_report(text: str, week: int, root=None) -> str:
    from ..config import RESEARCH_DIR

    root = root or RESEARCH_DIR
    root.mkdir(parents=True, exist_ok=True)
    path = root / f"{dt.date.today():%Y-%m-%d}-week{week:02d}-briefing.md"
    path.write_text(text, encoding="utf-8")
    return str(path)
