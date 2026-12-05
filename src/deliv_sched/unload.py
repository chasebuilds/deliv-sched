"""Unload time model.

palletized:    setup + ceil(pallets x minutes_per_pallet)
floor-loaded:  setup + ceil(cases x minutes_per_100_cases / 100)
reefer loads add a fixed temperature-check allowance.
"""

import math
from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover
    from .model import Labor, Request


def _ceil(value: Decimal) -> int:
    return math.ceil(value)


def unload_minutes(request: "Request", labor: "Labor") -> int:
    if request.load_type == "palletized":
        minutes = labor.pallet_setup_minutes + _ceil(request.pallets * labor.minutes_per_pallet)
    else:
        minutes = labor.floor_setup_minutes + _ceil(
            request.cases * labor.floor_minutes_per_100_cases / 100
        )
    if request.reefer:
        minutes += labor.reefer_extra_minutes
    return minutes


def explain_unload(request: "Request", labor: "Labor") -> str:
    """One-line worked formula for a request's unload time."""
    if request.load_type == "palletized":
        work = _ceil(request.pallets * labor.minutes_per_pallet)
        text = (
            f"palletized: setup {labor.pallet_setup_minutes} + ceil({request.pallets} pallets x "
            f"{labor.minutes_per_pallet} min) {work}"
        )
        total = labor.pallet_setup_minutes + work
    else:
        work = _ceil(request.cases * labor.floor_minutes_per_100_cases / 100)
        text = (
            f"floor-loaded: setup {labor.floor_setup_minutes} + ceil({request.cases} cases x "
            f"{labor.floor_minutes_per_100_cases} min / 100) {work}"
        )
        total = labor.floor_setup_minutes + work
    if request.reefer:
        text += f" + reefer check {labor.reefer_extra_minutes}"
        total += labor.reefer_extra_minutes
    return f"{text} = {total} min"
