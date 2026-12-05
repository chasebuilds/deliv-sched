"""Detention risk.

Assumption: the driver checks in at the opening of the requested window.

dwell    = check-in minutes + wait (door start - window start) + unload minutes
over     = max(0, dwell - carrier free time)
cost     = over / 60 x detention rate per hour, rounded half-up to cents
risk     = "likely" if over > 0, "at_risk" if dwell is within the risk margin of
           the free time, else "ok"
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from .model import Carrier, Rules

CENT = Decimal("0.01")
RISK_LEVELS = ("ok", "at_risk", "likely")


@dataclass(frozen=True)
class Detention:
    arrival: int
    start: int
    wait: int
    checkin: int
    unload: int
    dwell: int
    free_time: int
    over: int
    rate: Decimal
    cost: Decimal
    risk: str

    @property
    def cents(self) -> int:
        return int(self.cost * 100)

    def math(self) -> str:
        head = (
            f"dwell = check-in {self.checkin} + wait {self.wait} + unload {self.unload} "
            f"= {self.dwell} min"
        )
        if self.over == 0:
            slack = self.free_time - self.dwell
            return f"{head}; free time {self.free_time} min, {slack} min to spare; cost $0.00"
        return (
            f"{head}; over free time {self.free_time} = {self.over} min; "
            f"cost = {self.over}/60 h x ${self.rate:.2f}/h = ${self.cost:.2f}"
        )


def money(value: Decimal) -> str:
    return f"${value:,.2f}"


def assess(arrival: int, start: int, unload: int, carrier: Carrier, rules: Rules) -> Detention:
    wait = max(0, start - arrival)
    dwell = rules.checkin_minutes + wait + unload
    over = max(0, dwell - carrier.free_time_minutes)
    cost = (Decimal(over) * carrier.detention_rate_per_hour / 60).quantize(CENT, ROUND_HALF_UP)
    if over > 0:
        risk = "likely"
    elif dwell > carrier.free_time_minutes - rules.risk_margin_minutes:
        risk = "at_risk"
    else:
        risk = "ok"
    return Detention(
        arrival=arrival,
        start=start,
        wait=wait,
        checkin=rules.checkin_minutes,
        unload=unload,
        dwell=dwell,
        free_time=carrier.free_time_minutes,
        over=over,
        rate=carrier.detention_rate_per_hour,
        cost=cost,
        risk=risk,
    )
