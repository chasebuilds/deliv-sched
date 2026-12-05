from decimal import Decimal

import pytest
from _builders import carrier, door, labor, make_problem, req

from deliv_sched.detention import assess, money
from deliv_sched.model import Rules
from deliv_sched.timeutil import ceil_to, fmt_hhmm, parse_hhmm
from deliv_sched.unload import explain_unload, unload_minutes


@pytest.mark.parametrize("text,minutes", [
    ("00:00", 0), ("06:30", 390), ("6:30", 390), ("12:05", 725), ("23:59", 1439),
    ("24:00", 1440), (" 07:15 ", 435),
])
def test_parse_hhmm_ok(text, minutes):
    assert parse_hhmm(text) == minutes


@pytest.mark.parametrize("text", [
    "", "7", "07:5", "07:60", "25:00", "24:01", "ab:cd", "07:00:00", "-1:00", "07.30",
])
def test_parse_hhmm_rejects(text):
    with pytest.raises(ValueError):
        parse_hhmm(text)


@pytest.mark.parametrize("minutes,text", [(0, "00:00"), (59, "00:59"), (390, "06:30"),
                                          (1440, "24:00")])
def test_fmt_hhmm(minutes, text):
    assert fmt_hhmm(minutes) == text


def test_fmt_hhmm_negative():
    with pytest.raises(ValueError):
        fmt_hhmm(-5)


@pytest.mark.parametrize("value,step,out", [(0, 15, 0), (1, 15, 15), (15, 15, 15),
                                            (16, 15, 30), (391, 30, 420)])
def test_ceil_to(value, step, out):
    assert ceil_to(value, step) == out


LAB = labor()


@pytest.mark.parametrize("pallets,reefer,expected", [
    (1, False, 15 + 3),     # ceil(2.5) = 3
    (2, False, 15 + 5),
    (10, False, 15 + 25),
    (26, False, 15 + 65),
    (26, True, 15 + 65 + 10),
    (27, False, 15 + 68),   # ceil(67.5) = 68
])
def test_unload_palletized(pallets, reefer, expected):
    assert unload_minutes(req("A", pallets=pallets, reefer=reefer), LAB) == expected


@pytest.mark.parametrize("cases,expected", [
    (100, 20 + 4), (1800, 20 + 72), (1825, 20 + 73), (2400, 20 + 96), (1, 20 + 1),
])
def test_unload_floor(cases, expected):
    r = req("A", load="floor", cases=cases, pallets=0)
    assert unload_minutes(r, LAB) == expected


def test_unload_exact_decimal_no_float_drift():
    lab = labor(per_pallet="0.1")
    # 30 x 0.1 is exactly 3 in Decimal; float would give 3.0000000000000004 -> 4
    assert unload_minutes(req("A", pallets=30), lab) == 15 + 3


def test_explain_unload_matches_minutes():
    r = req("A", pallets=26, reefer=True)
    text = explain_unload(r, LAB)
    assert text.endswith(f"= {unload_minutes(r, LAB)} min")
    assert "reefer check 10" in text
    f = req("B", load="floor", cases=1800, pallets=0)
    assert explain_unload(f, LAB) == (
        "floor-loaded: setup 20 + ceil(1800 cases x 4.0 min / 100) 72 = 92 min")


RULES = Rules(15, 6, 15, 1200, 15, 30)


@pytest.mark.parametrize("wait,unload,free,rate,over,cost,risk", [
    (45, 92, 120, "75.00", 32, "40.00", "likely"),
    (0, 60, 120, "75.00", 0, "0.00", "ok"),
    (0, 80, 120, "75.00", 0, "0.00", "at_risk"),   # dwell 95 > 120 - 30
    (0, 75, 120, "75.00", 0, "0.00", "ok"),        # dwell 90 == 120 - 30: not at risk
    (10, 95, 120, "75.00", 0, "0.00", "at_risk"),  # dwell 120 == free: not over
    (11, 95, 120, "75.00", 1, "1.25", "likely"),
    (30, 60, 60, "90.00", 45, "67.50", "likely"),
    (0, 46, 60, "50.00", 1, "0.83", "likely"),     # 0.8333 rounds to 0.83
    (0, 47, 60, "65.00", 2, "2.17", "likely"),     # 2.1666 rounds to 2.17
])
def test_detention_math(wait, unload, free, rate, over, cost, risk):
    d = assess(480, 480 + wait, unload, carrier(free=free, rate=rate), RULES)
    assert d.wait == wait
    assert d.dwell == 15 + wait + unload
    assert d.over == over
    assert d.cost == Decimal(cost)
    assert d.risk == risk
    assert d.cents == int(Decimal(cost) * 100)


def test_detention_wait_never_negative():
    d = assess(600, 540, 60, carrier(), RULES)
    assert d.wait == 0


def test_detention_math_text():
    d = assess(480, 525, 92, carrier(free=120, rate="75.00"), RULES)
    assert d.math() == ("dwell = check-in 15 + wait 45 + unload 92 = 152 min; over free time "
                        "120 = 32 min; cost = 32/60 h x $75.00/h = $40.00")
    ok = assess(480, 480, 30, carrier(free=120), RULES)
    assert "75 min to spare" in ok.math()


def test_money_format():
    assert money(Decimal("1234.5")) == "$1,234.50"


def test_door_accepts_matrix():
    dry = door("A", "dry", True, False)
    reefer = door("B", "reefer", True, True)
    both = door("C", "both", False, True)
    assert dry.accepts(req("x"))
    assert not dry.accepts(req("x", reefer=True))
    assert not dry.accepts(req("x", load="floor"))
    assert reefer.accepts(req("x", reefer=True, load="floor"))
    assert not reefer.accepts(req("x"))
    assert both.accepts(req("x", load="floor"))
    assert both.accepts(req("x", load="floor", reefer=True))
    assert not both.accepts(req("x"))
    assert dry.flexibility < reefer.flexibility < both.flexibility + 1


def test_capacity_is_min_of_rule_and_crews():
    p = make_problem([door()], [req("A")], max_conc=3,
                     shifts=(("06:00", "14:00", 5), ("12:00", "22:00", 1)))
    assert p.capacity[parse_hhmm("07:00")] == 3
    assert p.capacity[parse_hhmm("13:00")] == 3   # 5 + 1 crews, capped at 3
    assert p.capacity[parse_hhmm("15:00")] == 1
    assert p.capacity[parse_hhmm("05:59")] == 0
    assert p.capacity[parse_hhmm("22:00")] == 0
