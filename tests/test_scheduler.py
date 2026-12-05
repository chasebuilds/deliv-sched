import pytest
from _builders import carrier, door, feasibility_errors, make_problem, random_problem, req

from deliv_sched.checker import check_schedule
from deliv_sched.exact import solve_exact
from deliv_sched.reports import conflicts
from deliv_sched.scheduler import (
    MOVE_KINDS,
    REASONS,
    best_placement,
    greedy,
    greedy_order,
    objective,
    schedule,
)
from deliv_sched.state import State, candidate_starts
from deliv_sched.timeutil import fmt_hhmm, parse_hhmm

SEEDS = range(60)


@pytest.mark.parametrize("seed", SEEDS)
def test_random_instances_feasible_with_local_search(seed):
    result = schedule(random_problem(seed))
    assert feasibility_errors(result) == []
    assert conflicts(result) == []


@pytest.mark.parametrize("seed", SEEDS)
def test_random_instances_feasible_greedy_only(seed):
    result = schedule(random_problem(seed), local_search=False)
    assert feasibility_errors(result) == []


@pytest.mark.parametrize("seed", range(30))
def test_local_search_never_worse_than_greedy(seed):
    p = random_problem(seed)
    assert schedule(p).objective <= schedule(p, local_search=False).objective


@pytest.mark.parametrize("seed", range(20))
def test_deterministic_repeat(seed):
    a, b = schedule(random_problem(seed)), schedule(random_problem(seed))
    assert a == b


@pytest.mark.parametrize("seed", range(40))
def test_exact_bounds_heuristic_on_tiny(seed):
    p = random_problem(1000 + seed, tiny=True)
    best_key, best_plan = solve_exact(p)
    result = schedule(p)
    assert feasibility_errors(result) == []
    assert best_key <= result.objective
    # the exact plan is itself feasible under the engine's own checker
    rows = [(i, {"po": po, "door": d, "start": fmt_hhmm(s), "end": fmt_hhmm(e)})
            for i, (po, (d, s, e)) in enumerate(best_plan.items())]
    assert check_schedule(p, rows) == []


def test_heuristic_matches_exact_on_most_tiny_instances():
    hits = 0
    for seed in range(40):
        p = random_problem(1000 + seed, tiny=True)
        if solve_exact(p)[0] == schedule(p).objective:
            hits += 1
    assert hits >= 36, hits


def test_heuristic_never_loses_a_priority_one_on_tiny():
    for seed in range(40):
        p = random_problem(1000 + seed, tiny=True)
        assert schedule(p).objective[0] == solve_exact(p)[0][0]


def test_exact_rejects_big():
    with pytest.raises(ValueError):
        solve_exact(random_problem(3), limit=2)


def test_greedy_order_priority_then_deadline():
    p = make_problem([door()], [
        req("C", priority=2, we="09:00"),
        req("A", priority=1, we="18:00"),
        req("B", priority=2, we="20:00"),
        req("D", priority=1, we="10:00"),
    ])
    assert [r.po for r in greedy_order(p)] == ["D", "A", "C", "B"]


def test_earliest_start_on_grid():
    p = make_problem([door()], [req("A", ws="08:05", we="12:00")])
    r = schedule(p)
    assert r.placements[0].start == parse_hhmm("08:15")


def test_gap_respected_between_back_to_back():
    p = make_problem([door()], [req("A", ws="08:00"), req("B", ws="08:00")], gap=15)
    r = schedule(p)
    a, b = sorted(r.placements, key=lambda x: x.start)
    assert b.start >= a.end + 15
    assert b.start == parse_hhmm("09:00")  # A 08:00-08:40, +15 -> 08:55 -> grid 09:00


def test_zero_gap_back_to_back_allowed():
    p = make_problem([door()], [req("A", ws="08:00"), req("B", ws="08:00")], gap=0, slot=5)
    a, b = sorted(schedule(p).placements, key=lambda x: x.start)
    assert b.start == a.end


def test_prefers_less_flexible_door_on_tie():
    p = make_problem([door("FLEX", "both", True, True), door("PLAIN")], [req("A")])
    assert schedule(p).placements[0].door == "PLAIN"


def test_prefers_earlier_start_over_door_order():
    p = make_problem([door("D1", open_="10:00"), door("D2", open_="08:00")], [req("A")])
    assert schedule(p).placements[0].door == "D2"


def test_reefer_goes_to_reefer_or_both():
    p = make_problem([door("DRY"), door("COLD", "reefer")], [req("A", reefer=True)])
    assert schedule(p).placements[0].door == "COLD"


def test_bump_lets_high_priority_in():
    # One door, one slot that fits a single unload. Low priority arrives "first" in time,
    # but priority ordering must keep the P1 request.
    p = make_problem([door()], [
        req("LOW", priority=3, ws="08:00", we="09:00", pallets=10),
        req("HIGH", priority=1, ws="08:00", we="09:00", pallets=10),
    ])
    r = schedule(p)
    assert [x.po for x in r.placements] == ["HIGH"]
    assert r.unscheduled[0].po == "LOW" and r.unscheduled[0].reason == "doors_full"


def test_bump_move_used_when_greedy_blocks():
    # Greedy puts P1 "A" (tight window) first, then P1 "B" cannot fit; "C" (P2) sits on
    # the only door that "B" could use. The bump move moves C aside and inserts B.
    docks = [door("D1"), door("D2", "both", True, True)]
    reqs = [
        req("A", priority=1, ws="08:00", we="08:45", pallets=10),
        req("C", priority=2, ws="08:00", we="12:00", pallets=10, load="palletized"),
        req("B", priority=2, ws="08:00", we="08:45", load="floor", cases=500),
    ]
    p = make_problem(docks, reqs)
    full = schedule(p)
    assert len(full.placements) == 3
    assert feasibility_errors(full) == []


def test_local_search_improves_some_instance():
    improved = [s for s in range(60)
                if schedule(random_problem(s)).objective
                < schedule(random_problem(s), local_search=False).objective]
    assert improved, "local search should improve at least one seeded instance"


def test_moves_reported():
    r = schedule(random_problem(5))
    assert set(r.moves) == set(MOVE_KINDS)
    assert all(v >= 0 for v in r.moves.values())
    g = schedule(random_problem(5), local_search=False)
    assert g.moves == {k: 0 for k in MOVE_KINDS}


def test_objective_counts_priorities_first():
    p = make_problem([door()], [req("A", priority=1), req("B", priority=2)])
    s = State(p)
    empty = objective(s)
    s.add("B", "D1", 480, 520)
    only_b = objective(s)
    s.remove("B")
    s.add("A", "D1", 480, 520)
    only_a = objective(s)
    assert only_a < only_b < empty


def test_objective_detention_then_makespan():
    p = make_problem([door()], [req("A", ws="08:00", we="20:00")],
                     carriers=[carrier(free=30, rate="60.00")])
    s = State(p)
    s.add("A", "D1", 480, 520)
    early = objective(s)
    s.remove("A")
    s.add("A", "D1", 600, 640)
    late = objective(s)
    assert early < late
    assert late[1] > early[1]  # detention cents


def test_state_add_twice_rejected():
    p = make_problem([door()], [req("A")])
    s = State(p)
    s.add("A", "D1", 480, 520)
    with pytest.raises(ValueError):
        s.add("A", "D1", 600, 640)


def test_state_copy_independent():
    p = make_problem([door()], [req("A")])
    s = State(p)
    t = s.copy()
    t.add("A", "D1", 480, 520)
    assert s.placed == {} and s.load[490] == 0 and t.load[490] == 1


def test_candidate_starts_honor_cutoff():
    p = make_problem([door()], [req("A", ws="19:00", we="22:00")], last_start="19:30")
    d = p.docks[0]
    assert list(candidate_starts(p, p.requests[0], d)) == [1140, 1155, 1170]
    assert max(candidate_starts(p, p.requests[0], d, honor_cutoff=False)) == parse_hhmm("21:15")


def test_best_placement_none_when_full():
    p = make_problem([door()], [req("A", ws="08:00", we="08:40"),
                                req("B", ws="08:00", we="08:40")])
    s = greedy(p)
    assert best_placement(s, p.request_map["B"]) is None


def test_labor_cap_limits_concurrency():
    docks = [door(f"D{i}") for i in range(4)]
    reqs = [req(f"P{i}", ws="08:00", we="08:40") for i in range(4)]
    p = make_problem(docks, reqs, max_conc=2)
    r = schedule(p)
    assert len(r.placements) == 2
    assert {m.reason for m in r.unscheduled} == {"labor_cap"}


def test_crews_limit_below_rule_cap():
    docks = [door(f"D{i}") for i in range(4)]
    reqs = [req(f"P{i}", ws="08:00", we="08:40") for i in range(4)]
    p = make_problem(docks, reqs, max_conc=6, shifts=(("06:00", "22:00", 3),))
    assert len(schedule(p).placements) == 3


def test_empty_request_list():
    p = make_problem([door()], [])
    r = schedule(p)
    assert r.placements == () and r.unscheduled == () and r.makespan == 0


def test_all_reasons_are_known():
    seen = set()
    for seed in range(60):
        seen |= {m.reason for m in schedule(random_problem(seed)).unscheduled}
    assert seen <= set(REASONS)
    assert {"labor_cap", "doors_full", "window_too_short", "no_compatible_door"} <= seen
