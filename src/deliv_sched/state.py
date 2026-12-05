"""Mutable schedule state: door bookings and per-minute labor load."""

from .model import Door, Problem, Request
from .timeutil import DAY_MINUTES, ceil_to


class State:
    """Door bookings plus the number of concurrent unloads at every minute."""

    __slots__ = ("problem", "doors", "load", "placed")

    def __init__(self, problem: Problem):
        self.problem = problem
        self.doors: dict[str, list[tuple[int, int, str]]] = {d.door: [] for d in problem.docks}
        self.load = [0] * DAY_MINUTES
        self.placed: dict[str, tuple[str, int, int]] = {}

    def copy(self) -> "State":
        other = State.__new__(State)
        other.problem = self.problem
        other.doors = {k: list(v) for k, v in self.doors.items()}
        other.load = list(self.load)
        other.placed = dict(self.placed)
        return other

    def door_free(self, door_id: str, start: int, end: int) -> bool:
        gap = self.problem.rules.min_gap_minutes
        for s, e, _ in self.doors[door_id]:
            if not (start >= e + gap or end + gap <= s):
                return False
        return True

    def labor_ok(self, start: int, end: int) -> bool:
        cap = self.problem.capacity
        load = self.load
        return all(load[m] < cap[m] for m in range(start, end))

    def can_place(self, door_id: str, start: int, end: int) -> bool:
        return self.door_free(door_id, start, end) and self.labor_ok(start, end)

    def add(self, po: str, door_id: str, start: int, end: int) -> None:
        if po in self.placed:
            raise ValueError(f"{po} already placed")
        bookings = self.doors[door_id]
        bookings.append((start, end, po))
        bookings.sort()
        for m in range(start, end):
            self.load[m] += 1
        self.placed[po] = (door_id, start, end)

    def remove(self, po: str) -> tuple[str, int, int]:
        door_id, start, end = self.placed.pop(po)
        self.doors[door_id].remove((start, end, po))
        for m in range(start, end):
            self.load[m] -= 1
        return door_id, start, end


def candidate_starts(
    problem: Problem, request: Request, door: Door, *, honor_cutoff: bool = True
) -> range:
    """Slot-grid starts where the unload fits the window, door hours and (optionally) cutoff."""
    duration = problem.duration(request.po)
    slot = problem.rules.slot_minutes
    lo = ceil_to(max(request.window_start, door.open), slot)
    hi = min(request.window_end, door.close) - duration
    if honor_cutoff:
        hi = min(hi, problem.rules.last_start)
    if hi < lo:
        return range(0)
    return range(lo, hi + 1, slot)
