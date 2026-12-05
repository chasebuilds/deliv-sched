"""Text, CSV and JSON reports, plus door and labor utilization."""

import csv
import io
import json
from pathlib import Path
from typing import TYPE_CHECKING

from .checker import Violation, check_schedule
from .detention import money
from .scheduler import Result
from .timeutil import fmt_hhmm
from .unload import explain_unload

if TYPE_CHECKING:  # pragma: no cover
    from .whatif import Outcome


def _overlap(a0: int, a1: int, b0: int, b1: int) -> int:
    return max(0, min(a1, b1) - max(a0, b0))


def hour_range(result: Result) -> range:
    docks = result.problem.docks
    first = min(d.open for d in docks) // 60
    last = -(-max(d.close for d in docks) // 60)
    return range(first, last)


def door_utilization(result: Result) -> list[dict]:
    rows = []
    for door in result.problem.docks:
        mine = [p for p in result.placements if p.door == door.door]
        for hour in hour_range(result):
            h0, h1 = hour * 60, hour * 60 + 60
            open_min = _overlap(h0, h1, door.open, door.close)
            busy = sum(_overlap(h0, h1, p.start, p.end) for p in mine)
            pct = round(100 * busy / open_min, 1) if open_min else None
            rows.append({"door": door.door, "hour": fmt_hhmm(h0), "open_minutes": open_min,
                         "busy_minutes": busy, "utilization_pct": pct})
    return rows


def overall_utilization(result: Result) -> float:
    open_total = sum(d.close - d.open for d in result.problem.docks)
    busy = sum(p.end - p.start for p in result.placements)
    return round(100 * busy / open_total, 1) if open_total else 0.0


def labor_by_hour(result: Result) -> list[dict]:
    cap = result.problem.capacity
    load = [0] * len(cap)
    for p in result.placements:
        for m in range(p.start, p.end):
            load[m] += 1
    rows = []
    for hour in hour_range(result):
        h0 = hour * 60
        available = sum(cap[h0:h0 + 60])
        used = sum(load[h0:h0 + 60])
        rows.append({"hour": fmt_hhmm(h0), "crew_minutes_available": available,
                     "crew_minutes_used": used, "peak_concurrent": max(load[h0:h0 + 60]),
                     "limit": min(cap[h0:h0 + 60])})
    return rows


def conflicts(result: Result) -> list[Violation]:
    rows = [(i, {"po": p.po, "door": p.door, "start": fmt_hhmm(p.start), "end": fmt_hhmm(p.end)})
            for i, p in enumerate(result.placements, start=2)]
    return check_schedule(result.problem, rows)


def summary_text(result: Result) -> str:
    problem = result.problem
    fac = problem.facility
    risks = result.risk_counts()
    lines = [
        "Schedule summary",
        f"Facility: {fac.name}",
        f"Date: {fac.date} ({fac.weekday})" + (" HOLIDAY" if fac.is_holiday else ""),
        f"Requests: {len(problem.requests)}, scheduled: {len(result.placements)}, "
        f"unscheduled: {len(result.unscheduled)}",
    ]
    asked = result.requested_by_priority
    for lvl, got in result.scheduled_by_priority.items():
        lines.append(f"  priority {lvl}: {got} of {asked[lvl]} scheduled")
    lines += [
        f"Expected detention: {money(result.detention_total)} on {risks['likely']} load(s) "
        f"likely; {risks['at_risk']} more at risk",
        f"Last unload ends: {fmt_hhmm(result.makespan) if result.placements else 'n/a'}",
        f"Door utilization during open hours: {overall_utilization(result)}%",
        "Local search moves: " + ", ".join(f"{k} {v}" for k, v in result.moves.items()),
        "",
        f"Unscheduled ({len(result.unscheduled)}):",
    ]
    if not result.unscheduled:
        lines.append("  none")
    width = max((len(m.po) for m in result.unscheduled), default=0)
    for m in result.unscheduled:
        lines.append(f"  {m.po:<{width}}  P{m.priority}  {m.reason:<18}  {m.detail}")
    found = conflicts(result)
    lines.append("")
    lines.append("Conflicts: none" if not found else f"Conflicts ({len(found)}):")
    for v in found:
        lines.append(f"  {v.code}  {v.po}  {v.door}  {v.detail}")
    return "\n".join(lines) + "\n"


def whatif_text(outcomes: list["Outcome"]) -> str:
    levels = sorted({lvl for o in outcomes for lvl in o.by_priority})
    head = ["scenario", "scheduled", *[f"P{lvl}" for lvl in levels], "detention",
            "likely", "last end", "util %"]
    body = []
    for o in outcomes:
        body.append([o.name, f"{o.scheduled}/{o.requests}",
                     *[str(o.by_priority.get(lvl, 0)) for lvl in levels],
                     money(o.detention_total), str(o.likely_detention),
                     fmt_hhmm(o.makespan) if o.makespan else "n/a", f"{o.utilization_pct}"])
    widths = [max(len(r[i]) for r in [head, *body]) for i in range(len(head))]
    lines = ["What-if comparison"]
    for row in [head, *body]:
        lines.append("  ".join(cell.ljust(w) for cell, w in zip(row, widths, strict=True)).rstrip())
    lines.append("")
    for o in outcomes:
        lines.append(f"  {o.name}: {o.description}")
    return "\n".join(lines) + "\n"


def _csv(header: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue()


SCHEDULE_HEADER = [
    "po", "carrier", "door", "start", "end", "unload_minutes", "priority", "load_type",
    "reefer", "wait_minutes", "dwell_minutes", "detention_minutes", "detention_cost", "risk",
]


def schedule_csv(result: Result) -> str:
    reqs = result.problem.request_map
    rows = []
    for p in result.placements:
        r, d = reqs[p.po], p.detention
        rows.append([p.po, p.carrier, p.door, fmt_hhmm(p.start), fmt_hhmm(p.end),
                     p.unload_minutes, p.priority, r.load_type, "yes" if r.reefer else "no",
                     d.wait, d.dwell, d.over, f"{d.cost:.2f}", d.risk])
    return _csv(SCHEDULE_HEADER, rows)


def unscheduled_csv(result: Result) -> str:
    return _csv(["po", "carrier", "priority", "reason", "detail"],
                [[m.po, m.carrier, m.priority, m.reason, m.detail] for m in result.unscheduled])


def utilization_csv(result: Result) -> str:
    rows = [[r["door"], r["hour"], r["open_minutes"], r["busy_minutes"],
             "" if r["utilization_pct"] is None else r["utilization_pct"]]
            for r in door_utilization(result)]
    return _csv(["door", "hour", "open_minutes", "busy_minutes", "utilization_pct"], rows)


def whatif_csv(outcomes: list["Outcome"]) -> str:
    levels = sorted({lvl for o in outcomes for lvl in o.by_priority})
    header = ["scenario", "description", "requests", "scheduled", "unscheduled",
              *[f"scheduled_p{lvl}" for lvl in levels], "detention_total",
              "likely_detention", "last_end", "utilization_pct"]
    rows = [[o.name, o.description, o.requests, o.scheduled, o.unscheduled,
             *[o.by_priority.get(lvl, 0) for lvl in levels], f"{o.detention_total:.2f}",
             o.likely_detention, fmt_hhmm(o.makespan), o.utilization_pct] for o in outcomes]
    return _csv(header, rows)


def outcome_dict(o: "Outcome") -> dict:
    return {"scenario": o.name, "description": o.description, "requests": o.requests,
            "scheduled": o.scheduled, "unscheduled": o.unscheduled,
            "scheduled_by_priority": {str(k): v for k, v in o.by_priority.items()},
            "detention_total": f"{o.detention_total:.2f}",
            "likely_detention": o.likely_detention, "last_end": fmt_hhmm(o.makespan),
            "utilization_pct": o.utilization_pct}


def to_dict(result: Result, outcomes: list["Outcome"] | None = None) -> dict:
    problem = result.problem
    reqs = problem.request_map
    fac = problem.facility
    data = {
        "facility": {"name": fac.name, "date": fac.date, "holiday": fac.is_holiday},
        "summary": {
            "requests": len(problem.requests),
            "scheduled": len(result.placements),
            "unscheduled": len(result.unscheduled),
            "scheduled_by_priority": {str(k): v for k, v in result.scheduled_by_priority.items()},
            "requested_by_priority": {str(k): v for k, v in result.requested_by_priority.items()},
            "detention_total": f"{result.detention_total:.2f}",
            "risk_counts": result.risk_counts(),
            "last_end": fmt_hhmm(result.makespan),
            "door_utilization_pct": overall_utilization(result),
            "local_search_moves": result.moves,
            "objective": list(result.objective),
        },
        "appointments": [
            {"po": p.po, "carrier": p.carrier, "door": p.door, "start": fmt_hhmm(p.start),
             "end": fmt_hhmm(p.end), "unload_minutes": p.unload_minutes,
             "priority": p.priority, "unload_math": explain_unload(reqs[p.po], problem.labor),
             "wait_minutes": p.detention.wait, "dwell_minutes": p.detention.dwell,
             "detention_minutes": p.detention.over,
             "detention_cost": f"{p.detention.cost:.2f}", "risk": p.detention.risk,
             "detention_math": p.detention.math()}
            for p in result.placements
        ],
        "unscheduled": [
            {"po": m.po, "carrier": m.carrier, "priority": m.priority, "reason": m.reason,
             "detail": m.detail} for m in result.unscheduled
        ],
        "conflicts": [v.__dict__ for v in conflicts(result)],
        "door_utilization": door_utilization(result),
        "labor_by_hour": labor_by_hour(result),
    }
    if outcomes is not None:
        data["whatif"] = [outcome_dict(o) for o in outcomes]
    return data


def to_json(result: Result, outcomes: list["Outcome"] | None = None) -> str:
    return json.dumps(to_dict(result, outcomes), indent=2) + "\n"


def render_outputs(result: Result, outcomes: list["Outcome"] | None = None) -> dict[str, str]:
    """Every report as text, keyed by file name."""
    from .html_report import render_html

    files = {
        "schedule.csv": schedule_csv(result),
        "unscheduled.csv": unscheduled_csv(result),
        "utilization.csv": utilization_csv(result),
        "schedule.json": to_json(result, outcomes),
        "summary.txt": summary_text(result),
        "report.html": render_html(result, outcomes),
    }
    if outcomes is not None:
        files["whatif.csv"] = whatif_csv(outcomes)
        files["whatif.txt"] = whatif_text(outcomes)
    return files


def write_outputs(
    result: Result, out_dir: str | Path, outcomes: list["Outcome"] | None = None
) -> list[str]:
    """Write every report into ``out_dir``. Returns the file names written."""
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    files = render_outputs(result, outcomes)
    for name, text in files.items():
        with open(folder / name, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    return sorted(files)
