import pytest
from _builders import door, make_problem, random_problem, req

from deliv_sched.checker import VIOLATION_CODES, check_schedule, read_schedule_csv
from deliv_sched.reports import schedule_csv
from deliv_sched.scheduler import schedule

DOCKS = [door("DRY"), door("COLD", "reefer", True, False, "05:00", "20:00"),
         door("FLR", "dry", False, True)]
REQS = [req("A", ws="08:00", we="12:00"), req("B", ws="08:00", we="12:00"),
        req("R", reefer=True), req("F", load="floor")]


def problem(**kw):
    return make_problem(DOCKS, REQS, **kw)


def rows(*items):
    return [(i + 2, {"po": po, "door": d, "start": s, "end": e})
            for i, (po, d, s, e) in enumerate(items)]


def codes(found):
    return [v.code for v in found]


def test_clean_schedule():
    assert check_schedule(problem(), rows(("A", "DRY", "08:00", "08:40"),
                                          ("B", "DRY", "09:00", "09:40"))) == []


@pytest.mark.parametrize("item,code", [
    (("A", "DRY", "8am", "08:40"), "bad_row"),
    (("A", "DRY", "08:40", "08:00"), "bad_row"),
    (("NOPE", "DRY", "08:00", "08:40"), "unknown_po"),
    (("A", "D99", "08:00", "08:40"), "unknown_door"),
    (("R", "DRY", "08:00", "08:50"), "door_type_mismatch"),
    (("A", "COLD", "08:00", "08:40"), "door_type_mismatch"),
    (("A", "FLR", "08:00", "08:40"), "load_type_mismatch"),
    (("A", "DRY", "07:30", "08:10"), "outside_window"),
    (("A", "DRY", "11:30", "12:10"), "outside_window"),
    (("R", "COLD", "19:45", "20:35"), "outside_door_hours"),
    (("A", "DRY", "08:05", "08:45"), "off_grid"),
    (("A", "DRY", "08:00", "08:30"), "duration_short"),
])
def test_single_row_violation(item, code):
    assert code in codes(check_schedule(problem(), rows(item)))


def test_after_cutoff():
    p = make_problem([door()], [req("A", ws="19:00", we="21:00")], last_start="19:30")
    found = check_schedule(p, rows(("A", "D1", "19:45", "20:25")))
    assert codes(found) == ["after_cutoff"]
    assert "19:45" in found[0].detail and "19:30" in found[0].detail


def test_duplicate_po():
    found = check_schedule(problem(), rows(("A", "DRY", "08:00", "08:40"),
                                           ("A", "DRY", "10:00", "10:40")))
    assert codes(found) == ["duplicate_po"]


def test_door_overlap():
    found = check_schedule(problem(), rows(("A", "DRY", "08:00", "08:40"),
                                           ("B", "DRY", "08:30", "09:10")))
    assert codes(found) == ["door_overlap"]
    assert found[0].po == "B" and "A" in found[0].detail


def test_gap_violation():
    found = check_schedule(problem(), rows(("A", "DRY", "08:00", "08:40"),
                                           ("B", "DRY", "08:45", "09:25")))
    assert codes(found) == ["gap_violation"]
    assert "5 min after A" in found[0].detail


def test_gap_zero_allows_touching():
    found = check_schedule(problem(gap=0, slot=5), rows(("A", "DRY", "08:00", "08:40"),
                                                         ("B", "DRY", "08:40", "09:20")))
    assert found == []


def test_long_booking_overlaps_two_later():
    p = make_problem([door()], [req("L", pallets=40, ws="08:00", we="12:00"),
                                req("A"), req("B")])
    found = check_schedule(p, rows(("L", "D1", "08:00", "09:55"),
                                   ("A", "D1", "08:30", "09:10"),
                                   ("B", "D1", "09:15", "09:55")))
    assert codes(found) == ["door_overlap", "door_overlap", "gap_violation"]


def test_same_po_different_doors_not_double_counted_overlap():
    found = check_schedule(problem(), rows(("A", "DRY", "08:00", "08:40"),
                                           ("B", "FLR", "08:00", "08:40")))
    assert codes(found) == ["load_type_mismatch"]


def test_labor_cap_exceeded():
    p = make_problem([door("D1"), door("D2"), door("D3")], [req("A"), req("B"), req("C")],
                     max_conc=2)
    found = check_schedule(p, rows(("A", "D1", "08:00", "08:40"),
                                   ("B", "D2", "08:00", "08:40"),
                                   ("C", "D3", "08:15", "08:55")))
    assert codes(found) == ["labor_cap_exceeded"]
    assert found[0].detail == "08:15-08:40: up to 3 concurrent unloads, limit 2"


def test_labor_cap_exceeded_no_crew():
    p = make_problem([door(open_="05:00")], [req("A", ws="05:00")],
                     shifts=(("06:00", "22:00", 2),))
    found = check_schedule(p, rows(("A", "D1", "05:00", "05:40")))
    assert codes(found) == ["labor_cap_exceeded"]
    assert "limit 0" in found[0].detail


def test_two_separate_labor_runs():
    p = make_problem([door("D1"), door("D2")], [req("A"), req("B"), req("C"), req("D")],
                     max_conc=1)
    found = check_schedule(p, rows(("A", "D1", "08:00", "08:40"),
                                   ("B", "D2", "08:00", "08:40"),
                                   ("C", "D1", "10:00", "10:40"),
                                   ("D", "D2", "10:00", "10:40")))
    assert codes(found) == ["labor_cap_exceeded", "labor_cap_exceeded"]


def test_holiday_violation():
    found = check_schedule(problem(holidays=("2026-03-02",)),
                           rows(("A", "DRY", "08:00", "08:40")))
    assert codes(found) == ["holiday"]


def test_multiple_violations_one_row():
    found = check_schedule(problem(), rows(("R", "FLR", "06:05", "06:15")))
    assert set(codes(found)) >= {"door_type_mismatch", "load_type_mismatch", "outside_window",
                                 "off_grid", "duration_short"}


def test_all_codes_documented():
    assert len(set(VIOLATION_CODES)) == len(VIOLATION_CODES) == 15


def test_read_schedule_csv_roundtrip():
    result = schedule(random_problem(4))
    parsed = read_schedule_csv(schedule_csv(result))
    assert len(parsed) == len(result.placements)
    assert check_schedule(result.problem, parsed) == []


def test_read_schedule_csv_missing_column():
    with pytest.raises(ValueError, match="end"):
        read_schedule_csv("po,door,start\nA,D1,08:00\n")


def test_read_schedule_csv_skips_blank():
    assert len(read_schedule_csv("po,door,start,end\n\nA,D1,08:00,08:40\n,,,\n")) == 1


@pytest.mark.parametrize("seed", range(25))
def test_engine_output_passes_checker(seed):
    result = schedule(random_problem(seed))
    assert check_schedule(result.problem, read_schedule_csv(schedule_csv(result))) == []


MULTI_SEEDS = [s for s in range(40) if len(schedule(random_problem(s)).placements) >= 2][:10]


@pytest.mark.parametrize("seed", MULTI_SEEDS)
def test_stacked_booking_is_caught(seed):
    result = schedule(random_problem(seed))
    parsed = read_schedule_csv(schedule_csv(result))
    (l0, r0), (l1, r1) = parsed[0], parsed[1]
    stacked = [(l0, r0), (l1, {**r1, "door": r0["door"], "start": r0["start"],
                               "end": r0["end"]}), *parsed[2:]]
    assert "door_overlap" in codes(check_schedule(result.problem, stacked))
