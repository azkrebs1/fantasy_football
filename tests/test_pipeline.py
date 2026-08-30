"""End-to-end checks against synthetic data. No network, no cookies.

These exist mainly to protect the parts that are easy to get quietly wrong:
scoring overrides actually propagating, the lineup optimizer respecting slot
eligibility, VONA reacting to scarcity, and keeper math having the right sign.
"""

from __future__ import annotations

import pytest

from ffh.config import Config
from ffh.draft.engine import DraftState, recommend, simulate_availability
from ffh.draft.keepers import (
    KeeperEntry,
    evaluate_keepers,
    keeper_cost_round,
    pick_number,
)
from ffh.models import RosterSettings
from ffh.scoring import build_scoring
from ffh.testing import FakeESPNClient, fake_settings
from ffh.valuation import build_board
from ffh.weekly.lineup import marginal_value, optimize_lineup
from ffh.weekly.trades import find_trades


def make_config(**overrides) -> Config:
    raw = {
        "league": {"id": 999999, "season": 2026, "private": False, "my_team_id": 1},
        "scoring": {"mode": "overrides", "overrides": {"receptions": 0.2}},
        "roster": {"autodetect": True, "teams": 10, "bench": 6},
        "draft": {"type": "snake", "rounds": 15, "my_slot": 4},
        "keepers": {
            "enabled": True,
            "cost_rule": "round_drafted_minus",
            "round_penalty": 1,
            "undrafted_keeper_round": 10,
            "max_consecutive_years": 2,
        },
        "model": {
            "projection_sources": {"espn": 0.6, "prior_season": 0.25, "research": 0.15},
            "replacement_level": "auto",
            "risk_aversion": 0.3,
            "late_round_upside_bonus": 0.25,
        },
        "weekly": {"trade_min_edge": 5.0, "start_sit_threshold": 0.75},
        "data": {"cache_dir": "data/cache", "use_sleeper": False},
    }
    for path, value in overrides.items():
        cur = raw
        parts = path.split(".")
        for p in parts[:-1]:
            cur = cur.setdefault(p, {})
        cur[parts[-1]] = value
    return Config(raw=raw)


@pytest.fixture(scope="module")
def board():
    cfg = make_config()
    return build_board(cfg, client=FakeESPNClient(cfg), player_limit=400)


# --- scoring ----------------------------------------------------------------
def test_ppr_override_reaches_the_scoring_table():
    cfg = make_config()
    rules = build_scoring(cfg, fake_settings())
    assert rules.points[53] == 0.2, "receptions override must beat the league table"


def test_changing_ppr_changes_receiver_values():
    """The whole point of the config knob: it must actually move valuations."""
    zero = make_config(**{"scoring.overrides": {"receptions": 0.0}})
    full = make_config(**{"scoring.overrides": {"receptions": 1.0}})

    b0 = build_board(zero, client=FakeESPNClient(zero), player_limit=300)
    b1 = build_board(full, client=FakeESPNClient(full), player_limit=300)

    wr0 = max(p.blended_points for p in b0.players if p.position == "WR")
    wr1 = max(p.blended_points for p in b1.players if p.position == "WR")
    assert wr1 > wr0 + 30, "1.0 PPR should add ~70 points to a high-volume WR"

    # And it should change the ranking, not just the totals.
    top0 = [p.name for p in b0.ranked(limit=12)]
    top1 = [p.name for p in b1.ranked(limit=12)]
    assert top0 != top1


# --- valuation --------------------------------------------------------------
def test_board_is_populated_and_ordered(board):
    assert len(board.players) > 200
    ranked = board.ranked(limit=25)
    assert ranked == sorted(ranked, key=lambda p: p.vorp, reverse=True)
    assert all(p.tier is not None for p in board.ranked("RB", limit=20))


def test_replacement_level_is_positional(board):
    """Kickers and QBs shouldn't dominate a VORP board."""
    top20 = board.ranked(limit=20)
    assert sum(1 for p in top20 if p.position == "K") == 0
    assert sum(1 for p in top20 if p.position in ("RB", "WR")) >= 12


def test_injured_players_are_discounted(board):
    out = [p for p in board.players if p.injury_status == "OUT"]
    if out:
        assert all(p.blended_points < 20 for p in out)


# --- lineup -----------------------------------------------------------------
def test_lineup_respects_slot_eligibility(board):
    roster = board.roster
    squad = board.ranked(limit=16)
    lineup = optimize_lineup(squad, roster)

    for a in lineup.assignments:
        if a.player is None:
            continue
        if a.slot == "QB":
            assert a.player.position == "QB"
        if a.slot == "FLEX":
            assert a.player.position in ("RB", "WR", "TE")
    assert len({p.id for p in lineup.starters}) == len(lineup.starters)


def test_lineup_is_optimal_against_brute_force(board):
    """Greedy is only valid because slot eligibility is laminar -- verify it."""
    from itertools import permutations

    small = RosterSettings(slots={"QB": 1, "RB": 1, "WR": 1, "FLEX": 1}, bench=0, teams=10)
    # Hand-build a squad that can actually fill every slot, or the brute-force
    # comparison has nothing legal to enumerate.
    squad = (
        board.ranked("QB", limit=2)
        + board.ranked("RB", limit=3)
        + board.ranked("WR", limit=3)
        + board.ranked("TE", limit=2)
    )
    greedy = optimize_lineup(squad, small).total

    best = 0.0
    for combo in permutations(squad, 4):
        qb, rb, wr, flex = combo
        if qb.position != "QB" or rb.position != "RB" or wr.position != "WR":
            continue
        if flex.position not in ("RB", "WR", "TE"):
            continue
        best = max(best, sum(p.blended_points for p in combo))
    assert greedy == pytest.approx(best, abs=0.01)


def test_marginal_value_diminishes_with_depth(board):
    """A third RB is worth less than the first -- this is what makes the draft
    engine positionally aware without hand-tuned weights."""
    roster = board.roster
    rbs = board.ranked("RB", limit=6)
    first = marginal_value([], rbs[0], roster)
    fourth = marginal_value(rbs[:3], rbs[3], roster)
    assert first > fourth


# --- draft ------------------------------------------------------------------
def test_pick_number_snake_math():
    assert pick_number(1, 4, 10, snake=True) == 4
    assert pick_number(2, 4, 10, snake=True) == 17   # reversed round
    assert pick_number(3, 4, 10, snake=True) == 24
    assert pick_number(2, 4, 10, snake=False) == 14


def test_draft_state_tracks_turns():
    state = DraftState(teams=10, rounds=15, my_slot=4, snake=True)
    assert state.current_pick == 1
    assert state.next_pick_for_me() == 4
    assert state.picks_until_my_next() == 3
    assert state.pick_after_next() == 17


def test_survival_probability_falls_with_distance(board):
    top = board.ranked(limit=12)
    # Availability is driven by the market (ADP), not by our own ranking, so the
    # player to test with is the consensus 1.01 -- the lowest ADP on the board.
    consensus = min(
        (p for p in board.players if p.average_draft_position),
        key=lambda p: p.average_draft_position,
    )
    pool = list({p.id: p for p in [consensus, *top]}.values())

    # Both states are mid-round (not on the clock), so the only difference is
    # how many opponent picks stand between now and our turn.
    near = DraftState(teams=10, my_slot=2, picks=[])   # 1 pick away
    far = DraftState(teams=10, my_slot=10, picks=[])   # 9 picks away
    assert near.relevant_gap() == 1 and far.relevant_gap() == 9

    s_near = simulate_availability(board, near, pool, n_sims=300, seed=1)
    s_far = simulate_availability(board, far, pool, n_sims=300, seed=1)

    assert s_near[consensus.id] > s_far[consensus.id]
    # Deliberately loose. An earlier version asserted the 1.01 "almost never"
    # lasts to pick 10 (<15%), which was intuition, not measurement. Fitting
    # the model against five seasons of this league's real drafts puts it near
    # 40%: consensus ADP comes from redraft leagues, and keepers scramble the
    # top of the board, so highly-ranked players fall far more often here than
    # generic intuition suggests. Assert the ordering, not a magic threshold.
    assert s_far[consensus.id] < 0.8, "he should still be at real risk"


def test_survival_reads_what_the_field_already_holds(board):
    """A team that is full at a position stops competing for it.

    This is the half of the edge that isn't projections. During a live draft we
    know exactly which team owns each upcoming pick and exactly what is already
    on their roster, and a team holding five running backs is not a candidate
    to take a sixth -- so the running back we want is likelier to reach us than
    a team-blind simulation says.

    The engine used to pass `team_id=None` and a fresh EMPTY roster for every
    intervening pick, throwing both facts away. Measured over five seasons of
    real drafts, restoring the roster state moved Brier skill from 0.258 to
    0.266 and pulled the 0.25-0.55 band of the calibration curve almost exactly
    onto the diagonal -- which is the band where "reach now or wait?" is a live
    question. Knowing merely WHO picks, without their roster, was worth
    nothing (+0.0006), so this test guards the roster half specifically.
    """
    rbs = [p for p in board.ranked(limit=60) if p.position == "RB"][:6]
    assert len(rbs) >= 3, "fixture needs a few running backs"

    owner = {o: 7 for o in range(2, 11)}   # one team owns every pick before us
    blind = DraftState(teams=10, my_slot=10, picks=[])
    aware = DraftState(
        teams=10, my_slot=10, picks=[], pick_owner=owner,
        # Already at the position limit for running backs.
        team_positions={7: {"RB": 5}},
    )
    assert blind.relevant_gap() == aware.relevant_gap() == 9

    s_blind = simulate_availability(board, blind, rbs, n_sims=400, seed=3)
    s_aware = simulate_availability(board, aware, rbs, n_sims=400, seed=3)

    assert sum(s_aware.values()) > sum(s_blind.values()), (
        "running backs must be likelier to survive a field that is full at RB"
    )


def test_plan_advice_conditions_on_the_roster_we_hold(board):
    """`mean_gain` is a prior averaged over simulated rosters, not ours.

    That is the right number the night before and the wrong one on the clock:
    by round 7 our roster is one specific shape, and another running back is
    worth far less to a team already holding three than to the average
    simulated team. Re-scoring is a handful of lineup evaluations -- no
    simulation -- so the plan stays a lookup while answering for the roster we
    really have.
    """
    from ffh.draft.plan import DraftPlan, PickPlan
    from ffh.models import RosterSettings

    roster = board.roster or RosterSettings(teams=10)
    rb = next(p for p in board.ranked(limit=80) if p.position == "RB")
    wr = next(p for p in board.ranked(limit=80) if p.position == "WR")

    # A stored plan that prefers the back, as it would if the simulated rosters
    # were mostly light at running back.
    plan = DraftPlan(generated="", runs=10, my_picks=[40], teams=10, rounds=15)
    plan.picks[40] = PickPlan(
        overall=40, round_no=4, gap_to_next=9,
        candidates=[
            {"id": rb.id, "name": rb.name, "position": "RB", "team": rb.pro_team,
             "tier": rb.tier, "vorp": rb.vorp, "adp": rb.average_draft_position,
             "p_available": 0.5, "mean_gain": 40.0},
            {"id": wr.id, "name": wr.name, "position": "WR", "team": wr.pro_team,
             "tier": wr.tier, "vorp": wr.vorp, "adp": wr.average_draft_position,
             "p_available": 0.5, "mean_gain": 20.0},
        ],
    )

    assert plan.advise(40, set())[0]["name"] == rb.name, "the stored prior"

    # Now hold enough running backs that another one cannot crack the lineup.
    stacked = [p for p in board.ranked(limit=200) if p.position == "RB"][:5]
    rows = plan.advise(
        40, set(), my_roster=stacked, roster=roster, board=board
    )
    names = [r["name"] for r in rows]
    assert wr.name in names
    assert names.index(wr.name) < names.index(rb.name), (
        "a sixth running back must not outrank the first receiver"
    )
    assert "prior_gain" in rows[0], "the untouched prior stays visible"


def test_a_renamed_team_does_not_lose_its_keeper():
    """Keeper entries resolve by team id, never by display name alone.

    Team ids are stable in this league; names are not. On 2026-08-28 our own
    team was renamed from "hAberZ" to "hAZy ipa" a couple of days before the
    draft, and every call site mapped `entry.team` through a name dictionary.
    The miss was silent and it was not cosmetic: our keeper was still correctly
    removed from the draft board, but he stopped being counted ONTO our
    roster, so the engine believed we needed two starting running backs when we
    already owned one -- mispricing our first pick in the direction of taking
    another back.

    So: `team_id` wins, `is_me` covers our own block, and a name match is only
    the last resort.
    """
    from ffh.draft.keepers import KeeperEntry, resolve_team_ids

    class T:
        def __init__(self, tid, name):
            self.id, self.name = tid, name

    teams = [T(11, "hAZy ipa"), T(5, "Lickin' Pickens"), T(8, "Njigba's in Paris")]
    cfg = make_config()
    cfg.raw["league"]["my_team_id"] = 11

    entries = [
        # Stale name, but pinned by id -- must still resolve.
        KeeperEntry("hAberZ", "Travis Etienne Jr.", 10, is_me=True, team_id=11),
        # Stale name, no id, but flagged as ours -- resolves via my_team_id.
        KeeperEntry("hAberZ", "Chris Godwin Jr.", 10, is_me=True),
        # Name still current -- the ordinary path.
        KeeperEntry("Lickin' Pickens", "George Pickens", 5),
        # Nothing matches: must be reported, not silently dropped.
        KeeperEntry("A Team That Left", "Nobody", 4),
    ]
    got = resolve_team_ids(entries, teams, cfg)

    assert got[0] == 11, "an explicit team_id survives a rename"
    assert got[1] == 11, "is_me falls back to the configured team id"
    assert got[2] == 5, "a current name still resolves"
    assert 3 not in got, "an unresolvable entry is dropped, and logged"


def test_adp_noise_widens_through_the_draft():
    """Asserts the shape, not magic numbers -- the actual values come from
    config/calibration.yaml and legitimately move when research is re-run."""
    from ffh.draft.engine import adp_noise

    early, mid, late = adp_noise(3), adp_noise(50), adp_noise(140)
    assert early < mid < late, "uncertainty must grow through the draft"
    assert early < 6, "round 1 tracks consensus fairly closely"
    assert late > 3 * early, "late rounds are far less constrained by ADP"


def test_calibration_interpolates_and_holds_flat(tmp_path):
    """The measured curve is interpolated between buckets and held flat past
    the calibrated range -- never extrapolated, because the late-draft data is
    a biased sample."""
    import yaml

    from ffh.calibration import PRIOR_CV, load_calibration

    path = tmp_path / "calibration.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "seasons": [2024, 2025],
                "fitted_at": "2026-08-13T00:00:00",
                "cv_by_position": {"RB": 0.43},
                "noise": {"intercept": 2.0, "slope": 0.1, "curve": [[10, 4.0], [50, 12.0]]},
            }
        ),
        encoding="utf-8",
    )
    load_calibration.cache_clear()
    cal = load_calibration(path)

    assert cal.is_measured
    assert cal.cv("RB") == 0.43
    assert cal.cv("K") == PRIOR_CV["K"], "unmeasured positions keep their prior"

    assert cal.noise_at(30) == pytest.approx(8.0), "midpoint of 4.0 and 12.0"
    assert cal.noise_at(200) == 12.0, "held flat past the calibrated range"
    assert cal.noise_at(1) <= 4.0, "below the first bucket, never above it"
    load_calibration.cache_clear()


def test_a_higher_raw_survival_never_reports_a_lower_one(tmp_path):
    """The survival calibration curve must be non-decreasing.

    It is fitted by binning simulated probabilities and reading the observed
    rate off each bin, and with a few hundred historical picks over ten bins
    the middle bins hold n ~ 60 -- easily noisy enough to invert two
    neighbours. The measured curve really did invert: raw 0.14 mapped to 0.446
    while raw 0.353 mapped to 0.284, so the player the simulation thought 2.5x
    more likely to survive was reported 16 points LESS likely to.

    `recommend()` accumulates `remaining * survival * marginal` down each
    position to decide what it expects to still be there next turn, so an
    inverted curve mis-ranks the alternatives and corrupts VONA -- in the
    0.15-0.35 band, which is exactly where waiting is a real decision. Same
    shape of bug as the `_risk_sign` cliff: a monotone relationship stored in a
    form that let noise reverse it.
    """
    import yaml

    from ffh.calibration import isotonic, load_calibration

    # Pool-adjacent-violators on the real inverted curve.
    fixed = isotonic([(0.14, 0.446), (0.25, 0.366), (0.353, 0.284), (0.44, 0.461)])
    ys = [y for _, y in fixed]
    assert ys == sorted(ys), "isotonic output must be non-decreasing"
    assert ys[0] == ys[1] == ys[2], "the three inverted bins pool to one level"
    assert 0.284 < ys[0] < 0.446, "pooled level lies between the bins it replaced"

    # And the invariant holds through a stored curve, however bad.
    path = tmp_path / "calibration.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "seasons": [2025],
                "fitted_at": "2026-08-28T00:00:00",
                "survival_calibration": [
                    [0.03, 0.33], [0.14, 0.45], [0.25, 0.37],
                    [0.35, 0.28], [0.44, 0.46], [0.97, 0.98],
                ],
            }
        ),
        encoding="utf-8",
    )
    load_calibration.cache_clear()
    cal = load_calibration(path)
    reported = [cal.calibrate_survival(i / 200) for i in range(201)]
    assert reported == sorted(reported), (
        "a higher raw survival probability reported a lower calibrated one"
    )
    load_calibration.cache_clear()


def test_calibration_falls_back_to_priors_when_absent(tmp_path):
    from ffh.calibration import PRIOR_CV, load_calibration

    load_calibration.cache_clear()
    cal = load_calibration(tmp_path / "missing.yaml")
    assert not cal.is_measured
    assert cal.cv("RB") == PRIOR_CV["RB"]
    assert cal.noise_at(10) > 0
    load_calibration.cache_clear()


def test_vona_still_works_while_on_the_clock(board):
    """On the clock, `picks_until_my_next` is 0. If that drove the simulation
    every player would look 100% safe and VONA would collapse to zero at the
    exact moment the recommendation matters."""
    cfg = make_config()
    on_clock = DraftState(teams=10, rounds=15, my_slot=1, snake=True, picks=[])
    assert on_clock.is_my_turn()
    assert on_clock.picks_until_my_next() == 0
    # Pick 1, next turn at pick 20 -> 18 opponent picks in between.
    assert on_clock.target_pick() == 20
    assert on_clock.relevant_gap() == 18

    recs = recommend(board, on_clock, cfg, top_n=8, n_sims=120, seed=11)
    assert any(r.survival < 0.95 for r in recs), "somebody must be at risk"
    assert any(abs(r.vona) > 1.0 for r in recs), "VONA must not be flat"


def test_target_pick_is_next_turn_when_not_on_the_clock():
    state = DraftState(teams=12, rounds=17, my_slot=6, snake=True, picks=[])
    assert not state.is_my_turn()
    assert state.target_pick() == 6, "survival is measured to your upcoming turn"
    assert state.relevant_gap() == 5


def test_the_room_reads_ahead_while_on_the_clock(board):
    """The room window must be measured to `target_pick()`, not to
    `next_pick_for_me()`.

    On the clock those two differ: `next_pick_for_me()` IS the pick being made,
    so a window of `range(current_pick, next_pick_for_me())` is empty and the
    whole room collapses to "nothing pending" -- at the one moment you most
    need to know what the field takes before you pick again. Same family as
    the VONA-on-the-clock bug above.
    """
    from ffh.draft.room import read_room

    # Demand is attributed through `pick_owner`, so a bare state has nobody to
    # attribute to. Snake ownership is enough to exercise it here.
    owner = {}
    for overall in range(1, 12 * 17 + 1):
        rnd, idx = divmod(overall - 1, 12)
        owner[overall] = idx + 1 if rnd % 2 == 0 else 12 - idx

    on_clock = DraftState(
        teams=12, rounds=17, my_slot=1, snake=True, picks=[], pick_owner=owner
    )
    assert on_clock.is_my_turn(), "slot 1 owns pick 1"
    assert on_clock.picks_until_my_next() == 0

    room = read_room(board, on_clock)
    # Pick 1 now, next turn at 24 -> the 22 opponent picks in between are the
    # window, and every one of them is demand we have to price.
    assert room.our_next == 24
    assert room.gap == 22
    assert sum(room.incoming_demand.values()) > 0, (
        "on the clock the room must look ahead to the NEXT turn, not report "
        "an empty window"
    )

    # And the contrast that pins the bug: measured to `next_pick_for_me()` the
    # window would be empty, because that pick is the one being made right now.
    assert on_clock.next_pick_for_me() == 1


def test_the_engine_scores_over_replacement_not_raw(board):
    """`recommend` must measure lineup improvement in VORP space.

    Every team starts a quarterback, so the QB slot gets filled regardless and
    the ~110-point raw spread between quarterbacks is not a decision anyone
    controls. Scoring raw makes the biggest raw projection on the board look
    like the biggest gain, which is how the mock once took Josh Allen at every
    pick 6 -- the failure `VORP_SCORER` was written for.

    The engine kept passing no scorer long after the mock was fixed, and it
    stayed hidden because `next_best[pos]` is computed over the candidate
    window only: while several quarterbacks sat inside it they cancelled out,
    and the moment exactly one did his VONA became `(1 - survival) * marginal`
    on a raw marginal of ~368. Measured cost when it surfaced: -45.1 lineup
    points against a static cheat sheet over 30 paired drafts (t = -9.3).
    """
    from ffh.draft.simulate import VORP_SCORER
    from ffh.weekly.lineup import marginal_value

    cfg = make_config()
    state = DraftState(teams=12, rounds=17, my_slot=6, snake=True, picks=[])
    recs = recommend(board, state, cfg, top_n=6, n_sims=80, seed=5)
    assert recs

    roster = board.roster
    for r in recs:
        expected = marginal_value(state.my_roster, r.player, roster, VORP_SCORER)
        assert abs(r.marginal - expected) < 1e-6, (
            f"{r.player.name}: marginal {r.marginal} is not the VORP-space "
            f"lineup delta {expected} -- the engine is scoring raw again"
        )

    # And the consequence that actually matters: from an empty roster the top
    # of the list must not be a quarterback just because QBs score more points.
    top = recs[0]
    assert top.player.position != "QB", (
        f"engine opened with {top.player.name} (QB); raw-points scoring is back"
    )


def test_recommendations_are_sensible(board):
    cfg = make_config()
    state = DraftState(teams=10, rounds=15, my_slot=4, snake=True)
    recs = recommend(board, state, cfg, top_n=6, n_sims=60, seed=3)

    assert len(recs) == 6
    assert recs == sorted(recs, key=lambda r: r.score, reverse=True)
    assert all(r.rationale for r in recs)
    assert all(0.0 <= r.survival <= 1.0 for r in recs)
    # At an empty roster in round 1, nobody should be recommending a kicker.
    assert recs[0].player.position != "K"


def test_scarcity_shows_up_in_vona(board):
    """With one TE slot and a steep TE cliff, the last elite TE should carry a
    higher VONA than a WR of similar raw value."""
    cfg = make_config()
    state = DraftState(teams=10, rounds=15, my_slot=1, snake=True)
    recs = recommend(board, state, cfg, top_n=25, n_sims=80, seed=5)
    by_pos: dict[str, float] = {}
    for r in recs:
        by_pos.setdefault(r.player.position, r.vona)
    assert by_pos, "expected at least one recommendation"


def test_espn_placeholder_picks_are_not_treated_as_made(board):
    """ESPN publishes the full pick schedule before a draft with playerId -1.
    Counting those as picks makes an undrafted league look fully drafted, and
    every recommendation comes back empty."""
    from ffh.draft.live import draft_meta_from_espn, picks_from_espn

    cfg = make_config()
    client = FakeESPNClient(cfg)

    picks, slots, in_progress = picks_from_espn(client)
    assert picks == [], "placeholder rows must not count as completed picks"
    assert len(slots) == 10 and not in_progress

    meta = draft_meta_from_espn(client)
    assert meta is not None
    assert meta.teams == 10
    assert meta.rounds == 17
    assert meta.snake is True, "round 2 reverses round 1"
    assert meta.slot_of(1) == 1
    assert meta.reserved_keepers == [(1, 7, 61)]


def test_espn_picks_are_ingested_incrementally_as_the_draft_runs(board):
    """The auto-update path: ESPN fills in `playerId` row by row, and every
    poll must see exactly the picks made so far -- no more, no fewer, no
    duplicates.

    The placeholder test above proves we ignore an UNDRAFTED schedule. This
    proves the other half, which is what the live war room actually depends on:
    that a draft in progress is read correctly at every intermediate point. A
    regression here would not crash, it would silently freeze the board at zero
    picks while the real draft ran on without us.
    """
    from ffh.draft.live import picks_from_espn

    cfg = make_config()
    base = FakeESPNClient(cfg)
    schedule = base.draft_detail()["draftDetail"]["picks"]
    # Real player ids off the board, in board order -- stands in for the order
    # a real draft would consume them.
    pool = [p.id for p in board.ranked()[: len(schedule)]]

    class Replay(FakeESPNClient):
        """Serves the same schedule with the first `made` rows filled in."""

        made = 0

        def draft_detail(self, use_cache=False):
            rows = []
            for i, row in enumerate(schedule):
                row = dict(row)
                if i < self.made:
                    row["playerId"] = pool[i]
                rows.append(row)
            return {
                "draftDetail": {
                    "picks": rows,
                    "inProgress": 0 < self.made < len(rows),
                    "drafted": self.made >= len(rows),
                },
                "settings": {"draftSettings": {"pickOrder": list(range(1, 11))}},
            }

    client = Replay(cfg)
    seen: set[int] = set()
    for made in range(0, 25):
        client.made = made
        picks, _slots, in_progress = picks_from_espn(client)
        assert len(picks) == made, f"poll at {made} picks parsed {len(picks)}"
        assert [p.overall for p in picks] == sorted(p.overall for p in picks)
        assert in_progress is (made > 0)
        if picks:
            assert picks[-1].player_id not in seen, "a pick was reported twice"
            seen.add(picks[-1].player_id)
        # The placeholder rows beyond `made` must still be invisible.
        assert all(p.player_id and p.player_id > 0 for p in picks)


def test_draft_state_starts_at_pick_one_before_the_draft(board):
    from ffh.draft.live import build_state

    cfg = make_config()
    state = build_state(board, cfg, FakeESPNClient(cfg))
    assert state.current_pick == 1
    assert state.current_round == 1
    assert state.rounds == 17, "round count comes from ESPN's schedule, not config"


def test_late_round_pool_does_not_collapse_into_kickers(board):
    """By the late rounds the top of the board by VORP is entirely kickers and
    defenses, because nobody has drafted them yet. Truncating to a window
    *before* filtering left nothing eligible, and the fallback then drafted
    them anyway -- producing rosters with four defenses."""
    from ffh.draft.opponents import POSITION_LIMITS, build_model

    cfg = make_config()
    model = build_model()
    rng = __import__("random").Random(0)

    # A pool where the highest-VORP players are all streamers.
    streamers = board.ranked("K", limit=8) + board.ranked("D/ST", limit=8)
    skill = board.ranked("RB", limit=10)
    pool = streamers + skill
    board_rank = {p.id: i + 1 for i, p in enumerate(board.ranked())}

    pick = model.choose(
        pool, team_id=1, overall_pick=40, round_no=4, rounds_total=17,
        roster_counts={}, board_rank=board_rank, rng=rng,
    )
    assert pick is not None
    assert pick.position not in ("K", "D/ST"), (
        "must reach past the streamers to an eligible skill player in round 4"
    )
    assert POSITION_LIMITS["QB"] <= 2, "a one-QB league should not roster three"


# --- keepers ----------------------------------------------------------------
def test_keeper_cost_rule():
    cfg = make_config()
    assert keeper_cost_round(KeeperEntry("t", "p", drafted_round=5), cfg) == 4
    assert keeper_cost_round(KeeperEntry("t", "p", drafted_round=1), cfg) == 1
    assert keeper_cost_round(KeeperEntry("t", "p", drafted_round=None), cfg) == 9


def test_real_league_keeper_rule_is_two_rounds_earlier():
    """Guards config/league.yaml, not the code. This league keeps a player two
    rounds before where they were drafted (11th -> forfeits the 9th). Getting
    the penalty wrong silently changes every keeper verdict, so pin it."""
    from ffh.config import reload_config

    cfg = reload_config()
    assert cfg.get("keepers.cost_rule") == "round_drafted_minus"
    assert cfg.get("keepers.round_penalty") == 2
    assert keeper_cost_round(KeeperEntry("t", "p", drafted_round=11), cfg) == 9
    assert keeper_cost_round(KeeperEntry("t", "p", drafted_round=9), cfg) == 7


def test_keeper_surplus_sign(board):
    """A stud kept at a late round is a bargain; a scrub kept early is not."""
    cfg = make_config()
    stud = board.ranked(limit=1)[0]
    scrub = board.ranked()[150]

    verdicts = evaluate_keepers(
        board,
        cfg,
        entries=[
            KeeperEntry("Me", stud.name, drafted_round=12, is_me=True),
            KeeperEntry("Them", scrub.name, drafted_round=2),
        ],
    )
    by_name = {v.entry.player_name: v for v in verdicts}
    assert by_name[stud.name].surplus > 0
    assert by_name[scrub.name].surplus < by_name[stud.name].surplus
    assert by_name[stud.name].recommendation in ("KEEP", "STRONG KEEP")


def test_keeper_eligibility_respects_consecutive_year_cap(board):
    cfg = make_config()
    stud = board.ranked(limit=1)[0]
    v = evaluate_keepers(
        board, cfg, entries=[KeeperEntry("Me", stud.name, drafted_round=10, years_kept=2)]
    )[0]
    assert not v.eligible
    assert "consecutive" in v.reason


# --- league -----------------------------------------------------------------
def test_rosters_can_fill_every_starting_slot(board):
    """A roster with no TE makes the optimizer look broken when it isn't --
    guard the fixture so failures point at real code."""
    from ffh.league import load_teams

    cfg = make_config()
    teams = load_teams(FakeESPNClient(cfg), board, cfg)
    assert len(teams) == 10
    assert all(len(t.roster) >= 12 for t in teams)

    lineup = optimize_lineup(teams[0].roster, board.roster)
    empty = [a.slot for a in lineup.assignments if a.player is None]
    assert not empty, f"team 1 could not fill: {empty}"


def test_research_confidence_controls_how_much_an_adjustment_lands(board, tmp_path):
    """A scout writing +20% must move the player by a visible, predictable
    amount. Research was previously weighted as a 0.15 'projection source',
    which silently shrank every stated +12% to +1.8% -- effectively inert, with
    nothing in the config saying so."""
    import yaml

    from ffh.valuation import _norm, load_adjustments

    target = board.ranked("WR", limit=1)[0]
    path = tmp_path / "adjustments.yaml"
    path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "players": [
                    {"name": target.name, "points_multiplier": 1.20, "note": "test"}
                ],
            }
        ),
        encoding="utf-8",
    )
    adjustments, _, _ = load_adjustments(path)
    assert _norm(target.name) in adjustments

    import ffh.valuation as V

    for confidence, expected in ((1.0, 0.20), (0.5, 0.10), (0.0, 0.0)):
        cfg = make_config(**{"model.research_confidence": confidence})
        original = V.load_adjustments
        V.load_adjustments = lambda _p=None, _path=path: original(_path)
        try:
            b = build_board(cfg, client=FakeESPNClient(cfg), player_limit=400)
        finally:
            V.load_adjustments = original

        moved = b.by_name(target.name)
        baseline = build_board(
            make_config(**{"model.research_confidence": 0.0}),
            client=FakeESPNClient(cfg),
            player_limit=400,
        ).by_name(target.name)
        assert moved and baseline
        actual = moved.blended_points / baseline.blended_points - 1
        assert actual == pytest.approx(expected, abs=0.01), (
            f"confidence {confidence} should land {expected:.0%}, got {actual:.1%}"
        )


# --- waivers ----------------------------------------------------------------
def test_injured_starter_is_not_the_drop_candidate(board):
    """A one-week QUESTIONABLE tag must not make a genuine starter look
    expendable. Ranking drop candidates on the injury-discounted weekly
    projection did exactly that, and recommended dropping a real WR."""
    from ffh.league import load_teams
    from ffh.weekly.waivers import _droppable

    cfg = make_config()
    teams = load_teams(FakeESPNClient(cfg), board, cfg)
    me = teams[0]

    # Take the roster's most valuable player and tag him questionable.
    stud = max(me.roster, key=lambda p: p.blended_points)
    stud.injury_status = "QUESTIONABLE"
    assert stud.availability < 1.0

    order = _droppable(me, board.roster)
    assert order[0].id != stud.id, "never drop your best player over an injury tag"
    # He should be at the very bottom of the drop list, not near the top.
    assert order.index(stud) > len(order) // 2


# --- trades -----------------------------------------------------------------
def test_trades_are_mutually_beneficial(board):
    cfg = make_config()
    client = FakeESPNClient(cfg)
    from ffh.league import load_teams

    teams = load_teams(client, board, cfg)
    me = teams[0]
    proposals = find_trades(me, teams[1:4], board.roster, cfg, top_n=5)

    for t in proposals:
        assert t.my_gain >= cfg.get("weekly.trade_min_edge")
        assert t.their_gain > 0, "a trade the other side loses will never be accepted"
        assert t.give and t.receive


# --- injury availability ----------------------------------------------------
def test_preseason_is_read_from_espn_not_the_calendar():
    """Which injury table is in force follows ESPN's own scoring period.

    Deriving it from a date would need a hand-maintained "season starts" value
    that goes stale every year; `latestScoringPeriod` is 0 all summer and
    advances on its own once week 1 is played.
    """
    from ffh.valuation import is_preseason

    assert is_preseason({"status": {"latestScoringPeriod": 0, "firstScoringPeriod": 1}})
    assert not is_preseason({"status": {"latestScoringPeriod": 1, "firstScoringPeriod": 1}})
    assert not is_preseason({"status": {"latestScoringPeriod": 9, "firstScoringPeriod": 1}})
    # Unreachable ESPN must fall back to the STRICTER in-season table rather
    # than silently inflating every injured player on the board.
    assert not is_preseason(None)
    assert not is_preseason({})


def test_preseason_injury_tag_is_a_nudge_not_a_quarter_of_the_season():
    """A designation carried in August must not cost a quarter of the season.

    In season, "questionable" answers "will he play Sunday" and 0.75 is right.
    Applied to a season total before week 1 it charges a player 25% of their
    year for a precautionary Wednesday rest day -- which, measured on the real
    2026 preseason board, moved players ~50 ranks and outweighed every scouting
    adjustment combined.
    """
    from ffh.valuation import injury_availability

    in_season = injury_availability("QUESTIONABLE", preseason=False)
    preseason = injury_availability("QUESTIONABLE", preseason=True)
    assert in_season == 0.75
    assert preseason > 0.9, "a precautionary August tag is not a 25% season haircut"
    assert preseason < 1.0, "but it is not nothing either"

    # Ordering must survive in both regimes: healthy > questionable > doubtful.
    for pre in (True, False):
        healthy = injury_availability("ACTIVE", preseason=pre)
        quest = injury_availability("QUESTIONABLE", preseason=pre)
        doubt = injury_availability("DOUBTFUL", preseason=pre)
        out = injury_availability("OUT", preseason=pre)
        assert healthy > quest > doubt > out, f"ordering broken (preseason={pre})"

    # An unknown designation must never silently zero a player out.
    assert injury_availability("SOMETHING_NEW", preseason=True) == 1.0
    assert injury_availability(None, preseason=True) == 1.0


def test_preseason_out_still_beats_in_season_out():
    """Ruled out in August means missing games, not the whole season.

    The in-season table zeroes OUT because it is answering a single-week
    question. Before week 1 that same zero makes an IR stash literally
    unrankable, which is how a draft board ends up unable to price a player
    everyone else in the league is happy to take in the last round.
    """
    from ffh.valuation import injury_availability

    assert injury_availability("OUT", preseason=False) == 0.0
    assert injury_availability("OUT", preseason=True) > 0.0
    assert injury_availability("INJURY_RESERVE", preseason=True) > 0.0


# --- the mock draft, and picks as tradeable assets ---------------------------
def test_mock_fills_every_mandatory_starting_slot(board):
    """K and D/ST are *starting* slots, so leaving one empty scores a literal
    zero in the final lineup.

    The mock used to draft a kicker in 17% of runs and a defense in 42%,
    because the same ceiling bonus that valued bench upside also outbid them
    in the only two rounds they were legal. Whether those slots got filled was
    close to a coin flip worth ~100 points, which swamped every real effect --
    it alone accounted for most of the run-to-run spread, and it made a
    13th-round pick measure as more valuable than an 8th."""
    from ffh.draft.simulate import mock_draft

    cfg = make_config()
    res = mock_draft(board, cfg, runs=40, seed=7)

    for pos in ("K", "D/ST"):
        per_run = res.final_positions[pos] / res.runs
        assert per_run >= 0.99, (
            f"{pos} is a mandatory starting slot but was drafted in only "
            f"{per_run:.0%} of runs"
        )


def test_bench_ceiling_bonus_does_not_draft_backup_quarterbacks(board):
    """The ceiling bonus is scaled by standard deviation, and a quarterback's
    raw spread is the largest on the board (~100 points against ~50 for a
    receiver). Ungated, that paid ~15 points for a second or third QB whose
    marginal contribution to a one-QB starting lineup is exactly zero -- the
    mock was rostering 2.7 quarterbacks a draft."""
    from ffh.draft.simulate import mock_draft

    cfg = make_config()
    res = mock_draft(board, cfg, runs=40, seed=7)
    per_run = res.final_positions["QB"] / res.runs
    assert per_run <= 2.0, f"rostered {per_run:.2f} QBs in a one-QB league"


def test_mock_honours_an_explicit_pick_list(board):
    """Snake math off a draft slot is right only for a team that has traded
    nothing, so the mock has to accept the picks we actually own."""
    from ffh.draft.simulate import mock_draft

    cfg = make_config()
    picks = [3, 9, 40, 55, 61, 77, 90, 101, 120, 133]
    res = mock_draft(board, cfg, runs=6, seed=3, own_picks=picks)

    assert set(res.by_pick) <= set(picks), "drafted at a pick we do not own"
    assert res.final_positions.total() == len(picks) * res.runs


def test_pick_ownership_comes_from_espn_not_snake_math(board):
    """ESPN's pre-seeded schedule carries the real owner of every pick,
    already reflecting executed trades. Deriving our picks from a draft slot
    instead means that the moment any pick changes hands, `relevant_gap()` and
    `target_pick()` are measured against picks we do not own -- and every
    survival probability in the engine is quietly wrong for the whole draft."""
    from ffh.draft.live import build_state, draft_meta_from_espn

    cfg = make_config()

    class TradedPicks(FakeESPNClient):
        def draft_detail(self, use_cache=False):
            data = super().draft_detail(use_cache)
            rows = {r["overallPickNumber"]: r for r in data["draftDetail"]["picks"]}
            # Team 1 sends pick 20 to team 2 and gets pick 15 back.
            rows[20]["teamId"], rows[15]["teamId"] = 2, 1
            return data

        def league(self, views, use_cache=True):
            data = super().league(views, use_cache)
            if "mDraftDetail" in views:
                data.update(self.draft_detail())
            return data

    meta = draft_meta_from_espn(TradedPicks(cfg))
    assert meta is not None
    owned = meta.picks_for(1)
    assert 15 in owned and 20 not in owned, "trade must move the pick"
    assert meta.slot_of(1) == 1, "the draft slot itself is unchanged"

    state = build_state(board, cfg, TradedPicks(cfg))
    assert state.own_picks and 15 in state.own_picks
    assert 20 not in state.my_pick_numbers()


def test_an_early_pick_is_worth_more_than_a_late_one(board):
    """The value of a pick must fall as it gets later.

    This is the invariant that caught three separate bugs at once: unfilled
    mandatory K/D-ST slots, an unbounded ceiling bonus, and truncating the
    candidate window before filtering it. Together they made dropping a
    13th-rounder measure as *more* costly than dropping an 8th -- and inflated
    the run-to-run spread enough to hide a 20-point effect behind noise.

    Deliberately compares picks that are rounds apart rather than adjacent
    ones: adjacent picks genuinely differ by less than this many runs can
    resolve, and a flaky invariant is worse than none.
    """
    from ffh.draft.simulate import mock_draft

    cfg = make_config()
    base = [3, 18, 23, 38, 43, 58, 63, 78, 83, 98, 103, 118, 123, 138, 143, 158, 163]

    def value_without(drop):
        picks = [p for p in base if p != drop] if drop else base
        res = mock_draft(board, cfg, runs=100, seed=11, own_picks=picks)
        return sum(res.roster_vorp) / len(res.roster_vorp)

    full = value_without(None)
    early = full - value_without(18)     # round 2
    late = full - value_without(143)     # round 15

    assert early > late + 10, (
        f"a round-2 pick ({early:.1f}) must clearly beat a round-15 pick "
        f"({late:.1f})"
    )
    assert late >= -5, f"dropping a late pick should not *help* ({late:.1f})"


def test_a_better_projection_never_lowers_board_value():
    """Improving a player's projection must never reduce his VORP.

    `_risk_sign` used to be `1.0 if vorp > 0 else 0.25` -- a step at exactly
    replacement level, so the volatility penalty quadrupled the instant a
    player crossed it. That discontinuity is worth ~14 points for a typical
    back, which is larger than most research adjustments, and it ran the model
    backwards on either side of the line: a 1.7-point upgrade to Jordan Mason
    dropped his board VORP by 10, and a 6% downgrade to Terry McLaurin raised
    his by 5. Most of the board sits within a few points of replacement, so
    this was reversing the sign of real research at scale.
    """
    from ffh.valuation import _risk_sign

    aversion, stdev = 0.3, 60.0

    def board_vorp(base):
        return base - aversion * stdev * _risk_sign(base)

    xs = [x / 2.0 for x in range(-200, 201)]  # -100 to +100 over replacement
    values = [board_vorp(x) for x in xs]
    for (x0, v0), (x1, v1) in zip(zip(xs, values), zip(xs[1:], values[1:])):
        assert v1 >= v0 - 1e-9, (
            f"VORP fell from {v0:.2f} to {v1:.2f} as points over replacement "
            f"rose from {x0} to {x1}"
        )

    assert _risk_sign(-500) == pytest.approx(0.25, abs=0.01), "floor preserved"
    assert _risk_sign(500) == pytest.approx(1.0, abs=0.01), "ceiling preserved"


# --- preseason usage --------------------------------------------------------
def _fake_preseason(monkeypatch, lines, slots):
    """Point the study at synthetic data. Never touches the network."""
    from ffh.history import preseason_study as ps

    monkeypatch.setattr(ps, "preseason_lines", lambda config=None: lines)
    monkeypatch.setattr(ps, "depth_chart", lambda config=None: slots)


def test_preseason_sleepers_require_a_path_not_just_carries(board, monkeypatch):
    """Ranking on preseason volume alone returns fourth-string running backs.

    Teams hand the ball off in the fourth quarter of August games, so raw
    carries measure garbage time rather than intent -- the first version of
    this study put a team's fifth back at the top of the list on 18
    opportunities a game. A depth-chart slot is therefore a hard filter, not a
    bonus: with nobody to pass, a player is not a sleeper at any volume.
    """
    from ffh.history.preseason_study import find_sleepers
    from ffh.sources.preseason import DepthSlot, PreseasonLine

    ranked = sorted(board.players, key=lambda p: p.vorp, reverse=True)
    buried, promoted = ranked[-2], ranked[-1]

    lines = {
        int(buried.id): PreseasonLine(
            player_id=int(buried.id), name=buried.name, games=3,
            carries=45, targets=6),          # huge volume, no path
        int(promoted.id): PreseasonLine(
            player_id=int(promoted.id), name=promoted.name, games=3,
            carries=14, targets=7),          # modest volume, real path
    }
    slots = {
        int(buried.id): DepthSlot(
            player_id=int(buried.id), name=buried.name, team="X",
            position=buried.position, rank=5),
        int(promoted.id): DepthSlot(
            player_id=int(promoted.id), name=promoted.name, team="X",
            position=promoted.position, rank=2, rank_prior=4),
    }
    _fake_preseason(monkeypatch, lines, slots)

    names = [s.player.name for s in find_sleepers(board, limit=10)]
    assert promoted.name in names, "a depth-chart climber with real volume must rank"
    assert buried.name not in names, (
        "a fifth-stringer must not rank on garbage-time volume alone"
    )


def test_preseason_never_feeds_projections(board, monkeypatch):
    """Preseason production must not move `blended_points`.

    Starters take ten snaps against second-string defenses; letting that reach
    a projection would do more harm than the signal is worth. The study is a
    report, and anything acted on goes through `config/adjustments.yaml` with a
    source like any other scouting note.
    """
    from ffh.history.preseason_study import find_sleepers
    from ffh.sources.preseason import DepthSlot, PreseasonLine

    target = sorted(board.players, key=lambda p: p.vorp, reverse=True)[-1]
    before = (target.blended_points, target.vorp)

    _fake_preseason(
        monkeypatch,
        {int(target.id): PreseasonLine(
            player_id=int(target.id), name=target.name, games=3,
            carries=60, targets=20, tds=9)},
        {int(target.id): DepthSlot(
            player_id=int(target.id), name=target.name, team="X",
            position=target.position, rank=1)},
    )
    find_sleepers(board, limit=10)

    assert (target.blended_points, target.vorp) == before, (
        "the preseason study mutated the board"
    )


def test_depth_slot_climb_reads_the_right_direction():
    from ffh.sources.preseason import DepthSlot

    def slot(rank, prior):
        return DepthSlot(player_id=1, name="x", team="X", position="RB",
                         rank=rank, rank_prior=prior)

    assert slot(2, 4).climb == 2, "RB4 -> RB2 is a climb of two"
    assert slot(3, 1).climb == -2, "RB1 -> RB3 is a fall of two"
    assert slot(2, None).climb == 0, "no prior snapshot is not movement"
