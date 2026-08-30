"""Turn raw ESPN data into a ranked, tiered, risk-adjusted player board.

Pipeline
--------
1. Pull the player pool from ESPN (raw stat lines, not ESPN's point totals).
2. Re-score every projected and prior-season line under YOUR scoring rules.
3. Blend the sources by the weights in config/league.yaml.
4. Apply agent-authored adjustments from config/adjustments.yaml.
5. Compute replacement level -> VORP -> tiers.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .config import CONFIG_DIR, Config, load_config
from .espn.client import ESPNClient
from .espn.constants import INJURY_AVAILABILITY, PRESEASON_INJURY_AVAILABILITY
from .models import Player, RosterSettings, parse_player, parse_roster_settings
from .scoring import ScoringRules, build_scoring

log = logging.getLogger(__name__)

RISK_MULTIPLIER = {"low": 0.8, "medium": 1.0, "high": 1.3}


def cv_for(position: str) -> float:
    """Season-total coefficient of variation for a position.

    Measured from this league's draft history when a calibration exists (see
    `ffh research run`); otherwise the reasoned prior in calibration.py.
    """
    from .calibration import load_calibration

    return load_calibration().cv(position)


@dataclass
class Adjustment:
    name: str
    points_multiplier: float = 1.0
    points_delta: float = 0.0
    risk: str | None = None
    tier_shift: int = 0
    adp_delta: float = 0.0
    note: str | None = None
    source: str | None = None
    expires: dt.date | None = None
    # When the research was written. Distinct from `expires`: an entry can be
    # unexpired and still stale, which is what matters for a camp report.
    written: dt.date | None = None

    @property
    def active(self) -> bool:
        return self.expires is None or self.expires >= dt.date.today()


@dataclass
class Board:
    """The full valuation output. Everything else consumes this."""

    players: list[Player] = field(default_factory=list)
    rules: ScoringRules | None = None
    roster: RosterSettings | None = None
    replacement: dict[str, float] = field(default_factory=dict)
    targets: list[str] = field(default_factory=list)
    avoid: list[str] = field(default_factory=list)
    generated_at: dt.datetime = field(default_factory=dt.datetime.now)

    def by_name(self, name: str) -> Player | None:
        key = _norm(name)
        for p in self.players:
            if _norm(p.name) == key:
                return p
        # fall back to a forgiving contains-match
        for p in self.players:
            if key and key in _norm(p.name):
                return p
        return None

    def by_id(self, pid: int) -> Player | None:
        return next((p for p in self.players if p.id == pid), None)

    def ranked(self, position: str | None = None, limit: int | None = None) -> list[Player]:
        pool = [p for p in self.players if position is None or p.position == position]
        pool.sort(key=lambda p: p.vorp, reverse=True)
        return pool[:limit] if limit else pool

    def available(self, taken_ids: set[int], **kw) -> list[Player]:
        return [p for p in self.ranked(**kw) if p.id not in taken_ids]


def _norm(name: str) -> str:
    return "".join(c for c in (name or "").lower() if c.isalnum())


def _as_date(value: object) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str):
        try:
            return dt.date.fromisoformat(value)
        except ValueError:
            return None
    return None


# --- injury availability ----------------------------------------------------
def is_preseason(settings_payload: dict | None) -> bool:
    """True when the league's first scoring period hasn't been played yet.

    Read from ESPN rather than a date we'd have to maintain: `latestScoringPeriod`
    is 0 all summer and becomes >= `firstScoringPeriod` once week 1 scores. If
    ESPN is unreachable we assume in-season, because that's the conservative
    reading -- it keeps the stricter haircut rather than silently inflating
    injured players.
    """
    status = (settings_payload or {}).get("status") or {}
    latest = status.get("latestScoringPeriod")
    first = status.get("firstScoringPeriod")
    if latest is None or first is None:
        return False
    return int(latest) < int(first)


def injury_availability(status: str | None, preseason: bool) -> float:
    """Season-long availability multiplier for an injury designation."""
    table = PRESEASON_INJURY_AVAILABILITY if preseason else INJURY_AVAILABILITY
    return table.get((status or "ACTIVE").upper(), 1.0)


# --- adjustments ------------------------------------------------------------
def load_adjustments(path: Path | None = None) -> tuple[dict[str, Adjustment], list[str], list[str]]:
    path = path or CONFIG_DIR / "adjustments.yaml"
    if not path.exists():
        return {}, [], []
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    adjustments: dict[str, Adjustment] = {}
    for entry in raw.get("players") or []:
        if not isinstance(entry, dict) or not entry.get("name"):
            continue
        expires = _as_date(entry.get("expires"))
        written = _as_date(entry.get("date"))
        adj = Adjustment(
            name=entry["name"],
            points_multiplier=float(entry.get("points_multiplier", 1.0) or 1.0),
            points_delta=float(entry.get("points_delta", 0.0) or 0.0),
            risk=entry.get("risk"),
            tier_shift=int(entry.get("tier_shift", 0) or 0),
            adp_delta=float(entry.get("adp_delta", 0.0) or 0.0),
            note=entry.get("note"),
            source=entry.get("source"),
            expires=expires,
            written=written,
        )
        if adj.active:
            adjustments[_norm(adj.name)] = adj
        else:
            log.info("skipping expired adjustment for %s", adj.name)

    targets = [str(x) for x in (raw.get("targets") or [])]
    avoid = [str(x) for x in (raw.get("avoid") or [])]
    return adjustments, targets, avoid


# --- replacement level ------------------------------------------------------
def replacement_ranks(roster: RosterSettings, config: Config) -> dict[str, int]:
    """The rank at each position where 'startable' stops and 'streamer' begins."""
    configured = config.get("model.replacement_level")
    if isinstance(configured, dict):
        return {k: int(v) for k, v in configured.items()}

    ranks: dict[str, int] = {}
    for pos in ("QB", "RB", "WR", "TE", "K", "D/ST"):
        starters = roster.starting_count(pos)
        if starters <= 0:
            continue
        n = roster.teams * starters
        # A little padding for positions people carry depth at.
        if pos in ("RB", "WR"):
            n += roster.teams * 0.4
        ranks[pos] = max(1, int(round(n)))
    return ranks


def compute_replacement(players: list[Player], ranks: dict[str, int]) -> dict[str, float]:
    replacement: dict[str, float] = {}
    for pos, rank in ranks.items():
        pool = sorted(
            (p.blended_points for p in players if p.position == pos), reverse=True
        )
        if not pool:
            replacement[pos] = 0.0
        elif len(pool) >= rank:
            # average a small window around the cutoff -> less jumpy than one guy
            lo = max(0, rank - 2)
            hi = min(len(pool), rank + 1)
            window = pool[lo:hi] or pool[-1:]
            replacement[pos] = sum(window) / len(window)
        else:
            replacement[pos] = pool[-1]
    return replacement


# --- tiers ------------------------------------------------------------------
def assign_tiers(players: list[Player], position: str) -> None:
    pool = sorted(
        [p for p in players if p.position == position], key=lambda p: p.vorp, reverse=True
    )
    if not pool:
        return

    gaps = [pool[i].vorp - pool[i + 1].vorp for i in range(len(pool) - 1)]
    if not gaps:
        pool[0].tier = 1
        return

    positive = sorted(g for g in gaps if g > 0)
    if positive:
        median_gap = positive[len(positive) // 2]
    else:
        median_gap = 0.0
    # A tier break is a gap meaningfully larger than the typical gap.
    threshold = max(median_gap * 2.2, 4.0)

    tier = 1
    pool[0].tier = 1
    for i, gap in enumerate(gaps):
        if gap >= threshold:
            tier += 1
        pool[i + 1].tier = tier

    for p in pool:
        adj_shift = getattr(p, "_tier_shift", 0)
        if adj_shift and p.tier is not None:
            p.tier = max(1, p.tier + adj_shift)


# --- main entry point -------------------------------------------------------
def build_board(
    config: Config | None = None,
    client: ESPNClient | None = None,
    player_limit: int = 700,
    use_cache: bool = True,
) -> Board:
    cfg = config or load_config()
    owns_client = client is None
    client = client or ESPNClient(cfg)

    try:
        settings_payload = client.settings()
    except Exception as exc:  # noqa: BLE001 - degrade to offline defaults
        log.warning("could not read league settings (%s); using fallback scoring", exc)
        settings_payload = None

    rules = build_scoring(cfg, settings_payload)

    if cfg.get("roster.autodetect", True) and settings_payload:
        roster = parse_roster_settings(settings_payload)
    else:
        roster = RosterSettings(
            slots={k: int(v) for k, v in (cfg.get("roster.starters") or {}).items()},
            bench=int(cfg.get("roster.bench", 6)),
            ir=int(cfg.get("roster.ir", 1)),
            teams=cfg.num_teams,
        )

    raw_players = client.players(limit=player_limit, use_cache=use_cache)
    players: list[Player] = []
    for entry in raw_players:
        p = parse_player(entry, cfg.season)
        if p and p.position != "UNKNOWN":
            players.append(p)

    # Sleeper's injury detail is more current than ESPN's, so fold it in before
    # anything is valued -- the availability haircut depends on it.
    if cfg.get("data.use_sleeper", True):
        try:
            from .sources.sleeper import SleeperSource

            matched = SleeperSource(cfg).enrich(players)
            log.info("enriched %d/%d players from Sleeper", matched, len(players))
        except Exception as exc:  # noqa: BLE001 - supplemental source, never fatal
            log.warning("Sleeper enrichment skipped: %s", exc)

    adjustments, targets, avoid = load_adjustments()
    weights = cfg.get("model.projection_sources", {}) or {}
    w_espn = float(weights.get("espn", 0.6))
    w_prior = float(weights.get("prior_season", 0.25))
    total_w = w_espn + w_prior
    if total_w <= 0:
        w_espn, w_prior, total_w = 1.0, 0.0, 1.0

    # How much of a stated research adjustment actually lands. Research used to
    # be treated as a third "projection source" weighted at 0.15, which meant a
    # scout writing +12% moved the player by 1.8% -- the adjustment was very
    # nearly inert, and nothing said so. Shrinkage toward the unadjusted
    # projection is right (a camp report is weaker evidence than a season of
    # data), but it needs to be an explicit, named knob rather than a side
    # effect of a weight that looked like it meant something else.
    confidence = float(cfg.get("model.research_confidence", 0.6))
    confidence = max(0.0, min(1.0, confidence))

    risk_aversion = float(cfg.get("model.risk_aversion", 0.3))

    # `auto` (the default) asks ESPN; true/false force it for what-ifs.
    knob = cfg.get("data.preseason_injury_weights", "auto")
    if isinstance(knob, bool):
        preseason = knob
    else:
        preseason = is_preseason(settings_payload)
    if preseason:
        log.info("preseason injury weights in force (week 1 not yet played)")

    # Should the prior season be read as a RATE rather than a raw total?
    # Off by default -- see `_prior_rate_adjusted` for the full argument and
    # for why turning it on requires a plan rebuild.
    rate_prior = bool(cfg.get("model.prior_season_rate_adjusted", False))

    for p in players:
        p.projected_points = _score_season(p, rules, cfg.season, projected=True)
        p.prior_points = _score_season(p, rules, cfg.season - 1, projected=False)

        # Blend. Prior season is only meaningful if the player actually played.
        if p.prior_points > 0:
            if rate_prior:
                prior_term, w_p = _prior_rate_adjusted(p, cfg, w_prior)
            else:
                prior_term, w_p = p.prior_points, w_prior
            base = (w_espn * p.projected_points + w_p * prior_term) / (
                w_espn + w_p
            )
        else:
            base = p.projected_points

        adj = adjustments.get(_norm(p.name))
        blended = base
        if adj:
            stated = base * adj.points_multiplier + adj.points_delta
            # Shrink the stated adjustment toward the unadjusted projection.
            blended = base + confidence * (stated - base)
            p.adjustment_note = adj.note
            p._tier_shift = adj.tier_shift  # type: ignore[attr-defined]
            if adj.adp_delta and p.average_draft_position:
                p.average_draft_position += adj.adp_delta

        # Injury designations are a straight availability haircut, read from
        # whichever table matches where we are in the season (see
        # `is_preseason`). Never let it reach exactly zero -- a player valued at
        # 0 is unrankable, and even a ruled-out player is worth a late stash.
        avail = injury_availability(p.injury_status, preseason)
        blended *= avail if avail > 0 else 0.05
        p.blended_points = round(blended, 2)

        cv = cv_for(p.position)
        if adj and adj.risk:
            cv *= RISK_MULTIPLIER.get(adj.risk.lower(), 1.0)
        p.stdev = round(p.blended_points * cv, 2)

    ranks = replacement_ranks(roster, cfg)
    replacement = compute_replacement(players, ranks)

    for p in players:
        base_vorp = p.blended_points - replacement.get(p.position, 0.0)
        p.vorp = round(base_vorp - risk_aversion * p.stdev * _risk_sign(base_vorp), 2)

    for pos in ("QB", "RB", "WR", "TE", "K", "D/ST"):
        assign_tiers(players, pos)

    if owns_client:
        client.close()

    return Board(
        players=players,
        rules=rules,
        roster=roster,
        replacement=replacement,
        targets=targets,
        avoid=avoid,
    )


#: Points over replacement across which the risk penalty ramps in. Roughly
#: half a tier -- wide enough that the transition is gradual, narrow enough
#: that a clear starter still pays the full penalty.
RISK_RAMP = 25.0


def _risk_sign(vorp: float) -> float:
    """How much volatility counts against a player, from 0.25 to 1.0.

    Volatility hurts a starter you're relying on and barely matters for a
    replacement-level player, who has little to lose. That much is right, but
    it must not be a step.

    Written as `1.0 if vorp > 0 else 0.25` this was a cliff at exactly
    replacement level: the penalty quadrupled the instant a player crossed it,
    a discontinuity of `risk_aversion * stdev * 0.75` -- about 14 points for a
    typical back. Either side of that line the model ran backwards. Upgrading
    Jordan Mason's projection by 1.7 points pushed him from -2.8 to +1.2 over
    replacement and his board VORP *fell* by 10, from -7.5 to -17.8; marking
    Terry McLaurin down 6% *raised* his by 5. Since a large share of the board
    sits within a few points of replacement, and that share is almost the whole
    board after round 5, the cliff was reversing the sign of real research.

    A logistic ramp keeps the intent and restores the invariant that matters:
    a better projection can never produce a worse board value. Guarded by
    `test_a_better_projection_never_lowers_board_value`.
    """
    return 0.25 + 0.75 / (1.0 + math.exp(-vorp / RISK_RAMP))


def _score_season(p: Player, rules: ScoringRules, season: int, projected: bool) -> float:
    line = p.season_projection(season) if projected else p.season_actual(season)
    if line is None:
        return 0.0
    return round(rules.score_line(line, p.position), 2)


# ESPN's own games-played counter, carried on every season stat line. Verified
# 2026-08-30 against nflverse for the 2025 season (Nabers 4, Wilson 8,
# Nacua 16, Jefferson 17 -- all matched).
GAMES_PLAYED_STAT = "210"
NFL_SEASON_GAMES = 17
# Games of prior season needed before the rate is trusted at half weight.
# 4 games -> 0.40 of the nominal prior weight, 8 -> 0.57, 17 -> 0.74.
PRIOR_RATE_SHRINK = 6.0


def _prior_rate_adjusted(p: Player, config: Config, w_prior: float) -> tuple[float, float]:
    """The prior season as a RATE extrapolated to a full year, plus the weight
    it has earned. Returns (prior_term, weight).

    `prior_points` is a season TOTAL, so blending it raw penalises how
    AVAILABLE a player was last year rather than how well he played -- and
    ESPN's projection has already priced the injury. The result is a double
    count that buries anyone who missed time:

        Malik Nabers   2025: 4 games, 48.1 pts, 12.0 per game
                       ESPN 2026 projection: 202.7
                       blended down to 159.8 -> VORP -0.5 -> board rank 87,
                       against ESPN rank 33, consensus 27 and ADP 34.

    At his 2025 rate over a full season he scores ~204, i.e. almost exactly
    what ESPN projects. Nothing about 48.1 points is a claim that he is bad; it
    is a claim that he played four games.

    The contrast that proves this is not just "boost injured players": Justin
    Jefferson played 17 games at 9.4 per game. His prior is low on RATE, which
    is real signal, and rate-adjusting leaves him where he is.

    Two corrections, both needed:
      * extrapolate the rate to a full season, so the term measures production
        rather than availability;
      * shrink the WEIGHT by games played, because four games is a small and
        noisy sample and should not carry a full season's authority.
    """
    line = p.season_actual(config.season - 1)
    if line is None:
        return p.prior_points, w_prior
    games = float(line.stats.get(GAMES_PLAYED_STAT) or 0.0)
    if games <= 0:
        # No games counter (rare, and true of K/D-ST in some seasons). Fall
        # back to the raw total rather than inventing a rate.
        return p.prior_points, w_prior
    games = min(games, NFL_SEASON_GAMES)
    rate = p.prior_points / games
    full_season = rate * NFL_SEASON_GAMES
    weight = w_prior * (games / (games + PRIOR_RATE_SHRINK))
    return full_season, weight


def upside_score(player: Player, config: Config) -> float:
    """Ceiling-weighted value, used for late-round / bench picks where the
    downside is already capped at 'you cut him'."""
    bonus = float(config.get("model.late_round_upside_bonus", 0.25))
    return player.vorp + bonus * player.stdev


def safe_float(x: object, default: float = 0.0) -> float:
    try:
        return float(x)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def summarize(board: Board, top: int = 15) -> str:
    lines = [
        f"Board generated {board.generated_at:%Y-%m-%d %H:%M}",
        board.rules.describe() if board.rules else "",
        "Replacement level: "
        + ", ".join(f"{k}={v:.1f}" for k, v in sorted(board.replacement.items())),
        "",
    ]
    for p in board.ranked(limit=top):
        lines.append(
            f"{p.vorp:7.1f}  {p.name:<24} {p.position:<5} {p.pro_team:<4} "
            f"proj={p.blended_points:6.1f} tier={p.tier}"
        )
    return "\n".join(lines)


def _ceil(x: float) -> int:
    return int(math.ceil(x))
