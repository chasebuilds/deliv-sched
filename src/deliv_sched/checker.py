"""Validate an existing schedule CSV (po, door, start, end) against the rules."""

import csv
import io
from dataclasses import dataclass

from .model import Problem
from .timeutil import DAY_MINUTES, fmt_hhmm, parse_hhmm

SCHEDULE_COLUMNS = ("po", "door", "start", "end")
VIOLATION_CODES = (
    "bad_row",
    "unknown_po",
    "duplicate_po",
    "unknown_door",
    "holiday",
    "door_type_mismatch",
    "load_type_mismatch",
    "outside_window",
    "outside_door_hours",
    "after_cutoff",
    "off_grid",
    "duration_short",
    "door_overlap",
    "gap_violation",
    "labor_cap_exceeded",
)


@dataclass(frozen=True)
class Violation:
    code: str
    po: str
    door: str
    detail: str


def read_schedule_csv(text: str) -> list[tuple[int, dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in SCHEDULE_COLUMNS if c not in header]
    if missing:
        raise ValueError(f"schedule CSV missing column(s): {', '.join(missing)}")
    reader.fieldnames = header
    rows = []
    for row in reader:
        values = {k: (v or "").strip() for k, v in row.items() if k is not None}
        if any(values.values()):
            rows.append((reader.line_num, values))
    return rows


def check_schedule(problem: Problem, rows: list[tuple[int, dict[str, str]]]) -> list[Violation]:
    rules = problem.rules
    out: list[Violation] = []
    good: list[tuple[str, str, int, int]] = []
    seen: set[str] = set()
    for line, row in rows:
        po, door_id = row.get("po", ""), row.get("door", "")
        try:
            start, end = parse_hhmm(row.get("start", "")), parse_hhmm(row.get("end", ""))
        except ValueError as exc:
            out.append(Violation("bad_row", po, door_id, f"line {line}: {exc}"))
            continue
        if end <= start:
            out.append(Violation("bad_row", po, door_id, f"line {line}: end must be after start"))
            continue
        request = problem.request_map.get(po)
        if request is None:
            out.append(Violation("unknown_po", po, door_id, f"line {line}: no request {po!r}"))
            continue
        if po in seen:
            out.append(Violation("duplicate_po", po, door_id, f"line {line}: {po} booked twice"))
            continue
        seen.add(po)
        door = problem.door_map.get(door_id)
        if door is None:
            out.append(Violation("unknown_door", po, door_id, f"line {line}: no door {door_id!r}"))
            continue
        span = f"{fmt_hhmm(start)}-{fmt_hhmm(end)}"
        if problem.facility.is_holiday:
            out.append(Violation("holiday", po, door_id,
                                 f"{problem.facility.date} is a facility holiday"))
        if not door.serves_temperature(request.reefer):
            out.append(Violation("door_type_mismatch", po, door_id,
                                 f"{request.temperature} load on {door.type} door"))
        if not door.handles(request.load_type):
            out.append(Violation("load_type_mismatch", po, door_id,
                                 f"door does not take {request.load_type} loads"))
        if start < request.window_start or end > request.window_end:
            out.append(Violation(
                "outside_window", po, door_id,
                f"{span} is outside window "
                f"{fmt_hhmm(request.window_start)}-{fmt_hhmm(request.window_end)}"))
        if start < door.open or end > door.close:
            out.append(Violation(
                "outside_door_hours", po, door_id,
                f"{span} is outside door hours {fmt_hhmm(door.open)}-{fmt_hhmm(door.close)}"))
        if start > rules.last_start:
            out.append(Violation("after_cutoff", po, door_id,
                                 f"start {fmt_hhmm(start)} after last start "
                                 f"{fmt_hhmm(rules.last_start)}"))
        if start % rules.slot_minutes:
            out.append(Violation("off_grid", po, door_id,
                                 f"start {fmt_hhmm(start)} not on the "
                                 f"{rules.slot_minutes} min grid"))
        need = problem.duration(po)
        if end - start < need:
            out.append(Violation("duration_short", po, door_id,
                                 f"booked {end - start} min, unload needs {need} min"))
        good.append((po, door_id, start, end))

    gap = rules.min_gap_minutes
    for door in problem.docks:
        booked = sorted((s, e, po) for po, d, s, e in good if d == door.door)
        for i, (s1, e1, po1) in enumerate(booked):
            for s2, _e2, po2 in booked[i + 1:]:
                if s2 >= e1 + gap:
                    break
                if s2 < e1:
                    out.append(Violation("door_overlap", po2, door.door,
                                         f"overlaps {po1} ({fmt_hhmm(s1)}-{fmt_hhmm(e1)})"))
                else:
                    out.append(Violation(
                        "gap_violation", po2, door.door,
                        f"starts {s2 - e1} min after {po1} ends; minimum gap is {gap} min"))

    load = [0] * DAY_MINUTES
    for _, _, s, e in good:
        for m in range(s, min(e, DAY_MINUTES)):
            load[m] += 1
    cap = problem.capacity
    m = 0
    while m < DAY_MINUTES:
        if load[m] > cap[m]:
            run_start, peak, limit = m, load[m], cap[m]
            while m < DAY_MINUTES and load[m] > cap[m]:
                peak, limit = max(peak, load[m]), min(limit, cap[m])
                m += 1
            out.append(Violation(
                "labor_cap_exceeded", "", "",
                f"{fmt_hhmm(run_start)}-{fmt_hhmm(m)}: up to {peak} concurrent unloads, "
                f"limit {limit}"))
        else:
            m += 1
    return out
