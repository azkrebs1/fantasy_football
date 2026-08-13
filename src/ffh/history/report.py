"""Run every study, write the calibration, and produce a readable report."""

from __future__ import annotations

import datetime as dt

import pandas as pd

from ..calibration import (
    PRIOR_CV,
    PRIOR_NOISE_INTERCEPT,
    PRIOR_NOISE_SLOPE,
    write_calibration,
)
from ..config import RESEARCH_DIR, Config
from ..scoring import ScoringRules
from .store import HistoryStore
from .studies import (
    empirical_replacement,
    hit_rate_by_round,
    positional_volatility,
    reach_model,
    value_curve,
)


def run_research(
    config: Config, rules: ScoringRules, seasons: list[int] | None = None
) -> tuple[str, dict]:
    """Execute the full research pass. Returns (markdown report, calibration)."""
    store = HistoryStore(config)
    seasons = seasons or store.available_seasons()
    if not seasons:
        return (
            "# Draft research\n\nNo historical seasons were retrievable. "
            "Check ESPN credentials and network access.\n",
            {},
        )

    vol = positional_volatility(store, rules, seasons)
    repl = empirical_replacement(store, rules, seasons, teams=config.num_teams)
    hits = hit_rate_by_round(store, rules, seasons, teams=config.num_teams)
    current_names = store.team_names(config.season - 1) or store.team_names(
        max(seasons)
    )
    per_team, noise = reach_model(store, rules, seasons, current_names)
    curve = value_curve(store, rules, seasons)

    # --- write the calibration ------------------------------------------
    cv = {}
    if not vol.empty:
        for _, r in vol.iterrows():
            value = r["cv_residual"] if pd.notna(r["cv_residual"]) else r["cv_raw"]
            if pd.notna(value):
                cv[r["position"]] = float(value)
    # Kickers and defenses aren't measurable here; keep their priors.
    for pos in ("K", "D/ST"):
        cv.setdefault(pos, PRIOR_CV[pos])

    noise_payload = {
        "intercept": noise.get("intercept", PRIOR_NOISE_INTERCEPT),
        "slope": noise.get("slope", PRIOR_NOISE_SLOPE),
        "curve": noise.get("curve", []),
        "fit_range": noise.get("fit_range"),
        "n_picks": noise.get("n_picks"),
    }
    reach = (
        dict(zip(per_team["team"], per_team["mean_reach"]))
        if not per_team.empty
        else {}
    )
    replacement = (
        dict(zip(repl["position"], repl["replacement_points"])) if not repl.empty else {}
    )
    hit_map = dict(zip(hits["round"], hits["hit_rate"])) if not hits.empty else {}

    path = write_calibration(cv, noise_payload, reach, replacement, hit_map, seasons)

    # --- report ----------------------------------------------------------
    out: list[str] = []
    out.append("# Draft research — measured from league history")
    out.append(
        f"_{dt.datetime.now():%Y-%m-%d %H:%M} · seasons {seasons} · "
        f"{rules.describe()}_\n"
    )
    out.append(
        "Every number below is measured from this league's own drafts joined to "
        "actual production from nflverse, scored under the league's real rules. "
        "Consensus ADP comes from FantasyFootballCalculator's 12-team PPR "
        "aggregate for each season.\n"
    )
    out.append(f"Calibration written to `{path.relative_to(path.parents[1])}`.\n")

    out.append("## Positional volatility — the risk model was badly wrong\n")
    if not vol.empty:
        out.append(
            "`cv_residual` is the spread of outcomes *after* accounting for where "
            "a player was drafted — the surprise left once you know the market's "
            "opinion. That is what belongs in a risk model.\n"
        )
        out.append("| pos | n | mean pts | measured CV | prior CV | change |")
        out.append("|---|---|---|---|---|---|")
        for _, r in vol.iterrows():
            measured = r["cv_residual"] if pd.notna(r["cv_residual"]) else r["cv_raw"]
            prior = PRIOR_CV[r["position"]]
            out.append(
                f"| {r['position']} | {int(r['n'])} | {r['mean_points']:.0f} | "
                f"{measured:.3f} | {prior:.3f} | {measured / prior:.1f}x |"
            )
        out.append("")

    out.append("## How far this league strays from consensus\n")
    if noise.get("curve"):
        out.append(
            f"Fitted on {noise.get('n_picks')} picks with a consensus ADP, "
            f"{noise.get('fit_range')}. "
            f"Prior was `noise = {PRIOR_NOISE_INTERCEPT} + {PRIOR_NOISE_SLOPE} × pick`; "
            f"measured is `{noise.get('formula')}`.\n"
        )
        out.append("| pick | measured sd | prior sd |")
        out.append("|---|---|---|")
        for pick, sd in noise["curve"]:
            prior = PRIOR_NOISE_INTERCEPT + PRIOR_NOISE_SLOPE * pick
            out.append(f"| {pick} | {sd:.1f} | {prior:.1f} |")
        out.append("")

    if not per_team.empty:
        out.append("### Manager tendencies\n")
        out.append(
            "`mean reach` = consensus ADP minus actual pick. **Positive means "
            "they take players earlier than consensus**; negative means they let "
            "value come to them. Grouped by team id, because managers rename "
            "their teams most seasons.\n"
        )
        out.append(
            "> The whole column skews negative because this is a keeper league "
            "and the consensus ADP is not: roughly a dozen elite players are off "
            "the board before pick 1, so everyone appears to get value. Read the "
            "*differences* between managers, not the absolute level.\n"
        )
        out.append("| manager | picks | mean reach | sd |")
        out.append("|---|---|---|---|")
        for _, r in per_team.iterrows():
            out.append(
                f"| {r['team']} | {int(r['picks'])} | {r['mean_reach']:+.2f} | "
                f"{r['sd_reach']:.1f} |"
            )
        out.append("")

    out.append("## What a pick is actually worth\n")
    if not curve.by_pick.empty:
        out.append("| pick | expected points |")
        out.append("|---|---|")
        for pk in (1, 6, 12, 19, 24, 36, 42, 54, 72, 96, 120, 156, 190):
            out.append(f"| {pk} | {curve.expected_at(pk):.0f} |")
        out.append("")

    out.append("## Hit rate by round\n")
    if not hits.empty:
        out.append(
            "A 'hit' is a pick that finished the season inside the number of "
            "players actually started at that position in a 12-team league "
            "(QB12, RB30, WR30, TE13).\n"
        )
        out.append("| round | hit rate | mean points | n |")
        out.append("|---|---|---|---|")
        for _, r in hits.iterrows():
            out.append(
                f"| {int(r['round'])} | {r['hit_rate']:.0%} | "
                f"{r['mean_points']:.0f} | {int(r['n'])} |"
            )
        out.append("")

    out.append("## Replacement level, measured\n")
    if not repl.empty:
        out.append("| pos | rank | actual points |")
        out.append("|---|---|---|")
        for _, r in repl.iterrows():
            out.append(
                f"| {r['position']} | {int(r['rank'])} | {r['replacement_points']:.0f} |"
            )
        out.append("")

    out.append("## Caveats\n")
    out.append(
        "- Kickers and defenses are excluded: nflverse keeps their production in "
        "separate datasets, so including them would score every kicker as a "
        "zero-point bust.\n"
        "- ESPN does not retain preseason projections for past seasons, so this "
        "grades the *market* (where players were actually drafted), not ESPN's "
        "projections specifically.\n"
        "- Consensus ADP covers roughly the top 250 players. Past pick ~130 the "
        "only picks with an ADP are ones that fell a long way, so the noise "
        "curve is held flat beyond that rather than extrapolated.\n"
        "- Per-manager tendencies rest on ~65 picks each and are weak evidence "
        "individually; use them as a tiebreaker, not a prediction.\n"
        "- Team *ids* are stable across seasons but team *names* are not, so "
        "managers are tracked by id and labelled with their current name.\n"
        "- Reach is measured against redraft ADP while this is a keeper league, "
        "so the level is offset; only relative differences and spread are used.\n"
    )

    return "\n".join(out), {
        "cv": cv,
        "noise": noise_payload,
        "seasons": seasons,
        "path": str(path),
    }


def save_report(text: str) -> str:
    RESEARCH_DIR.mkdir(parents=True, exist_ok=True)
    path = RESEARCH_DIR / f"{dt.date.today():%Y-%m-%d}-draft-research.md"
    path.write_text(text, encoding="utf-8")
    return str(path)
