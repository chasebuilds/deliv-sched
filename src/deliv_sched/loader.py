"""Read and validate the input directory (docks.csv, carriers.csv, requests.csv, facility.toml)."""

import csv
import datetime as _dt
import io
import tomllib
from decimal import Decimal, InvalidOperation
from pathlib import Path

from .model import (
    DOOR_TYPES,
    Carrier,
    Door,
    Facility,
    Labor,
    Problem,
    Request,
    Rules,
    Shift,
)
from .timeutil import DAY_MINUTES, parse_hhmm

INPUT_FILES = ("facility.toml", "docks.csv", "carriers.csv", "requests.csv")
DOCK_COLUMNS = ("door", "type", "palletized", "floor_loaded", "open", "close")
CARRIER_COLUMNS = ("carrier", "free_time_minutes", "detention_rate_per_hour")
REQUEST_COLUMNS = (
    "po", "carrier", "window_start", "window_end", "load_type",
    "pallets", "cases", "reefer", "priority",
)
TRUE_WORDS = {"yes", "y", "true", "1"}
FALSE_WORDS = {"no", "n", "false", "0"}
LOAD_ALIASES = {
    "palletized": "palletized", "pallet": "palletized",
    "floor": "floor", "floor_loaded": "floor", "floor-loaded": "floor",
}


class InputError(ValueError):
    """Raised for any invalid input, with the file name and line number."""


def _where(name: str, line: int | None = None) -> str:
    return f"{name}:{line}" if line is not None else name


def parse_bool(value: str, where: str) -> bool:
    word = value.strip().lower()
    if word in TRUE_WORDS:
        return True
    if word in FALSE_WORDS:
        return False
    raise InputError(f"{where}: expected yes/no, got {value!r}")


def _int(value: str, where: str, field: str, minimum: int = 0) -> int:
    text = value.strip()
    if text == "":
        text = "0"
    try:
        number = int(text)
    except ValueError:
        raise InputError(f"{where}: {field} must be a whole number, got {value!r}") from None
    if number < minimum:
        raise InputError(f"{where}: {field} must be >= {minimum}, got {number}")
    return number


def _decimal(value, where: str, field: str) -> Decimal:
    try:
        number = Decimal(str(value).strip())
    except InvalidOperation:
        raise InputError(f"{where}: {field} must be a number, got {value!r}") from None
    if not number.is_finite() or number < 0:
        raise InputError(f"{where}: {field} must be a non-negative number, got {value!r}")
    return number


def _time(value: str, where: str, field: str) -> int:
    try:
        return parse_hhmm(value)
    except ValueError as exc:
        raise InputError(f"{where}: {field}: {exc}") from None


def _rows(text: str, name: str, required: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip() for h in (reader.fieldnames or [])]
    missing = [c for c in required if c not in header]
    if missing:
        raise InputError(f"{name}: missing column(s): {', '.join(missing)}")
    reader.fieldnames = header
    rows = []
    for row in reader:
        values = {k: (v or "").strip() for k, v in row.items() if k is not None}
        if not any(values.values()):
            continue
        rows.append((reader.line_num, values))
    return rows


def parse_docks(text: str, name: str = "docks.csv") -> tuple[Door, ...]:
    docks: list[Door] = []
    seen: set[str] = set()
    for line, row in _rows(text, name, DOCK_COLUMNS):
        where = _where(name, line)
        door_id = row["door"]
        if not door_id:
            raise InputError(f"{where}: door id is empty")
        if door_id in seen:
            raise InputError(f"{where}: duplicate door {door_id!r}")
        seen.add(door_id)
        kind = row["type"].lower()
        if kind not in DOOR_TYPES:
            raise InputError(f"{where}: type must be one of {', '.join(DOOR_TYPES)}, got {kind!r}")
        pallet = parse_bool(row["palletized"], where)
        floor = parse_bool(row["floor_loaded"], where)
        if not (pallet or floor):
            raise InputError(f"{where}: door {door_id} handles neither palletized nor floor loads")
        start, end = _time(row["open"], where, "open"), _time(row["close"], where, "close")
        if end <= start:
            raise InputError(f"{where}: close must be after open")
        docks.append(Door(door_id, kind, pallet, floor, start, end))
    if not docks:
        raise InputError(f"{name}: no doors defined")
    return tuple(docks)


def parse_carriers(text: str, name: str = "carriers.csv") -> tuple[Carrier, ...]:
    carriers: list[Carrier] = []
    seen: set[str] = set()
    for line, row in _rows(text, name, CARRIER_COLUMNS):
        where = _where(name, line)
        cname = row["carrier"]
        if not cname:
            raise InputError(f"{where}: carrier name is empty")
        if cname in seen:
            raise InputError(f"{where}: duplicate carrier {cname!r}")
        seen.add(cname)
        carriers.append(
            Carrier(
                cname,
                _int(row["free_time_minutes"], where, "free_time_minutes"),
                _decimal(row["detention_rate_per_hour"], where, "detention_rate_per_hour"),
            )
        )
    return tuple(carriers)


def parse_requests(
    text: str, carriers: set[str], name: str = "requests.csv"
) -> tuple[Request, ...]:
    requests: list[Request] = []
    seen: set[str] = set()
    for line, row in _rows(text, name, REQUEST_COLUMNS):
        where = _where(name, line)
        po = row["po"]
        if not po:
            raise InputError(f"{where}: po is empty")
        if po in seen:
            raise InputError(f"{where}: duplicate po {po!r}")
        seen.add(po)
        if row["carrier"] not in carriers:
            raise InputError(f"{where}: unknown carrier {row['carrier']!r}")
        start = _time(row["window_start"], where, "window_start")
        end = _time(row["window_end"], where, "window_end")
        if end <= start:
            raise InputError(f"{where}: window_end must be after window_start")
        load = LOAD_ALIASES.get(row["load_type"].lower())
        if load is None:
            raise InputError(
                f"{where}: load_type must be palletized or floor, got {row['load_type']!r}"
            )
        pallets = _int(row["pallets"], where, "pallets")
        cases = _int(row["cases"], where, "cases")
        if load == "palletized" and pallets == 0:
            raise InputError(f"{where}: palletized load needs pallets > 0")
        if load == "floor" and cases == 0:
            raise InputError(f"{where}: floor-loaded load needs cases > 0")
        requests.append(
            Request(
                po=po,
                carrier=row["carrier"],
                window_start=start,
                window_end=end,
                load_type=load,
                pallets=pallets,
                cases=cases,
                reefer=parse_bool(row["reefer"], where),
                priority=_int(row["priority"], where, "priority", minimum=1),
            )
        )
    return tuple(requests)


def _need(table: dict, key: str, where: str):
    if key not in table:
        raise InputError(f"{where}: missing key {key!r}")
    return table[key]


def _toml_int(table: dict, key: str, where: str, minimum: int = 0) -> int:
    value = _need(table, key, where)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise InputError(f"{where}: {key} must be an integer >= {minimum}, got {value!r}")
    return value


def _iso_date(value, where: str) -> str:
    try:
        return _dt.date.fromisoformat(str(value)).isoformat()
    except ValueError:
        raise InputError(f"{where}: bad date {value!r}, expected YYYY-MM-DD") from None


def parse_facility(text: str, name: str = "facility.toml") -> tuple[Facility, Rules, Labor]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise InputError(f"{name}: {exc}") from None
    fac = _need(data, "facility", name)
    rules = _need(data, "rules", name)
    labor = _need(data, "labor", name)
    w_fac, w_rules, w_labor = f"{name} [facility]", f"{name} [rules]", f"{name} [labor]"
    facility = Facility(
        name=str(_need(fac, "name", w_fac)),
        date=_iso_date(_need(fac, "date", w_fac), w_fac),
        holidays=tuple(_iso_date(h, w_fac) for h in fac.get("holidays", [])),
    )
    slot = _toml_int(rules, "slot_minutes", w_rules, minimum=1)
    if DAY_MINUTES % slot:
        raise InputError(f"{w_rules}: slot_minutes must divide 1440, got {slot}")
    rule_obj = Rules(
        min_gap_minutes=_toml_int(rules, "min_gap_minutes", w_rules),
        max_concurrent_unloads=_toml_int(rules, "max_concurrent_unloads", w_rules, minimum=1),
        slot_minutes=slot,
        last_start=_time(str(_need(rules, "last_start", w_rules)), w_rules, "last_start"),
        checkin_minutes=_toml_int(rules, "checkin_minutes", w_rules),
        risk_margin_minutes=_toml_int(rules, "risk_margin_minutes", w_rules),
    )
    shifts = []
    for i, raw in enumerate(labor.get("shifts", []), start=1):
        where = f"{name} [[labor.shifts]] #{i}"
        start = _time(str(_need(raw, "start", where)), where, "start")
        end = _time(str(_need(raw, "end", where)), where, "end")
        if end <= start:
            raise InputError(f"{where}: end must be after start")
        shifts.append(
            Shift(str(raw.get("name", f"shift{i}")), start, end, _toml_int(raw, "crews", where))
        )
    labor_obj = Labor(
        pallet_setup_minutes=_toml_int(labor, "pallet_setup_minutes", w_labor),
        minutes_per_pallet=_decimal(_need(labor, "minutes_per_pallet", w_labor), w_labor,
                                    "minutes_per_pallet"),
        floor_setup_minutes=_toml_int(labor, "floor_setup_minutes", w_labor),
        floor_minutes_per_100_cases=_decimal(
            _need(labor, "floor_minutes_per_100_cases", w_labor), w_labor,
            "floor_minutes_per_100_cases",
        ),
        reefer_extra_minutes=_toml_int(labor, "reefer_extra_minutes", w_labor),
        shifts=tuple(shifts),
    )
    return facility, rule_obj, labor_obj


def problem_from_texts(texts: dict[str, str]) -> Problem:
    """Build a Problem from the four input files given as strings keyed by file name."""
    missing = [f for f in INPUT_FILES if f not in texts]
    if missing:
        raise InputError(f"missing input file(s): {', '.join(missing)}")
    facility, rules, labor = parse_facility(texts["facility.toml"])
    docks = parse_docks(texts["docks.csv"])
    carriers = parse_carriers(texts["carriers.csv"])
    requests = parse_requests(texts["requests.csv"], {c.name for c in carriers})
    return Problem(facility, rules, labor, docks, carriers, requests)


def load_problem(directory: str | Path) -> Problem:
    folder = Path(directory)
    if not folder.is_dir():
        raise InputError(f"input directory not found: {folder.name or directory}")
    texts = {}
    for fname in INPUT_FILES:
        path = folder / fname
        if not path.is_file():
            raise InputError(f"missing input file: {fname}")
        texts[fname] = path.read_text(encoding="utf-8-sig")
    return problem_from_texts(texts)
