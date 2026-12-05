"""Immutable input model: doors, carriers, requests, labor, rules, facility."""

import datetime as _dt
from dataclasses import dataclass
from decimal import Decimal
from functools import cached_property

from .timeutil import DAY_MINUTES
from .unload import unload_minutes

DOOR_TYPES = ("dry", "reefer", "both")
LOAD_TYPES = ("palletized", "floor")


@dataclass(frozen=True)
class Door:
    door: str
    type: str
    palletized: bool
    floor_loaded: bool
    open: int
    close: int

    def serves_temperature(self, reefer: bool) -> bool:
        if self.type == "both":
            return True
        return (self.type == "reefer") == reefer

    def handles(self, load_type: str) -> bool:
        return self.palletized if load_type == "palletized" else self.floor_loaded

    def accepts(self, request: "Request") -> bool:
        return self.serves_temperature(request.reefer) and self.handles(request.load_type)

    @property
    def flexibility(self) -> int:
        """Higher means the door can serve more kinds of loads; used to save flexible doors."""
        return (2 if self.type == "both" else 1) + int(self.palletized) + int(self.floor_loaded)


@dataclass(frozen=True)
class Carrier:
    name: str
    free_time_minutes: int
    detention_rate_per_hour: Decimal


@dataclass(frozen=True)
class Request:
    po: str
    carrier: str
    window_start: int
    window_end: int
    load_type: str
    pallets: int
    cases: int
    reefer: bool
    priority: int

    @property
    def temperature(self) -> str:
        return "reefer" if self.reefer else "dry"


@dataclass(frozen=True)
class Shift:
    name: str
    start: int
    end: int
    crews: int


@dataclass(frozen=True)
class Labor:
    pallet_setup_minutes: int
    minutes_per_pallet: Decimal
    floor_setup_minutes: int
    floor_minutes_per_100_cases: Decimal
    reefer_extra_minutes: int
    shifts: tuple[Shift, ...]

    def crews_at(self, minute: int) -> int:
        return sum(s.crews for s in self.shifts if s.start <= minute < s.end)


@dataclass(frozen=True)
class Rules:
    min_gap_minutes: int
    max_concurrent_unloads: int
    slot_minutes: int
    last_start: int
    checkin_minutes: int
    risk_margin_minutes: int


@dataclass(frozen=True)
class Facility:
    name: str
    date: str
    holidays: tuple[str, ...]

    @property
    def is_holiday(self) -> bool:
        return self.date in self.holidays

    @property
    def weekday(self) -> str:
        return _dt.date.fromisoformat(self.date).strftime("%A")


@dataclass(frozen=True)
class Problem:
    facility: Facility
    rules: Rules
    labor: Labor
    docks: tuple[Door, ...]
    carriers: tuple[Carrier, ...]
    requests: tuple[Request, ...]

    @cached_property
    def door_map(self) -> dict[str, Door]:
        return {d.door: d for d in self.docks}

    @cached_property
    def carrier_map(self) -> dict[str, Carrier]:
        return {c.name: c for c in self.carriers}

    @cached_property
    def request_map(self) -> dict[str, Request]:
        return {r.po: r for r in self.requests}

    @cached_property
    def durations(self) -> dict[str, int]:
        return {r.po: unload_minutes(r, self.labor) for r in self.requests}

    @cached_property
    def capacity(self) -> tuple[int, ...]:
        """Concurrent unloads allowed at each minute: min(rule cap, crews on shift)."""
        cap = self.rules.max_concurrent_unloads
        return tuple(min(cap, self.labor.crews_at(m)) for m in range(DAY_MINUTES))

    @cached_property
    def priority_levels(self) -> tuple[int, ...]:
        return tuple(sorted({r.priority for r in self.requests}))

    def duration(self, po: str) -> int:
        return self.durations[po]
