"""Greedy-with-priority scheduler plus a deterministic local-improvement pass.

Objective (lexicographic, smaller key is better):
  1. scheduled count per priority level, highest priority first (maximize)
  2. total expected detention cost in cents (minimize)
  3. latest unload end (minimize)
  4. sum of unload ends (minimize)
"""

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal

from .detention import Detention, assess
from .model import Problem, Request
from .state import State, candidate_starts
from .timeutil import fmt_hhmm

REASONS = (
    "holiday",
    "no_compatible_door",
    "window_too_short",
    "outside_hours",
    "after_cutoff",
    "no_labor_shift",
    "labor_cap",
    "doors_full",
)
MOVE_KINDS = ("insert", "bump", "shift", "swap")


@dataclass(frozen=True)
class Placement:
    po: str
    carrier: str
    door: str
    start: int
    end: int
    unload_minutes: int
    priority: int
    detention: Detention


@dataclass(frozen=True)
class Miss:
    po: str
    carrier: str
    priority: int
    reason: str
    detail: str


@dataclass(frozen=True)
class Result:
    problem: Problem
    placements: tuple[Placement, ...]
    unscheduled: tuple[Miss, ...]
    objective: tuple
    moves: dict[str, int] = field(default_factory=dict)

    @property
    def scheduled_by_priority(self) -> dict[int, int]:
        counts = Counter(p.priority for p in self.placements)
        return {lvl: counts[lvl] for lvl in self.problem.priority_levels}

    @property
    def requested_by_priority(self) -> dict[int, int]:
        counts = Counter(r.priority for r in self.problem.requests)
        return {lvl: counts[lvl] for lvl in self.problem.priority_levels}

    @property
    def detention_total(self) -> Decimal:
        return sum((p.detention.cost for p in self.placements), Decimal("0.00"))

    @property
    def makespan(self) -> int:
        return max((p.end for p in self.placements), default=0)

    def risk_counts(self) -> dict[str, int]:
        counts = Counter(p.detention.risk for p in self.placements)
        return {k: counts[k] for k in ("likely", "at_risk", "ok")}


def detention_for(problem: Problem, request: Request, start: int) -> Detention:
    return assess(
        request.window_start,
        start,
        problem.duration(request.po),
        problem.carrier_map[request.carrier],
        problem.rules,
    )


def best_placement(
    state: State, request: Request, only_door: str | None = None
) -> tuple[str, int] | None:
    """Cheapest feasible (door, start). Ties: earlier start, less flexible door, file order."""
    problem = state.problem
    duration = problem.duration(request.po)
    best = None
    for index, door in enumerate(problem.docks):
        if only_door is not None and door.door != only_door:
            continue
        if not door.accepts(request):
            continue
        for start in candidate_starts(problem, request, door):
            if state.can_place(door.door, start, start + duration):
                cents = detention_for(problem, request, start).cents
                key = (cents, start, door.flexibility, index)
                if best is None or key < best[0]:
                    best = (key, door.door, start)
                break  # later starts on this door only add wait
    return None if best is None else (best[1], best[2])


def place(state: State, request: Request, where: tuple[str, int]) -> None:
    door_id, start = where
    state.add(request.po, door_id, start, start + state.problem.duration(request.po))


def greedy_order(problem: Problem) -> list[Request]:
    def key(r: Request):
        latest_start = r.window_end - problem.duration(r.po)
        return (r.priority, latest_start, r.window_start, r.po)

    return sorted(problem.requests, key=key)


def objective(state: State) -> tuple:
    problem = state.problem
    counts = Counter(problem.request_map[po].priority for po in state.placed)
    cents = 0
    ends = []
    for po, (_, start, end) in state.placed.items():
        cents += detention_for(problem, problem.request_map[po], start).cents
        ends.append(end)
    return tuple(-counts[lvl] for lvl in problem.priority_levels) + (
        cents,
        max(ends, default=0),
        sum(ends),
    )


def greedy(problem: Problem) -> State:
    state = State(problem)
    if problem.facility.is_holiday:
        return state
    for request in greedy_order(problem):
        where = best_placement(state, request)
        if where is not None:
            place(state, request, where)
    return state


def _unscheduled(state: State) -> list[Request]:
    return [r for r in greedy_order(state.problem) if r.po not in state.placed]


def _overlaps(a: Request, b_start: int, b_end: int) -> bool:
    return a.window_start < b_end and b_start < a.window_end


def _insert_pass(state: State, moves: Counter) -> bool:
    changed = False
    for request in _unscheduled(state):
        where = best_placement(state, request)
        if where is not None:
            place(state, request, where)
            moves["insert"] += 1
            changed = True
    return changed


def improve(state: State, max_rounds: int = 10) -> tuple[State, dict[str, int]]:
    """First-improvement local search: insert, bump, shift and swap moves."""
    problem = state.problem
    moves: Counter = Counter()
    if problem.facility.is_holiday:
        return state, {k: 0 for k in MOVE_KINDS}
    reqs = problem.request_map
    for _ in range(max_rounds):
        improved = _insert_pass(state, moves)
        best = objective(state)

        # bump: put an unscheduled request in, take a lower-or-equal priority one out,
        # then try to put that one back somewhere else.
        for u in _unscheduled(state):
            if u.po in state.placed:
                continue
            victims = sorted(
                (
                    po
                    for po, (door_id, s, e) in state.placed.items()
                    if reqs[po].priority >= u.priority
                    and problem.door_map[door_id].accepts(u)
                    and _overlaps(u, s, e)
                ),
                key=lambda po: (-reqs[po].priority, po),
            )
            for victim in victims:
                trial = state.copy()
                trial.remove(victim)
                where = best_placement(trial, u)
                if where is None:
                    continue
                place(trial, u, where)
                back = best_placement(trial, reqs[victim])
                if back is not None:
                    place(trial, reqs[victim], back)
                key = objective(trial)
                if key < best:
                    state, best, improved = trial, key, True
                    moves["bump"] += 1
                    break

        # shift: take one appointment out and put it back at its best spot.
        order = sorted(
            state.placed,
            key=lambda po: (-detention_for(problem, reqs[po], state.placed[po][1]).cents, po),
        )
        for po in order:
            trial = state.copy()
            old = trial.remove(po)
            where = best_placement(trial, reqs[po])
            if where is None or where == old[:2]:
                continue
            place(trial, reqs[po], where)
            key = objective(trial)
            if key < best:
                state, best, improved = trial, key, True
                moves["shift"] += 1

        # swap: exchange the doors of two appointments.
        pos = sorted(state.placed)
        for i, a in enumerate(pos):
            for b in pos[i + 1:]:
                if a not in state.placed or b not in state.placed:
                    continue
                door_a, door_b = state.placed[a][0], state.placed[b][0]
                if door_a == door_b:
                    continue
                if not (problem.door_map[door_b].accepts(reqs[a])
                        and problem.door_map[door_a].accepts(reqs[b])):
                    continue
                trial = state.copy()
                trial.remove(a)
                trial.remove(b)
                where_b = best_placement(trial, reqs[b], only_door=door_a)
                if where_b is None:
                    continue
                place(trial, reqs[b], where_b)
                where_a = best_placement(trial, reqs[a], only_door=door_b)
                if where_a is None:
                    continue
                place(trial, reqs[a], where_a)
                key = objective(trial)
                if key < best:
                    state, best, improved = trial, key, True
                    moves["swap"] += 1
        if not improved:
            break
    _insert_pass(state, moves)
    return state, {k: moves[k] for k in MOVE_KINDS}


def diagnose(state: State, request: Request) -> tuple[str, str]:
    """Exact reason a request is not on the schedule, checked against the final state."""
    problem = state.problem
    rules = problem.rules
    if problem.facility.is_holiday:
        return "holiday", f"{problem.facility.date} is a facility holiday; dock closed"
    duration = problem.duration(request.po)
    doors = [d for d in problem.docks if d.accepts(request)]
    if not doors:
        load = "floor-loaded" if request.load_type == "floor" else "palletized"
        return (
            "no_compatible_door",
            f"needs a {request.temperature} door that takes {load} loads; "
            f"none of {len(problem.docks)} doors match",
        )
    span = request.window_end - request.window_start
    if span < duration:
        return (
            "window_too_short",
            f"window {fmt_hhmm(request.window_start)}-{fmt_hhmm(request.window_end)} is "
            f"{span} min, unload needs {duration} min",
        )
    loose = [(d, s) for d in doors for s in candidate_starts(problem, request, d,
                                                             honor_cutoff=False)]
    if not loose:
        hours = ", ".join(f"{d.door} {fmt_hhmm(d.open)}-{fmt_hhmm(d.close)}" for d in doors)
        return (
            "outside_hours",
            f"a {duration} min unload cannot fit inside both the window "
            f"{fmt_hhmm(request.window_start)}-{fmt_hhmm(request.window_end)} and door hours "
            f"({hours})",
        )
    cands = [(d, s) for d, s in loose if s <= rules.last_start]
    if not cands:
        earliest = min(s for _, s in loose)
        return (
            "after_cutoff",
            f"earliest fitting start {fmt_hhmm(earliest)} is after the last allowed start "
            f"{fmt_hhmm(rules.last_start)}",
        )
    cap = problem.capacity
    staffed = [(d, s) for d, s in cands if all(cap[m] > 0 for m in range(s, s + duration))]
    if not staffed:
        return (
            "no_labor_shift",
            f"every fitting start ({len(cands)}) overlaps minutes with no crew on shift",
        )
    door_free = [(d, s) for d, s in staffed if state.door_free(d.door, s, s + duration)]
    labor_blocked = [(d, s) for d, s in door_free if not state.labor_ok(s, s + duration)]
    if labor_blocked:
        return (
            "labor_cap",
            f"{len(labor_blocked)} door-free start(s) blocked by the concurrent unload limit "
            f"(lower of the rule cap {rules.max_concurrent_unloads} and crews on shift)",
        )
    names = ", ".join(sorted({d.door for d, _ in staffed}))
    return (
        "doors_full",
        f"all {len(staffed)} fitting start(s) on {names} overlap another appointment or its "
        f"{rules.min_gap_minutes} min gap",
    )


def build_result(state: State, moves: dict[str, int] | None = None) -> Result:
    problem = state.problem
    placements = []
    for po, (door_id, start, end) in state.placed.items():
        request = problem.request_map[po]
        placements.append(
            Placement(
                po=po,
                carrier=request.carrier,
                door=door_id,
                start=start,
                end=end,
                unload_minutes=problem.duration(po),
                priority=request.priority,
                detention=detention_for(problem, request, start),
            )
        )
    door_index = {d.door: i for i, d in enumerate(problem.docks)}
    placements.sort(key=lambda p: (door_index[p.door], p.start, p.po))
    misses = []
    for request in problem.requests:
        if request.po in state.placed:
            continue
        reason, detail = diagnose(state, request)
        misses.append(Miss(request.po, request.carrier, request.priority, reason, detail))
    misses.sort(key=lambda m: (m.priority, m.po))
    return Result(
        problem=problem,
        placements=tuple(placements),
        unscheduled=tuple(misses),
        objective=objective(state),
        moves=dict(moves or {k: 0 for k in MOVE_KINDS}),
    )


def schedule(problem: Problem, *, local_search: bool = True, max_rounds: int = 10) -> Result:
    state = greedy(problem)
    moves = None
    if local_search:
        state, moves = improve(state, max_rounds=max_rounds)
    return build_result(state, moves)
