from decimal import Decimal

import pytest

from deliv_sched.demo import generate_inputs
from deliv_sched.loader import (
    InputError,
    load_problem,
    parse_bool,
    parse_carriers,
    parse_docks,
    parse_facility,
    parse_requests,
    problem_from_texts,
)

DOCK_HEAD = "door,type,palletized,floor_loaded,open,close\n"
CARRIER_HEAD = "carrier,free_time_minutes,detention_rate_per_hour\n"
REQ_HEAD = "po,carrier,window_start,window_end,load_type,pallets,cases,reefer,priority\n"


def test_demo_inputs_load():
    p = problem_from_texts(generate_inputs())
    assert len(p.docks) == 8
    assert len(p.requests) == 60
    assert len(p.carriers) == 8
    assert p.facility.name == "Example Distribution Center (fictional)"
    assert p.labor.minutes_per_pallet == Decimal("2.5")
    assert [s.crews for s in p.labor.shifts] == [5, 4]


def test_load_problem_from_disk(tmp_path):
    for name, text in generate_inputs().items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    assert len(load_problem(tmp_path).requests) == 60


def test_load_problem_missing_file(tmp_path):
    texts = generate_inputs()
    for name in ("docks.csv", "carriers.csv", "facility.toml"):
        (tmp_path / name).write_text(texts[name], encoding="utf-8")
    with pytest.raises(InputError, match="requests.csv"):
        load_problem(tmp_path)


def test_load_problem_missing_dir(tmp_path):
    with pytest.raises(InputError, match="not found"):
        load_problem(tmp_path / "nope")


def test_problem_from_texts_missing_key():
    with pytest.raises(InputError, match="missing input file"):
        problem_from_texts({"docks.csv": DOCK_HEAD})


def test_bom_is_tolerated(tmp_path):
    texts = generate_inputs()
    for name, text in texts.items():
        (tmp_path / name).write_text("﻿" + text if name.endswith(".csv") else text,
                                     encoding="utf-8")
    assert len(load_problem(tmp_path).docks) == 8


@pytest.mark.parametrize("word,value", [("yes", True), ("Y", True), ("true", True), ("1", True),
                                        ("no", False), ("N", False), ("FALSE", False),
                                        ("0", False)])
def test_parse_bool(word, value):
    assert parse_bool(word, "x") is value


def test_parse_bool_bad():
    with pytest.raises(InputError, match="yes/no"):
        parse_bool("maybe", "x")


def test_docks_parse_and_blank_lines():
    docks = parse_docks(DOCK_HEAD + "D1,dry,yes,no,06:00,22:00\n\n D2 , Reefer ,y,y,05:00,20:00\n")
    assert [d.door for d in docks] == ["D1", "D2"]
    assert docks[1].type == "reefer" and docks[1].floor_loaded


@pytest.mark.parametrize("row,match", [
    ("D1,cold,yes,no,06:00,22:00", "type must be"),
    ("D1,dry,maybe,no,06:00,22:00", "yes/no"),
    ("D1,dry,no,no,06:00,22:00", "neither"),
    ("D1,dry,yes,no,22:00,06:00", "close must be after open"),
    ("D1,dry,yes,no,6am,22:00", "open"),
    (",dry,yes,no,06:00,22:00", "empty"),
    ("D1,dry,yes,no,06:00,22:00\nD1,dry,yes,no,06:00,22:00", "duplicate door"),
])
def test_docks_errors(row, match):
    with pytest.raises(InputError, match=match):
        parse_docks(DOCK_HEAD + row + "\n")


def test_docks_error_has_line_number():
    with pytest.raises(InputError, match=r"docks.csv:3"):
        parse_docks(DOCK_HEAD + "D1,dry,yes,no,06:00,22:00\nD2,cold,yes,no,06:00,22:00\n")


def test_docks_missing_column():
    with pytest.raises(InputError, match="missing column"):
        parse_docks("door,type\nD1,dry\n")


def test_docks_empty():
    with pytest.raises(InputError, match="no doors"):
        parse_docks(DOCK_HEAD)


@pytest.mark.parametrize("row,match", [
    ("A,abc,50", "whole number"),
    ("A,-5,50", ">= 0"),
    ("A,120,lots", "number"),
    ("A,120,-1", "non-negative"),
    (",120,50", "empty"),
    ("A,120,50\nA,90,50", "duplicate carrier"),
])
def test_carrier_errors(row, match):
    with pytest.raises(InputError, match=match):
        parse_carriers(CARRIER_HEAD + row + "\n")


def test_carrier_rate_decimal():
    (c,) = parse_carriers(CARRIER_HEAD + "A,120,82.50\n")
    assert c.detention_rate_per_hour == Decimal("82.50")


@pytest.mark.parametrize("row,match", [
    ("P1,Nobody,08:00,12:00,palletized,10,0,no,1", "unknown carrier"),
    ("P1,A,12:00,08:00,palletized,10,0,no,1", "window_end must be after"),
    ("P1,A,08:00,12:00,boxed,10,0,no,1", "load_type"),
    ("P1,A,08:00,12:00,palletized,0,0,no,1", "pallets > 0"),
    ("P1,A,08:00,12:00,floor,0,0,no,1", "cases > 0"),
    ("P1,A,08:00,12:00,palletized,10,0,no,0", "priority must be >= 1"),
    ("P1,A,08:00,12:00,palletized,ten,0,no,1", "whole number"),
    ("P1,A,8am,12:00,palletized,10,0,no,1", "window_start"),
    ("P1,A,08:00,12:00,palletized,10,0,perhaps,1", "yes/no"),
    (",A,08:00,12:00,palletized,10,0,no,1", "po is empty"),
    ("P1,A,08:00,12:00,palletized,10,0,no,1\nP1,A,08:00,12:00,palletized,10,0,no,1",
     "duplicate po"),
])
def test_request_errors(row, match):
    with pytest.raises(InputError, match=match):
        parse_requests(REQ_HEAD + row + "\n", {"A"})


@pytest.mark.parametrize("alias", ["floor", "floor_loaded", "floor-loaded", "Floor"])
def test_request_floor_aliases(alias):
    (r,) = parse_requests(REQ_HEAD + f"P1,A,08:00,12:00,{alias},,900,no,2\n", {"A"})
    assert r.load_type == "floor" and r.cases == 900 and r.pallets == 0


FAC = generate_inputs()["facility.toml"]


def test_facility_parse():
    fac, rules, lab = parse_facility(FAC)
    assert fac.date == "2026-03-02" and not fac.is_holiday and fac.weekday == "Monday"
    assert rules.slot_minutes == 15 and rules.last_start == 19 * 60 + 30
    assert lab.floor_minutes_per_100_cases == Decimal("4.0")


@pytest.mark.parametrize("old,new,match", [
    ('slot_minutes = 15', 'slot_minutes = 7', "divide 1440"),
    ('slot_minutes = 15', 'slot_minutes = 0', ">= 1"),
    ('max_concurrent_unloads = 6', 'max_concurrent_unloads = 0', ">= 1"),
    ('min_gap_minutes = 15', 'min_gap_minutes = "x"', "integer"),
    ('last_start = "19:30"', 'last_start = "7pm"', "last_start"),
    ('date = "2026-03-02"', 'date = "March 2"', "bad date"),
    ('minutes_per_pallet = 2.5', 'minutes_per_pallet = -1', "non-negative"),
    ('start = "06:00"', 'start = "23:00"', "end must be after start"),
    ('crews = 5', 'crews = -1', "crews"),
    ('[rules]', '[rulez]', "missing key 'rules'"),
    ('checkin_minutes = 15\n', '', "checkin_minutes"),
    ('min_gap_minutes = 15', 'min_gap_minutes = true', "integer"),
])
def test_facility_errors(old, new, match):
    assert old in FAC
    with pytest.raises(InputError, match=match):
        parse_facility(FAC.replace(old, new, 1))


def test_facility_bad_toml():
    with pytest.raises(InputError, match="facility.toml"):
        parse_facility("[facility\nname=")


def test_facility_holiday_flag():
    fac, _, _ = parse_facility(FAC.replace('date = "2026-03-02"', 'date = "2026-12-25"'))
    assert fac.is_holiday
