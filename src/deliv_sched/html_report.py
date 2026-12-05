"""Self-contained HTML report: KPIs, per-door Gantt timeline, utilization, detention, what-if."""

from html import escape
from typing import TYPE_CHECKING

from . import __version__
from .detention import money
from .reports import conflicts, door_utilization, labor_by_hour, overall_utilization
from .scheduler import Result
from .timeutil import fmt_hhmm

if TYPE_CHECKING:  # pragma: no cover
    from .whatif import Outcome

CSS = """
:root{--paint1:#f7e2c8;--paint2:#f2b998;--paint3:#e9d3ec;--paint4:#fbeedd;--base:#f5e6d6;
--ink:#2c211c;--muted:#6f5d53;--glass:rgba(255,250,245,.58);--glass-strong:rgba(255,250,245,.78);
--edge:rgba(255,255,255,.75);--shadow:0 10px 30px rgba(90,55,30,.13);--grid:rgba(70,45,30,.13);
--closed:rgba(70,45,30,.08);--p1:#c4532a;--p2:#2a7f72;--p3:#6366a3;--risk:#b42318;
--heat:196,83,42;--pill:rgba(255,255,255,.55);--pill-on:#2c211c;--pill-on-ink:#fff7ef}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--paint1:#3a2620;
--paint2:#4a2a2f;
--paint3:#2b2540;--paint4:#1f1a1c;--base:#1b1517;--ink:#f4e9df;--muted:#bfae9f;
--glass:rgba(40,30,30,.55);--glass-strong:rgba(48,36,36,.8);--edge:rgba(255,255,255,.12);
--shadow:0 10px 30px rgba(0,0,0,.35);--grid:rgba(255,240,225,.12);--closed:rgba(255,240,225,.06);
--p1:#e0703f;--p2:#3fa594;--p3:#8a8dd0;--risk:#ff6b5e;--heat:224,112,63;
--pill:rgba(255,255,255,.08);--pill-on:#f4e9df;--pill-on-ink:#1b1517}}
:root[data-theme="dark"]{--paint1:#3a2620;--paint2:#4a2a2f;--paint3:#2b2540;--paint4:#1f1a1c;
--base:#1b1517;--ink:#f4e9df;--muted:#bfae9f;--glass:rgba(40,30,30,.55);
--glass-strong:rgba(48,36,36,.8);--edge:rgba(255,255,255,.12);--shadow:0 10px 30px rgba(0,0,0,.35);
--grid:rgba(255,240,225,.12);--closed:rgba(255,240,225,.06);--p1:#e0703f;--p2:#3fa594;
--p3:#8a8dd0;--risk:#ff6b5e;--heat:224,112,63;--pill:rgba(255,255,255,.08);--pill-on:#f4e9df;
--pill-on-ink:#1b1517}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;color:var(--ink);background-color:var(--base);
font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;min-height:100vh;
background-image:radial-gradient(60vw 50vh at 8% 0%,var(--paint2),transparent 70%),
radial-gradient(55vw 55vh at 100% 10%,var(--paint3),transparent 70%),
radial-gradient(70vw 60vh at 40% 100%,var(--paint1),transparent 70%),
linear-gradient(160deg,var(--paint4),var(--base));background-attachment:fixed}
.wrap{max-width:1180px;margin:0 auto;padding:16px}
.glass{background:var(--glass);border:1px solid var(--edge);border-radius:20px;
box-shadow:var(--shadow);backdrop-filter:blur(18px) saturate(140%);
-webkit-backdrop-filter:blur(18px) saturate(140%)}
header.glass{padding:18px 22px;display:flex;flex-wrap:wrap;gap:12px;align-items:center;
justify-content:space-between}
h1{margin:0;font-size:1.5rem;letter-spacing:-.01em}
h2{margin:0 0 10px;font-size:1.15rem}
.sub{color:var(--muted);font-size:.92rem}
nav.pills{position:sticky;top:10px;z-index:5;margin:14px 0;padding:6px;display:flex;
flex-wrap:wrap;gap:6px;border-radius:999px}
nav.pills a{color:var(--ink);text-decoration:none;padding:6px 14px;border-radius:999px;
background:var(--pill);font-size:.9rem}
nav.pills a:hover,nav.pills a:focus{background:var(--pill-on);color:var(--pill-on-ink)}
button.theme{border:1px solid var(--edge);background:var(--pill);color:var(--ink);
border-radius:999px;padding:6px 14px;font:inherit;cursor:pointer}
section.glass{padding:18px 20px;margin:16px 0;scroll-margin-top:70px}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:12px}
.kpi{background:var(--glass-strong);border:1px solid var(--edge);border-radius:16px;
padding:12px 14px}
.kpi b{display:block;font-size:1.5rem;line-height:1.2}
.kpi span{color:var(--muted);font-size:.85rem}
.legend{display:flex;flex-wrap:wrap;gap:14px;margin:0 0 10px;font-size:.85rem;color:var(--muted)}
.sw{display:inline-block;width:14px;height:14px;border-radius:4px;vertical-align:-2px;margin-right:5px}
.scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
.gantt{min-width:760px}
.g-row{display:grid;grid-template-columns:118px 1fr;align-items:center;min-height:38px}
.g-label{font-weight:600;font-size:.9rem;padding-right:8px}
.g-label small{display:block;font-weight:400;color:var(--muted);font-size:.75rem}
.g-track{position:relative;height:30px;border-radius:9px;background-color:var(--glass-strong);
background-image:linear-gradient(to right,var(--grid) 1px,transparent 1px);
background-size:calc(100% / var(--hours)) 100%;border:1px solid var(--edge)}
.g-closed{position:absolute;top:0;bottom:0;background:repeating-linear-gradient(135deg,
var(--closed) 0 6px,transparent 6px 12px)}
.g-bar{position:absolute;top:3px;bottom:3px;border-radius:7px;color:#fff;font-size:11px;
line-height:22px;padding:0 5px;overflow:hidden;white-space:nowrap;text-overflow:clip;
box-shadow:0 1px 3px rgba(0,0,0,.2)}
.g-bar.p1{background:var(--p1)}.g-bar.p2{background:var(--p2)}.g-bar.p3{background:var(--p3)}
.g-bar.r-likely{outline:2px solid var(--risk);outline-offset:1px}
.g-bar.r-at_risk{outline:2px dashed var(--risk);outline-offset:1px}
.g-axis{position:relative;height:20px;font-size:.75rem;color:var(--muted)}
.g-axis span{position:absolute;transform:translateX(-50%)}
.g-axis span:first-child{transform:none}
table{border-collapse:collapse;width:100%;font-size:.88rem}
th,td{padding:6px 8px;text-align:left;border-bottom:1px solid var(--grid);vertical-align:top}
th{color:var(--muted);font-weight:600;white-space:nowrap}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums}
td:first-child{white-space:nowrap}
.heat td{text-align:center;font-variant-numeric:tabular-nums;font-size:.78rem;padding:5px 4px;
border:1px solid var(--grid)}
.heat td.na{color:var(--muted);background:var(--closed)}
.heat td.hot{color:#fff}
.badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:.78rem;
background:var(--pill);border:1px solid var(--edge);white-space:nowrap}
.badge.r-likely{background:var(--risk);color:#fff;border-color:transparent}
.badge.r-at_risk{color:var(--risk);border-color:var(--risk)}
.math{font-family:ui-monospace,Consolas,monospace;font-size:.78rem;color:var(--muted)}
.allclear{color:var(--p2);font-weight:600}
:root[data-focus] section.glass:not(.focus){display:none}
footer{color:var(--muted);font-size:.82rem;text-align:center;padding:10px 0 30px}
@media (max-width:640px){.wrap{padding:10px 16px}h1{font-size:1.25rem}
section.glass{padding:14px}.kpi b{font-size:1.25rem}}
"""

HEAD_JS = """(function(){var r=document.documentElement,t=null;
try{t=localStorage.getItem("deliv-sched-theme")}catch(e){}
var h=location.hash.slice(1).split("-");
if(h.indexOf("dark")>=0)t="dark";if(h.indexOf("light")>=0)t="light";
if(t)r.setAttribute("data-theme",t);})();"""

BODY_JS = """(function(){var r=document.documentElement,b=document.getElementById("theme");
b.addEventListener("click",function(){var cur=r.getAttribute("data-theme")||
(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");
var nx=cur==="dark"?"light":"dark";r.setAttribute("data-theme",nx);
try{localStorage.setItem("deliv-sched-theme",nx)}catch(e){}});
var h=location.hash.slice(1).split("-");for(var i=0;i<h.length;i++){
if(h[i]==="dark"||h[i]==="light")continue;var el=document.getElementById(h[i]);
if(el&&el.tagName==="SECTION"&&h.length>1){r.setAttribute("data-focus",h[i]);el.classList.add("focus");break;}}})();"""


def _e(value) -> str:
    return escape(str(value), quote=True)


def _pct(x: float) -> str:
    return f"{x:.3f}%"


def _kpis(result: Result) -> str:
    risks = result.risk_counts()
    total = len(result.problem.requests)
    tiles = [
        (f"{len(result.placements)}/{total}", "requests scheduled"),
    ]
    asked = result.requested_by_priority
    for lvl, got in result.scheduled_by_priority.items():
        tiles.append((f"{got}/{asked[lvl]}", f"priority {lvl} scheduled"))
    tiles += [
        (money(result.detention_total), "expected detention"),
        (str(risks["likely"]), f"likely detention, {risks['at_risk']} at risk"),
        (fmt_hhmm(result.makespan) if result.placements else "n/a", "last unload ends"),
        (f"{overall_utilization(result)}%", "door utilization, open hours"),
    ]
    cells = "".join(f'<div class="kpi"><b>{_e(v)}</b><span>{_e(k)}</span></div>' for v, k in tiles)
    return f'<div class="kpis">{cells}</div>'


def _timeline(result: Result) -> str:
    problem = result.problem
    t0 = min(d.open for d in problem.docks) // 60 * 60
    t1 = -(-max(d.close for d in problem.docks) // 60) * 60
    span = t1 - t0
    hours = span // 60

    def pos(x: int) -> float:
        return 100 * (x - t0) / span

    reqs = problem.request_map
    rows = []
    axis = "".join(
        f'<span style="left:{_pct(pos(t0 + 60 * h))}">{fmt_hhmm(t0 + 60 * h)[:2]}</span>'
        for h in range(hours)
    )
    rows.append(f'<div class="g-row"><div class="g-label">Hour</div>'
                f'<div class="g-axis">{axis}</div></div>')
    for door in problem.docks:
        loads = "/".join(x for x, ok in (("pallet", door.palletized),
                                         ("floor", door.floor_loaded)) if ok)
        parts = []
        if door.open > t0:
            parts.append(f'<div class="g-closed" style="left:0%;width:{_pct(pos(door.open))}">'
                         f'</div>')
        if door.close < t1:
            parts.append(f'<div class="g-closed" style="left:{_pct(pos(door.close))};'
                         f'width:{_pct(100 - pos(door.close))}"></div>')
        for p in (x for x in result.placements if x.door == door.door):
            r = reqs[p.po]
            d = p.detention
            tip = (f"{p.po} | {p.carrier} | P{p.priority} | {fmt_hhmm(p.start)}-"
                   f"{fmt_hhmm(p.end)} | {r.temperature} {r.load_type} | wait {d.wait} min | "
                   f"detention {d.risk} {money(d.cost)}")
            parts.append(
                f'<div class="g-bar p{min(p.priority, 3)} r-{d.risk}" '
                f'style="left:{_pct(pos(p.start))};width:{_pct(pos(p.end) - pos(p.start))}" '
                f'title="{_e(tip)}">{_e(p.po)}</div>')
        rows.append(
            f'<div class="g-row"><div class="g-label">{_e(door.door)}'
            f'<small>{_e(door.type)}, {loads}</small></div>'
            f'<div class="g-track" style="--hours:{hours}">{"".join(parts)}</div></div>')
    legend = (
        '<div class="legend"><span><i class="sw" style="background:var(--p1)"></i>priority 1</span>'
        '<span><i class="sw" style="background:var(--p2)"></i>priority 2</span>'
        '<span><i class="sw" style="background:var(--p3)"></i>priority 3+</span>'
        '<span><i class="sw" style="outline:2px solid var(--risk)"></i>detention likely</span>'
        '<span><i class="sw" style="outline:2px dashed var(--risk)"></i>detention at risk</span>'
        '<span><i class="sw" style="background:repeating-linear-gradient(135deg,var(--grid) 0 3px,'
        'transparent 3px 6px)"></i>door closed</span></div>'
    )
    return f'{legend}<div class="scroll"><div class="gantt">{"".join(rows)}</div></div>'


def _utilization(result: Result) -> str:
    util = door_utilization(result)
    hours = list(dict.fromkeys(r["hour"] for r in util))
    head = "".join(f"<th>{h[:2]}</th>" for h in hours)
    body = []
    for door in result.problem.docks:
        cells = []
        for r in (x for x in util if x["door"] == door.door):
            pct = r["utilization_pct"]
            if pct is None:
                cells.append('<td class="na">-</td>')
                continue
            alpha = round(0.08 + 0.8 * pct / 100, 3)
            hot = " hot" if pct >= 55 else ""
            cells.append(f'<td class="{hot.strip()}" style="background:rgba(var(--heat),{alpha})"'
                         f' title="{_e(door.door)} {r["hour"]}: {r["busy_minutes"]} of '
                         f'{r["open_minutes"]} min">{pct:.0f}</td>')
        body.append(f"<tr><th>{_e(door.door)}</th>{''.join(cells)}</tr>")
    labor = []
    for r in labor_by_hour(result):
        avail = r["crew_minutes_available"]
        if avail == 0:
            labor.append('<td class="na">-</td>')
            continue
        pct = 100 * r["crew_minutes_used"] / avail
        alpha = round(0.08 + 0.8 * pct / 100, 3)
        hot = "hot" if pct >= 55 else ""
        labor.append(f'<td class="{hot}" style="background:rgba(var(--heat),{alpha})" '
                     f'title="peak {r["peak_concurrent"]} of {r["limit"]} concurrent">'
                     f'{pct:.0f}</td>')
    body.append(f"<tr><th>Crews</th>{''.join(labor)}</tr>")
    return (
        '<p class="sub">Percent of each open hour a door is busy unloading. The Crews row is '
        'crew-minutes used over crew-minutes available (min of the concurrency rule and crews '
        'on shift).</p>'
        f'<div class="scroll"><table class="heat"><thead><tr><th>Door</th>{head}</tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table></div>'
    )


def _detention(result: Result) -> str:
    flagged = sorted((p for p in result.placements if p.detention.risk != "ok"),
                     key=lambda p: (-p.detention.cents, -p.detention.dwell, p.po))
    if not flagged:
        return '<p class="allclear">No appointment is at risk of detention.</p>'
    rows = []
    for p in flagged:
        d = p.detention
        rows.append(
            f"<tr><td>{_e(p.po)}</td><td>{_e(p.carrier)}</td><td>{_e(p.door)}</td>"
            f'<td>{fmt_hhmm(p.start)}</td><td class="num">{d.wait}</td>'
            f'<td class="num">{d.dwell}</td><td class="num">{d.free_time}</td>'
            f'<td class="num">{money(d.cost)}</td>'
            f'<td><span class="badge r-{d.risk}">{d.risk.replace("_", " ")}</span></td>'
            f'<td class="math">{_e(d.math())}</td></tr>')
    return (
        '<p class="sub">Driver assumed to check in at the opening of the requested window. '
        f'Check-in allowance {result.problem.rules.checkin_minutes} min; "at risk" means dwell '
        f'within {result.problem.rules.risk_margin_minutes} min of the free time.</p>'
        '<div class="scroll"><table><thead><tr><th>PO</th><th>Carrier</th><th>Door</th>'
        '<th>Start</th><th class="num">Wait</th><th class="num">Dwell</th>'
        '<th class="num">Free</th><th class="num">Expected $</th><th>Risk</th><th>Math</th>'
        f'</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    )


def _unscheduled(result: Result) -> str:
    if not result.unscheduled:
        return '<p class="allclear">Every request is on the schedule.</p>'
    rows = "".join(
        f"<tr><td>{_e(m.po)}</td><td>{_e(m.carrier)}</td><td>P{m.priority}</td>"
        f'<td><span class="badge">{_e(m.reason)}</span></td><td>{_e(m.detail)}</td></tr>'
        for m in result.unscheduled)
    return ('<div class="scroll"><table><thead><tr><th>PO</th><th>Carrier</th><th>Priority</th>'
            f'<th>Reason</th><th>Detail</th></tr></thead><tbody>{rows}</tbody></table></div>')


def _conflicts(result: Result) -> str:
    found = conflicts(result)
    if not found:
        return ('<p class="allclear">No conflicts. The schedule passes every rule check '
                '(door type, hours, cutoff, gaps, overlaps, labor cap).</p>')
    rows = "".join(f"<tr><td>{_e(v.code)}</td><td>{_e(v.po)}</td><td>{_e(v.door)}</td>"
                   f"<td>{_e(v.detail)}</td></tr>" for v in found)
    return ('<div class="scroll"><table><thead><tr><th>Code</th><th>PO</th><th>Door</th>'
            f'<th>Detail</th></tr></thead><tbody>{rows}</tbody></table></div>')


def _whatif(outcomes: list["Outcome"]) -> str:
    base = outcomes[0]
    levels = sorted({lvl for o in outcomes for lvl in o.by_priority})
    head = "".join(f'<th class="num">P{lvl}</th>' for lvl in levels)
    rows = []
    for o in outcomes:
        delta = o.scheduled - base.scheduled
        sign = f" ({delta:+d})" if o is not base else ""
        cells = "".join(f'<td class="num">{o.by_priority.get(lvl, 0)}</td>' for lvl in levels)
        rows.append(
            f"<tr><td><b>{_e(o.name)}</b><br><span class=\"sub\">{_e(o.description)}</span></td>"
            f'<td class="num">{o.scheduled}/{o.requests}{sign}</td>{cells}'
            f'<td class="num">{money(o.detention_total)}</td>'
            f'<td class="num">{o.likely_detention}</td>'
            f'<td class="num">{fmt_hhmm(o.makespan) if o.makespan else "n/a"}</td>'
            f'<td class="num">{o.utilization_pct}%</td></tr>')
    return ('<div class="scroll"><table><thead><tr><th>Scenario</th><th class="num">Scheduled'
            f'</th>{head}<th class="num">Detention</th><th class="num">Likely</th>'
            '<th class="num">Last end</th><th class="num">Util</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def _appointments(result: Result) -> str:
    reqs = result.problem.request_map
    rows = "".join(
        f"<tr><td>{_e(p.po)}</td><td>{_e(p.carrier)}</td><td>{_e(p.door)}</td>"
        f"<td>{fmt_hhmm(p.start)}-{fmt_hhmm(p.end)}</td><td>P{p.priority}</td>"
        f"<td>{_e(reqs[p.po].temperature)} {_e(reqs[p.po].load_type)}</td>"
        f'<td class="num">{p.unload_minutes}</td><td class="num">{p.detention.wait}</td>'
        f'<td><span class="badge r-{p.detention.risk}">'
        f'{p.detention.risk.replace("_", " ")}</span></td></tr>'
        for p in result.placements)
    return ('<div class="scroll"><table><thead><tr><th>PO</th><th>Carrier</th><th>Door</th>'
            '<th>Time</th><th>Priority</th><th>Load</th><th class="num">Unload min</th>'
            '<th class="num">Wait min</th><th>Detention</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>')


def render_html(result: Result, outcomes: list["Outcome"] | None = None) -> str:
    fac = result.problem.facility
    nav = [("overview", "Overview"), ("timeline", "Timeline"), ("utilization", "Utilization"),
           ("detention", "Detention"), ("unscheduled", "Unscheduled"),
           ("conflicts", "Conflicts")]
    if outcomes:
        nav.append(("whatif", "What-if"))
    nav.append(("appointments", "Appointments"))
    pills = "".join(f'<a href="#{k}">{v}</a>' for k, v in nav)
    sections = [
        ("overview", "Overview", _kpis(result)),
        ("timeline", "Door timeline", _timeline(result)),
        ("utilization", "Utilization by hour", _utilization(result)),
        ("detention", "Detention risk", _detention(result)),
        ("unscheduled", f"Unscheduled requests ({len(result.unscheduled)})",
         _unscheduled(result)),
        ("conflicts", "Conflicts", _conflicts(result)),
    ]
    if outcomes:
        sections.append(("whatif", "What-if comparison", _whatif(outcomes)))
    sections.append(("appointments", f"Appointments ({len(result.placements)})",
                     _appointments(result)))
    body = "".join(f'<section class="glass" id="{k}"><h2>{_e(t)}</h2>{html}</section>'
                   for k, t, html in sections)
    holiday = " (facility holiday)" if fac.is_holiday else ""
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Dock Schedule Report</title><style>{CSS}</style><script>{HEAD_JS}</script>"
        "</head><body><div class=\"wrap\">"
        '<header class="glass"><div><h1>Dock schedule</h1>'
        f'<div class="sub">{_e(fac.name)} | {_e(fac.date)} ({_e(fac.weekday)}){holiday}</div>'
        '</div><button class="theme" id="theme" type="button">Toggle theme</button></header>'
        f'<nav class="pills glass">{pills}</nav>{body}'
        f"<footer>Generated by deliv-sched {__version__}. Synthetic planning model, not "
        "operational advice.</footer></div>"
        f"<script>{BODY_JS}</script></body></html>\n"
    )
