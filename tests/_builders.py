"""Small builders for hand-made and seeded random problems, plus an independent checker."""

import random
from decimal import Decimal

from deliv_sched.model import Carrier, Door, Facility, Labor, Problem, Request, Rules, Shift
from deliv_sched.scheduler import REASONS
from deliv_sched.timeutil import fmt_hhmm, parse_hhmm


def door(door_id="D1", kind="dry", pallet=True, floor=False, open_="06:00", close="22:00"):
    return Door(door_id, kind, pallet, floor, parse_hhmm(open_), parse_hhmm(close))


def carrier(name="Carrier A", free=120, rate="60.00"):
    return Carrier(name, free, Decimal(rate))


def req(po, carrier_name="Carrier A", ws="08:00", we="12:00", load="palletized", pallets=10,
        cases=0, reefer=False, priority=2):
    if load == "floor" and cases == 0:
        cases, pallets = 1000, 0
    return Request(po, carrier_name, parse_hhmm(ws), parse_hhmm(we), load, pallets, cases,
                   reefer, priority)


def labor(shifts=(("06:00", "22:00", 6),), pallet_setup=15, per_pallet="2.5", floor_setup=20,
          per_100="4.0", reefer_extra=10):
    return Labor(pallet_setup, Decimal(per_pallet), floor_setup, Decimal(per_100), reefer_extra,
                 tuple(Shift(f"s{i}", parse_hhmm(a), parse_hhmm(b), c)
                       for i, (a, b, c) in enumerate(shifts)))


def make_problem(docks, requests, carriers=None, *, gap=15, max_conc=6, slot=15,
                 last_start="20:00", checkin=15, margin=30, shifts=(("06:00", "22:00", 6),),
                 date="2026-03-02", holidays=(), **labor_kw):
    rules = Rules(gap, max_conc, slot, parse_hhmm(last_start), checkin, margin)
    return Problem(
        Facility("Test DC (fictional)", date, tuple(holidays)),
        rules,
        labor(shifts, **labor_kw),
        tuple(docks),
        tuple(carriers or [carrier()]),
        tuple(requests),
    )


def random_problem(seed: int, tiny: bool = False) -> Problem:
    rng = random.Random(seed)
    if tiny:
        n_doors, n_req, slot = 2, rng.randint(3, 5), 30
        day0, day1 = 8 * 60, 13 * 60
    else:
        n_doors, n_req, slot = rng.randint(1, 5), rng.randint(5, 30), rng.choice((15, 30))
        day0, day1 = 5 * 60, 23 * 60
    docks = []
    for i in range(n_doors):
        kind = rng.choice(("dry", "dry", "reefer", "both", "both"))
        pallet = rng.random() < 0.85
        floor = (not pallet) or rng.random() < 0.5
        o = rng.randrange(day0, day0 + 180, 30)
        c = rng.randrange(max(o + 120, day1 - 240), day1 + 1, 30)
        docks.append(Door(f"D{i + 1}", kind, pallet, floor, o, c))
    carriers = [Carrier(f"Carrier {c}", rng.choice((60, 90, 120)),
                        Decimal(rng.choice(("45.00", "60.00", "82.50")))) for c in "ABC"]
    shifts = []
    t = day0
    while t < day1:
        end = min(day1, t + rng.choice((240, 360, 480)))
        crews = rng.randint(1, 3) if tiny else rng.choice((0, 1, 2, 2, 3, 4))
        shifts.append(Shift(f"s{len(shifts)}", t, end, crews))
        t = end
    rules = Rules(rng.choice((0, 10, 15, 30)), rng.randint(1, 5), slot,
                  rng.randrange(day1 - 300, day1 - 59, 30), rng.choice((0, 15)), 30)
    requests = []
    for i in range(n_req):
        reefer = rng.random() < 0.3
        floor = rng.random() < 0.25
        ws = rng.randrange(day0, day1 - 60, 15)
        we = min(day1 + 60, ws + rng.choice((45, 90, 120, 180, 300, 420)))
        requests.append(Request(
            f"PO-{seed}-{i:02d}", rng.choice(carriers).name, ws, we,
            "floor" if floor else "palletized",
            0 if floor else rng.randint(1, 26 if not tiny else 12),
            rng.randint(2, 20) * 100 if floor else 0,
            reefer, rng.randint(1, 3)))
    labor_obj = Labor(rng.choice((10, 15)), Decimal(rng.choice(("1.5", "2.5", "3"))),
                      20, Decimal("4.0"), rng.choice((0, 10)), tuple(shifts))
    holidays = ("2026-03-02",) if seed % 37 == 36 else ()
    return Problem(Facility("Random DC (fictional)", "2026-03-02", holidays), rules, labor_obj,
                   tuple(docks), tuple(carriers), tuple(requests))


def feasibility_errors(result) -> list[str]:
    """Independent re-implementation of every hard rule. Returns human-readable errors."""
    p = result.problem
    errs = []
    placed = [x.po for x in result.placements]
    missed = [m.po for m in result.unscheduled]
    if len(set(placed)) != len(placed):
        errs.append("duplicate placement")
    if set(placed) & set(missed):
        errs.append("request both placed and unscheduled")
    if sorted(placed + missed) != sorted(r.po for r in p.requests):
        errs.append("placed + unscheduled != requests")
    if p.facility.date in p.facility.holidays and placed:
        errs.append("placement on a holiday")
    for m in result.unscheduled:
        if m.reason not in REASONS:
            errs.append(f"unknown reason {m.reason}")
    doors = {d.door: d for d in p.docks}
    reqs = {r.po: r for r in p.requests}
    for x in result.placements:
        r, d = reqs[x.po], doors[x.door]
        tag = f"{x.po}@{x.door} {fmt_hhmm(x.start)}"
        temp_ok = d.type == "both" or (d.type == "reefer") == r.reefer
        load_ok = d.palletized if r.load_type == "palletized" else d.floor_loaded
        if not temp_ok:
            errs.append(f"{tag}: door type")
        if not load_ok:
            errs.append(f"{tag}: load type")
        if x.start % p.rules.slot_minutes:
            errs.append(f"{tag}: off grid")
        if x.start < r.window_start or x.end > r.window_end:
            errs.append(f"{tag}: window")
        if x.start < d.open or x.end > d.close:
            errs.append(f"{tag}: door hours")
        if x.start > p.rules.last_start:
            errs.append(f"{tag}: cutoff")
        if x.end - x.start != p.duration(x.po):
            errs.append(f"{tag}: duration")
    for d in p.docks:
        mine = sorted((x.start, x.end, x.po) for x in result.placements if x.door == d.door)
        for (_s1, e1, a), (s2, _e2, b) in zip(mine, mine[1:], strict=False):
            if s2 < e1:
                errs.append(f"{d.door}: {a} and {b} overlap")
            elif s2 < e1 + p.rules.min_gap_minutes:
                errs.append(f"{d.door}: {a} and {b} gap")
    for minute in range(1440):
        n = sum(1 for x in result.placements if x.start <= minute < x.end)
        if n == 0:
            continue
        crews = sum(s.crews for s in p.labor.shifts if s.start <= minute < s.end)
        if n > min(crews, p.rules.max_concurrent_unloads):
            errs.append(f"labor at {fmt_hhmm(minute)}: {n}")
            break
    return errs
