"""Deterministic synthetic demo: a fictional DC with 8 doors and 60 appointment requests."""

import random
from pathlib import Path

from .loader import problem_from_texts
from .model import Problem
from .timeutil import fmt_hhmm

SEED = 20260302
FACILITY_NAME = "Example Distribution Center (fictional)"
OPERATING_DATE = "2026-03-02"
RANDOM_REQUESTS = 54

DOCKS = (
    ("D01", "dry", True, False, "06:00", "22:00"),
    ("D02", "dry", True, False, "06:00", "22:00"),
    ("D03", "dry", True, False, "06:00", "22:00"),
    ("D04", "dry", True, True, "06:00", "22:00"),
    ("D05", "dry", False, True, "07:00", "17:00"),
    ("D06", "reefer", True, False, "05:00", "20:00"),
    ("D07", "reefer", True, False, "05:00", "20:00"),
    ("D08", "both", True, False, "06:00", "22:00"),
)

CARRIERS = (
    ("Acme Example Freight", 120, "75.00"),
    ("Fictional Freightways", 120, "65.00"),
    ("Notreal Logistics", 90, "80.00"),
    ("Demo Linehaul", 120, "50.00"),
    ("Testbed Trucking", 60, "90.00"),
    ("Imaginary Express", 120, "70.00"),
    ("Sample Cold Chain", 90, "95.00"),
    ("Mock Motor Lines", 120, "60.00"),
)

FACILITY_TOML = f"""# Synthetic demo facility. Every name and number here is made up.
[facility]
name = "{FACILITY_NAME}"
date = "{OPERATING_DATE}"
holidays = ["2026-01-01", "2026-05-25", "2026-07-04", "2026-09-07", "2026-11-26", "2026-12-25"]

[rules]
min_gap_minutes = 15
max_concurrent_unloads = 6
slot_minutes = 15
last_start = "19:30"
checkin_minutes = 15
risk_margin_minutes = 30

[labor]
pallet_setup_minutes = 15
minutes_per_pallet = 2.5
floor_setup_minutes = 20
floor_minutes_per_100_cases = 4.0
reefer_extra_minutes = 10

[[labor.shifts]]
name = "day"
start = "06:00"
end = "14:00"
crews = 5

[[labor.shifts]]
name = "swing"
start = "14:00"
end = "22:00"
crews = 4
"""

# Hand-built requests that each show one way a request can fail.
EDGE_CASES = (
    # carrier, start, end, load, pallets, cases, reefer, priority
    ("Sample Cold Chain", "08:00", "12:00", "floor", 0, 1200, True, 2),   # no_compatible_door
    ("Demo Linehaul", "10:00", "10:45", "palletized", 28, 0, False, 2),   # window_too_short
    ("Mock Motor Lines", "22:15", "23:45", "palletized", 10, 0, False, 3),  # outside_hours
    ("Imaginary Express", "19:45", "21:30", "palletized", 12, 0, False, 3),  # after_cutoff
    ("Sample Cold Chain", "05:00", "06:15", "palletized", 10, 0, True, 1),  # no_labor_shift
    ("Testbed Trucking", "13:30", "17:30", "floor", 0, 2400, False, 3),   # crowded floor door
)

HOUR_WEIGHTS = {6: 6, 7: 8, 8: 8, 9: 7, 10: 6, 11: 5, 12: 4, 13: 5, 14: 5, 15: 4, 16: 3,
                17: 2, 18: 2}
WINDOW_LENGTHS = (90, 120, 150, 180, 240, 300)


def _yn(flag: bool) -> str:
    return "yes" if flag else "no"


def generate_requests(seed: int = SEED) -> list[tuple]:
    rng = random.Random(seed)
    names = [c[0] for c in CARRIERS]
    hours = list(HOUR_WEIGHTS)
    weights = [HOUR_WEIGHTS[h] for h in hours]
    rows = []
    for _ in range(RANDOM_REQUESTS):
        carrier = rng.choice(names)
        reefer = carrier == "Sample Cold Chain" or rng.random() < 0.15
        floor = not reefer and rng.random() < 0.2
        pallets = 0 if floor else rng.randint(8, 30)
        cases = rng.randint(6, 24) * 100 if floor else 0
        priority = rng.choices((1, 2, 3), weights=(3, 4, 3))[0]
        start = rng.choices(hours, weights=weights)[0] * 60 + rng.choice((0, 30))
        end = min(start + rng.choice(WINDOW_LENGTHS), 23 * 60)
        rows.append((carrier, fmt_hhmm(start), fmt_hhmm(end),
                     "floor" if floor else "palletized", pallets, cases, reefer, priority))
    rows.extend(EDGE_CASES)
    return rows


def generate_inputs(seed: int = SEED) -> dict[str, str]:
    """Return the four input files as text, keyed by file name."""
    docks = ["door,type,palletized,floor_loaded,open,close"]
    docks += [f"{d},{t},{_yn(p)},{_yn(f)},{o},{c}" for d, t, p, f, o, c in DOCKS]
    carriers = ["carrier,free_time_minutes,detention_rate_per_hour"]
    carriers += [f"{n},{ft},{rate}" for n, ft, rate in CARRIERS]
    reqs = ["po,carrier,window_start,window_end,load_type,pallets,cases,reefer,priority"]
    for i, (carrier, ws, we, load, pallets, cases, reefer, prio) in enumerate(
            generate_requests(seed), start=1):
        reqs.append(f"PO-{48100 + i},{carrier},{ws},{we},{load},{pallets},{cases},"
                    f"{_yn(reefer)},{prio}")
    return {
        "facility.toml": FACILITY_TOML,
        "docks.csv": "\n".join(docks) + "\n",
        "carriers.csv": "\n".join(carriers) + "\n",
        "requests.csv": "\n".join(reqs) + "\n",
    }


def build_problem(seed: int = SEED) -> Problem:
    return problem_from_texts(generate_inputs(seed))


def write_inputs(directory: str | Path, seed: int = SEED) -> list[str]:
    folder = Path(directory)
    folder.mkdir(parents=True, exist_ok=True)
    texts = generate_inputs(seed)
    for name, text in texts.items():
        with open(folder / name, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    return sorted(texts)


def demo_outputs(seed: int = SEED) -> dict[str, str]:
    """Inputs plus every report for the demo, keyed by relative path (posix style)."""
    from .reports import render_outputs
    from .scheduler import schedule
    from .whatif import build_scenarios, run_whatif

    problem = build_problem(seed)
    result = schedule(problem)
    outcomes = run_whatif(problem, build_scenarios(problem), result)
    files = {f"inputs/{k}": v for k, v in generate_inputs(seed).items()}
    files.update(render_outputs(result, outcomes))
    return files
