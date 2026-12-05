"""What-if scenarios: add a door, extend hours, and compare against the baseline."""

import dataclasses
from dataclasses import dataclass
from decimal import Decimal

from .loader import InputError, parse_bool
from .model import DOOR_TYPES, Door, Problem
from .reports import overall_utilization
from .scheduler import Result, schedule
from .timeutil import DAY_MINUTES, fmt_hhmm, parse_hhmm

DEFAULT_EXTEND_MINUTES = 120


@dataclass(frozen=True)
class Scenario:
    name: str
    description: str
    problem: Problem


@dataclass(frozen=True)
class Outcome:
    name: str
    description: str
    requests: int
    scheduled: int
    unscheduled: int
    by_priority: dict[int, int]
    detention_total: Decimal
    likely_detention: int
    makespan: int
    utilization_pct: float

    @classmethod
    def from_result(cls, name: str, description: str, result: Result) -> "Outcome":
        return cls(
            name=name,
            description=description,
            requests=len(result.problem.requests),
            scheduled=len(result.placements),
            unscheduled=len(result.unscheduled),
            by_priority=result.scheduled_by_priority,
            detention_total=result.detention_total,
            likely_detention=result.risk_counts()["likely"],
            makespan=result.makespan,
            utilization_pct=overall_utilization(result),
        )


def _next_door_id(problem: Problem) -> str:
    n = 1
    while f"NEW{n}" in problem.door_map:
        n += 1
    return f"NEW{n}"


def parse_door_spec(spec: str, problem: Problem) -> Door:
    """Parse ``type=both,palletized=yes,floor=yes,open=06:00,close=22:00[,door=D09]``."""
    fields: dict[str, str] = {}
    for part in spec.split(","):
        if not part.strip():
            continue
        if "=" not in part:
            raise InputError(f"--add-door: expected key=value, got {part.strip()!r}")
        key, value = part.split("=", 1)
        fields[key.strip().lower()] = value.strip()
    allowed = {"door", "type", "palletized", "floor", "floor_loaded", "open", "close"}
    unknown = sorted(set(fields) - allowed)
    if unknown:
        raise InputError(f"--add-door: unknown key(s): {', '.join(unknown)}")
    kind = fields.get("type", "both").lower()
    if kind not in DOOR_TYPES:
        raise InputError(f"--add-door: type must be one of {', '.join(DOOR_TYPES)}")
    where = "--add-door"
    pallet = parse_bool(fields.get("palletized", "yes"), where)
    floor = parse_bool(fields.get("floor", fields.get("floor_loaded", "yes")), where)
    if not (pallet or floor):
        raise InputError("--add-door: door must take palletized or floor loads")
    try:
        start = parse_hhmm(fields["open"]) if "open" in fields else min(
            d.open for d in problem.docks)
        end = parse_hhmm(fields["close"]) if "close" in fields else max(
            d.close for d in problem.docks)
    except ValueError as exc:
        raise InputError(f"--add-door: {exc}") from None
    if end <= start:
        raise InputError("--add-door: close must be after open")
    door_id = fields.get("door") or _next_door_id(problem)
    if door_id in problem.door_map:
        raise InputError(f"--add-door: door {door_id!r} already exists")
    return Door(door_id, kind, pallet, floor, start, end)


def with_added_door(problem: Problem, door: Door) -> Problem:
    return dataclasses.replace(problem, docks=problem.docks + (door,))


def with_extended_hours(problem: Problem, minutes: int) -> Problem:
    """Push door closes, the last-start cutoff and the latest shift end out by ``minutes``."""
    if minutes <= 0:
        raise InputError("--extend-hours must be a positive number of minutes")
    docks = tuple(
        dataclasses.replace(d, close=min(DAY_MINUTES, d.close + minutes)) for d in problem.docks
    )
    rules = dataclasses.replace(
        problem.rules, last_start=min(DAY_MINUTES, problem.rules.last_start + minutes)
    )
    shifts = problem.labor.shifts
    if shifts:
        latest = max(s.end for s in shifts)
        shifts = tuple(
            dataclasses.replace(s, end=min(DAY_MINUTES, s.end + minutes)) if s.end == latest else s
            for s in shifts
        )
    labor = dataclasses.replace(problem.labor, shifts=shifts)
    return dataclasses.replace(problem, docks=docks, rules=rules, labor=labor)


def describe_door(door: Door) -> str:
    loads = "/".join(x for x, ok in (("pallet", door.palletized), ("floor", door.floor_loaded))
                     if ok)
    return f"{door.door} ({door.type}, {loads}, {fmt_hhmm(door.open)}-{fmt_hhmm(door.close)})"


def build_scenarios(
    problem: Problem, add_door: str | None = None, extend_minutes: int | None = None
) -> list[Scenario]:
    """Requested scenarios; with neither option, one added flexible door and +120 min."""
    if add_door is None and extend_minutes is None:
        add_door, extend_minutes = "type=both,palletized=yes,floor=yes", DEFAULT_EXTEND_MINUTES
    out = []
    if add_door is not None:
        door = parse_door_spec(add_door, problem)
        out.append(Scenario("add_door", f"add door {describe_door(door)}",
                            with_added_door(problem, door)))
    if extend_minutes is not None:
        out.append(Scenario(
            "extend_hours",
            f"extend door close, last start and latest shift by {extend_minutes} min",
            with_extended_hours(problem, extend_minutes)))
    return out


def run_whatif(
    problem: Problem, scenarios: list[Scenario], baseline: Result | None = None
) -> list[Outcome]:
    base = baseline if baseline is not None else schedule(problem)
    outcomes = [Outcome.from_result("baseline", "inputs as given", base)]
    for sc in scenarios:
        outcomes.append(Outcome.from_result(sc.name, sc.description, schedule(sc.problem)))
    return outcomes
