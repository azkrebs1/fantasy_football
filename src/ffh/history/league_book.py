"""Generate research/league-book.md: a dossier on the other eleven managers.

Most fantasy advice models opponents as an anonymous ADP curve. In a twelve-team
keeper league the same people draft every year, and their habits are measurable
from five seasons of real picks. That's an edge the projection model can't see.

Everything here is computed from data. Where a number is too thin to trust, it
says so rather than dressing a guess up as a finding.
"""

from __future__ import annotations

import datetime as dt

import pandas as pd

from ..config import RESEARCH_DIR, Config
from ..espn.client import ESPNClient, ESPNError
from ..scoring import ScoringRules
from .store import HistoryStore
from .studies import SKILL, manager_profiles, positional_run_profile

# Per-manager samples are ~5 seasons; below this many observations a "tendency"
# is indistinguishable from coincidence.
MIN_SEASONS_FOR_SIGNAL = 4


def _draft_context(config: Config) -> tuple[dict[int, int], list[tuple[int, int, int]], dict[int, str]]:
    """Current draft slots, keeper-reserved picks, and current team names."""
    slots: dict[int, int] = {}
    reserved: list[tuple[int, int, int]] = []
    names: dict[int, str] = {}
    try:
        with ESPNClient(config) as client:
            from ..draft.live import draft_meta_from_espn
            from ..league import load_teams

            meta = draft_meta_from_espn(client)
            if meta:
                slots = meta.slots
                reserved = meta.reserved_keepers
            names = {t.id: t.name for t in load_teams(client, None, config)}
    except ESPNError:
        pass
    return slots, reserved, names


def build_league_book(
    config: Config, rules: ScoringRules, seasons: list[int] | None = None
) -> str:
    store = HistoryStore(config)
    seasons = seasons or store.available_seasons()
    if not seasons:
        return "# League book\n\nNo historical seasons retrievable.\n"

    slots, reserved, names = _draft_context(config)
    profiles = manager_profiles(store, rules, seasons, names)
    runs = positional_run_profile(store, rules, seasons)
    decay = positional_decay(store, rules, seasons)
    me = config.my_team_id

    reserved_by_team = {tid: rnd for tid, rnd, _ in reserved}

    out: list[str] = []
    out.append("# League book")
    out.append(
        f"_{dt.datetime.now():%Y-%m-%d %H:%M} · seasons {seasons} · "
        f"{rules.describe()}_\n"
    )
    out.append(
        "Measured from this league's own drafts, joined to actual production and "
        "rescored under the league's real rules. Managers are tracked by team id "
        "because names change most years.\n"
    )

    # --- the scarcity clock ---------------------------------------------
    out.append("## The scarcity clock\n")
    out.append(
        "Average number of each position drafted by the end of each round, "
        "across all twelve teams. This is when waiting stops being an option.\n"
    )
    if not runs.empty:
        rounds = [1, 2, 3, 4, 5, 6, 8, 10]
        out.append("| round | " + " | ".join(SKILL) + " |")
        out.append("|---|" + "---|" * len(SKILL))
        for rnd in rounds:
            cells = []
            for pos in SKILL:
                row = runs[(runs["position"] == pos) & (runs["round"] == rnd)]
                cells.append(f"{row['avg_taken_by_end'].iloc[0]:.0f}" if len(row) else "–")
            out.append(f"| {rnd} | " + " | ".join(cells) + " |")
        out.append("")

        # Where does each position cross the number of starters needed?
        needed = {"QB": 12, "RB": 24, "WR": 24, "TE": 12}
        notes = []
        for pos, target in needed.items():
            sub = runs[(runs["position"] == pos) & (runs["avg_taken_by_end"] >= target)]
            if len(sub):
                notes.append(
                    f"**{pos}**: {target} gone by end of round {int(sub['round'].iloc[0])}"
                )
        if notes:
            out.append("Starter supply exhausted: " + "; ".join(notes) + ".\n")

    # --- per manager -----------------------------------------------------
    out.append("## Managers\n")
    if profiles.empty:
        out.append("_No per-manager data available._\n")
    else:
        out.append(
            "`first QB/RB/WR/TE` is the median round in which that manager takes "
            "their first player at the position. `reach` is consensus ADP minus "
            "actual pick, so positive means they draft earlier than consensus — "
            "read the differences between managers, not the level (this is a "
            "keeper league measured against redraft ADP, so everyone skews "
            "negative).\n"
        )
        out.append(
            "| manager | slot | keeper costs | first QB | first RB | first WR | "
            "first TE | reach |"
        )
        out.append("|---|---|---|---|---|---|---|---|")
        for _, r in profiles.iterrows():
            tid = int(r["team_id"])
            slot = slots.get(tid)
            kr = reserved_by_team.get(tid)
            marker = " **(you)**" if me is not None and tid == me else ""
            out.append(
                f"| {r['team']}{marker} | {slot if slot else '–'} | "
                f"{'R' + str(kr) if kr else 'none declared'} | "
                + " | ".join(
                    f"{r[f'first_{p}']:.0f}" if pd.notna(r[f"first_{p}"]) else "–"
                    for p in SKILL
                )
                + f" | {r['mean_reach']:+.1f} |"
            )
        out.append("")

        thin = profiles[profiles["seasons"] < MIN_SEASONS_FOR_SIGNAL]
        if len(thin):
            out.append(
                "> Thin sample (fewer than "
                f"{MIN_SEASONS_FOR_SIGNAL} seasons of data): "
                + ", ".join(thin["team"].tolist())
                + ". Treat their rows as noise.\n"
            )

    # --- implications ----------------------------------------------------
    out.append("## Implications for our draft\n")
    out.extend(_implications(profiles, runs, slots, reserved_by_team, config, decay))

    out.append("\n## How to read this\n")
    out.append(
        "- Per-manager rows rest on roughly 65 picks each. That is enough to see "
        "a strong habit and not enough to predict a single pick. Use them as "
        "tiebreakers.\n"
        f"- {len(reserved_by_team)} of {config.num_teams} keepers are declared "
        "so far. Until the rest arrive, the board assumes players who will "
        "actually be kept are still available.\n"
        "- Kickers and defenses are excluded throughout; their production lives "
        "in a separate dataset.\n"
    )
    return "\n".join(out)


def positional_decay(
    store: HistoryStore, rules: ScoringRules, seasons: list[int]
) -> dict[str, float]:
    """How much of an early pick's production a late pick at the same position
    actually returns, averaged over seasons.

    Ratio of expected points at ADP ~80 to expected points at ADP ~10. Near 1.0
    means the position is flat and can be waited on; 0.5 means waiting costs
    real points. Measured, because asserting "you can wait on X" without
    checking is how bad draft advice gets written.
    """
    from .backtest import _expectation_curve, build_pool

    ratios: dict[str, list[float]] = {}
    for season in seasons:
        pool = build_pool(store, rules, season)
        if pool is None:
            continue
        curves = _expectation_curve(pool)
        for pos, curve in curves.items():
            if not curve:
                continue
            early = curve.get(10)
            late = curve.get(80)
            if early and late and early > 0:
                ratios.setdefault(pos, []).append(late / early)
    return {
        pos: sum(vals) / len(vals) for pos, vals in ratios.items() if vals
    }


def _implications(
    profiles: pd.DataFrame,
    runs: pd.DataFrame,
    slots: dict[int, int],
    reserved: dict[int, int],
    config: Config,
    decay_ratio: dict[str, float] | None = None,
) -> list[str]:
    """Concrete, numeric statements specific enough to change a pick."""
    decay_ratio = decay_ratio or {}
    out: list[str] = []
    if profiles.empty:
        return ["_Not enough data._"]

    me = config.my_team_id
    my_slot = slots.get(me) if me else config.get("draft.my_slot")

    # 1. Where the starter supply actually runs out. This matters far more than
    #    "everyone takes a RB early", which is true in every league.
    starters_needed = {"QB": 12, "RB": 24, "WR": 24, "TE": 12}
    exhaust: dict[str, int] = {}
    if not runs.empty:
        for pos, target in starters_needed.items():
            sub = runs[(runs["position"] == pos) & (runs["avg_taken_by_end"] >= target)]
            if len(sub):
                exhaust[pos] = int(sub["round"].iloc[0])
    if exhaust:
        order = sorted(exhaust.items(), key=lambda kv: kv[1])
        first_pos, first_rnd = order[0]
        out.append(
            "- **"
            + ", ".join(f"{p} starters gone by round {r}" for p, r in order)
            + f".** {first_pos} is the tightest position in this league, not "
            f"whichever one generic rankings say — plan the first "
            f"{first_rnd} rounds around it."
        )
        if "WR" in exhaust and "RB" in exhaust and exhaust["WR"] < exhaust["RB"]:
            out.append(
                f"- **Receiver runs out before running back here** (round "
                f"{exhaust['WR']} vs {exhaust['RB']}), which is the opposite of "
                "the usual advice. At 0.5 PPR that gap matters: the WR2 slot is "
                "harder to fill late than the RB2 slot."
            )

    # 2. Positions we can wait on -- but only claim "flat" where it's measured.
    for pos in ("QB", "TE"):
        col = f"first_{pos}"
        if col not in profiles or profiles[col].isna().all():
            continue
        median = profiles[col].median()
        decay = decay_ratio.get(pos)
        if decay is None:
            shape = ""
        elif decay >= 0.9:
            shape = (
                f" The expected-points curve at {pos} is nearly flat "
                f"(a late {pos} returns {decay:.0%} of an early one), so paying "
                "up early buys almost nothing."
            )
        else:
            shape = (
                f" But {pos} value does decline with ADP (a late one returns "
                f"only {decay:.0%} of an early one), so this is a real trade-off, "
                "not a free wait."
            )
        out.append(
            f"- **First {pos} goes in round {median:.0f} on median.**"
            + (f" This league waits on {pos}." if median >= 6 else
               f" This league takes {pos} earlier than most.")
            + shape
        )

    # 3. Keeper effects on the pool.
    if reserved:
        rounds = sorted(reserved.values())
        out.append(
            f"- **{len(reserved)} keepers declared so far**, burning picks in "
            f"rounds {', '.join(str(r) for r in rounds)}. Those teams have no "
            f"pick in those rounds, which slightly accelerates the picks around "
            f"them. {config.num_teams - len(reserved)} keepers are still "
            f"unknown — the board is optimistic until they land."
        )

    # 4. Our slot's structural position.
    if my_slot:
        teams = config.num_teams
        out.append(
            f"- **From slot {my_slot} we pick {my_slot}, {2 * teams - my_slot + 1}, "
            f"{2 * teams + my_slot}…** — a {2 * (teams - my_slot)}-pick gap between "
            f"our first and second selections, then a "
            f"{2 * (my_slot - 1)}-pick gap. The long gap is where tier cliffs "
            f"hurt most; the short one is where we can afford to wait."
        )

    # 5. Aggressiveness, centred on the league so the sign actually means
    #    something. Raw reach is all-negative here because consensus ADP comes
    #    from redraft leagues while this one has keepers; subtracting the league
    #    mean removes that offset and leaves the real between-manager signal.
    if "mean_reach" in profiles and profiles["mean_reach"].notna().any():
        centred = profiles.dropna(subset=["mean_reach"]).copy()
        league_mean = centred["mean_reach"].mean()
        centred["rel"] = centred["mean_reach"] - league_mean
        eager = centred.nlargest(3, "rel")
        patient = centred.nsmallest(3, "rel")
        out.append(
            f"- **Relative to the league average ({league_mean:+.1f}), the "
            "managers who reach earliest are:** "
            + ", ".join(f"{r['team']} ({r['rel']:+.1f})" for _, r in eager.iterrows())
            + "; **the most patient are:** "
            + ", ".join(f"{r['team']} ({r['rel']:+.1f})" for _, r in patient.iterrows())
            + ". The spread is only "
            f"{centred['rel'].max() - centred['rel'].min():.0f} picks across the "
            "whole league, so this is a tiebreaker at best — but if one of the "
            "eager three picks immediately before us, assume the board is a "
            "player shorter than it looks."
        )

    return out


def save_league_book(text: str) -> str:
    RESEARCH_DIR.mkdir(parents=True, exist_ok=True)
    path = RESEARCH_DIR / "league-book.md"
    path.write_text(text, encoding="utf-8")
    return str(path)
