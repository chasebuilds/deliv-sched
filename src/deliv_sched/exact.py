"""Exhaustive search for tiny instances. Used by tests to bound the heuristic."""

from .model import Problem
from .scheduler import objective
from .state import State, candidate_starts

MAX_REQUESTS = 6


def solve_exact(problem: Problem, limit: int = MAX_REQUESTS) -> tuple[tuple, dict]:
    """Return (best objective key, {po: (door, start, end)}) over every feasible schedule."""
    if len(problem.requests) > limit:
        raise ValueError(f"exact search is limited to {limit} requests")
    state = State(problem)
    requests = list(problem.requests)
    options = []
    for request in requests:
        opts = []
        if not problem.facility.is_holiday:
            for door in problem.docks:
                if door.accepts(request):
                    opts.extend((door.door, s) for s in candidate_starts(problem, request, door))
        options.append(opts)
    best: list = [objective(state), dict(state.placed)]

    def walk(i: int) -> None:
        if i == len(requests):
            key = objective(state)
            if key < best[0]:
                best[0], best[1] = key, dict(state.placed)
            return
        request = requests[i]
        duration = problem.duration(request.po)
        walk(i + 1)
        for door_id, start in options[i]:
            if state.can_place(door_id, start, start + duration):
                state.add(request.po, door_id, start, start + duration)
                walk(i + 1)
                state.remove(request.po)

    walk(0)
    return best[0], best[1]
