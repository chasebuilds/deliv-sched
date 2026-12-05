"""Each unscheduled reason, triggered on purpose."""

import pytest
from _builders import door, feasibility_errors, make_problem, req

from deliv_sched.scheduler import schedule


def only_miss(problem):
    result = schedule(problem)
    assert feasibility_errors(result) == []
    assert len(result.unscheduled) >= 1
    return result.unscheduled[-1] if len(result.unscheduled) > 1 else result.unscheduled[0]


def test_holiday():
    p = make_problem([door()], [req("A"), req("B")], holidays=("2026-03-02",))
    r = schedule(p)
    assert r.placements == ()
    assert {m.reason for m in r.unscheduled} == {"holiday"}
    assert "2026-03-02" in r.unscheduled[0].detail


def test_holiday_list_other_dates_ignored():
    p = make_problem([door()], [req("A")], holidays=("2026-12-25",))
    assert len(schedule(p).placements) == 1


@pytest.mark.parametrize("docks,request_kwargs", [
    ([door("D", "dry")], {"reefer": True}),
    ([door("D", "reefer")], {"reefer": False}),
    ([door("D", "dry", True, False)], {"load": "floor"}),
    ([door("D", "dry", False, True)], {"load": "palletized"}),
    ([door("D", "reefer", True, False), door("E", "dry", True, True)],
     {"reefer": True, "load": "floor"}),
])
def test_no_compatible_door(docks, request_kwargs):
    m = only_miss(make_problem(docks, [req("A", **request_kwargs)]))
    assert m.reason == "no_compatible_door"
    assert f"none of {len(docks)} doors match" in m.detail


def test_window_too_short():
    m = only_miss(make_problem([door()], [req("A", ws="10:00", we="10:30", pallets=10)]))
    assert m.reason == "window_too_short"
    assert m.detail == "window 10:00-10:30 is 30 min, unload needs 40 min"


def test_window_exactly_long_enough_is_scheduled():
    r = schedule(make_problem([door()], [req("A", ws="10:00", we="10:40", pallets=10)]))
    assert len(r.placements) == 1


def test_window_long_enough_but_off_grid_is_outside_hours():
    # 40 min unload, 45 min window starting off the 15 min grid -> no grid start fits
    m = only_miss(make_problem([door()], [req("A", ws="10:05", we="10:50", pallets=10)]))
    assert m.reason == "outside_hours"


@pytest.mark.parametrize("ws,we", [("22:15", "23:45"), ("04:00", "06:20"), ("21:45", "23:00")])
def test_outside_hours(ws, we):
    m = only_miss(make_problem([door(open_="06:00", close="22:00")],
                               [req("A", ws=ws, we=we)], last_start="23:00"))
    assert m.reason == "outside_hours"
    assert "D1 06:00-22:00" in m.detail


def test_after_cutoff():
    m = only_miss(make_problem([door()], [req("A", ws="19:45", we="21:30")],
                               last_start="19:30"))
    assert m.reason == "after_cutoff"
    assert m.detail == "earliest fitting start 19:45 is after the last allowed start 19:30"


def test_cutoff_boundary_start_allowed():
    r = schedule(make_problem([door()], [req("A", ws="19:30", we="21:30")], last_start="19:30"))
    assert r.placements[0].start == 19 * 60 + 30


def test_no_labor_shift():
    m = only_miss(make_problem([door(open_="05:00")], [req("A", ws="05:00", we="06:20")],
                               shifts=(("06:00", "14:00", 3),)))
    assert m.reason == "no_labor_shift"


def test_no_labor_shift_when_zero_crews():
    m = only_miss(make_problem([door()], [req("A")], shifts=(("06:00", "22:00", 0),)))
    assert m.reason == "no_labor_shift"


def test_labor_cap():
    docks = [door("D1"), door("D2")]
    p = make_problem(docks, [req("A", ws="08:00", we="08:40", priority=1),
                             req("B", ws="08:00", we="08:40", priority=2)], max_conc=1)
    m = only_miss(p)
    assert m.po == "B" and m.reason == "labor_cap"
    assert "rule cap 1" in m.detail


def test_labor_cap_from_crews():
    docks = [door("D1"), door("D2")]
    p = make_problem(docks, [req("A", ws="08:00", we="08:40", priority=1),
                             req("B", ws="08:00", we="08:40", priority=2)],
                     shifts=(("06:00", "22:00", 1),))
    assert only_miss(p).reason == "labor_cap"


def test_doors_full():
    p = make_problem([door()], [req("A", ws="08:00", we="08:40", priority=1),
                                req("B", ws="08:00", we="09:00", priority=2)])
    m = only_miss(p)
    assert m.po == "B" and m.reason == "doors_full"
    assert "15 min gap" in m.detail


def test_doors_full_because_of_gap_only():
    # B could start at 08:45 without the gap rule; with a 15 min gap it cannot.
    p = make_problem([door()], [req("A", ws="08:00", we="08:40", priority=1),
                                req("B", ws="08:45", we="09:25", priority=2)], gap=15)
    assert only_miss(p).reason == "doors_full"
    p0 = make_problem([door()], [req("A", ws="08:00", we="08:40", priority=1),
                                 req("B", ws="08:45", we="09:25", priority=2)], gap=0)
    assert len(schedule(p0).placements) == 2


def test_reason_precedence_door_before_window():
    m = only_miss(make_problem([door("D", "dry")], [req("A", reefer=True, ws="10:00",
                                                        we="10:05")]))
    assert m.reason == "no_compatible_door"


def test_unscheduled_sorted_by_priority_then_po():
    p = make_problem([door("D", "dry")], [req("Z", reefer=True, priority=1),
                                          req("B", reefer=True, priority=2),
                                          req("A", reefer=True, priority=2)])
    assert [m.po for m in schedule(p).unscheduled] == ["Z", "A", "B"]
