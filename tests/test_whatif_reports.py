import json
import re
from decimal import Decimal

import pytest
from _builders import door, make_problem, random_problem, req

from deliv_sched.demo import build_problem
from deliv_sched.html_report import render_html
from deliv_sched.loader import InputError
from deliv_sched.reports import (
    door_utilization,
    labor_by_hour,
    overall_utilization,
    render_outputs,
    schedule_csv,
    summary_text,
    to_dict,
    unscheduled_csv,
    utilization_csv,
    whatif_csv,
    whatif_text,
)
from deliv_sched.scheduler import schedule
from deliv_sched.whatif import (
    build_scenarios,
    parse_door_spec,
    run_whatif,
    with_added_door,
    with_extended_hours,
)

DEMO = build_problem()
DEMO_RESULT = schedule(DEMO)
DEMO_OUTCOMES = run_whatif(DEMO, build_scenarios(DEMO), DEMO_RESULT)


def test_parse_door_spec_defaults():
    d = parse_door_spec("", DEMO)
    assert d.door == "NEW1" and d.type == "both" and d.palletized and d.floor_loaded
    assert d.open == min(x.open for x in DEMO.docks)
    assert d.close == max(x.close for x in DEMO.docks)


def test_parse_door_spec_full():
    d = parse_door_spec("door=D09,type=reefer,palletized=yes,floor=no,open=07:00,close=19:00",
                        DEMO)
    assert (d.door, d.type, d.palletized, d.floor_loaded, d.open, d.close) == (
        "D09", "reefer", True, False, 420, 1140)


@pytest.mark.parametrize("spec,match", [
    ("type=frozen", "type must be"),
    ("door=D01", "already exists"),
    ("palletized=no,floor=no", "palletized or floor"),
    ("open=18:00,close=07:00", "close must be after open"),
    ("open=7am", "bad time"),
    ("colour=red", "unknown key"),
    ("justtext", "key=value"),
])
def test_parse_door_spec_errors(spec, match):
    with pytest.raises(InputError, match=match):
        parse_door_spec(spec, DEMO)


def test_with_added_door_keeps_original():
    d = parse_door_spec("", DEMO)
    bigger = with_added_door(DEMO, d)
    assert len(bigger.docks) == len(DEMO.docks) + 1 and len(DEMO.docks) == 8


def test_with_extended_hours():
    p = with_extended_hours(DEMO, 60)
    assert all(a.close == min(1440, b.close + 60) for a, b in zip(p.docks, DEMO.docks,
                                                                  strict=True))
    assert p.rules.last_start == DEMO.rules.last_start + 60
    assert [s.end for s in p.labor.shifts] == [14 * 60, 23 * 60]


def test_extend_hours_caps_at_midnight():
    p = with_extended_hours(DEMO, 600)
    assert max(d.close for d in p.docks) == 1440
    assert p.rules.last_start == 1440


def test_extend_hours_rejects_nonpositive():
    with pytest.raises(InputError):
        with_extended_hours(DEMO, 0)


def test_default_scenarios():
    names = [s.name for s in build_scenarios(DEMO)]
    assert names == ["add_door", "extend_hours"]


def test_only_requested_scenario():
    assert [s.name for s in build_scenarios(DEMO, extend_minutes=30)] == ["extend_hours"]
    assert [s.name for s in build_scenarios(DEMO, add_door="type=dry")] == ["add_door"]


def test_whatif_more_capacity_never_hurts_priority_one():
    base, *rest = DEMO_OUTCOMES
    for o in rest:
        assert o.by_priority[1] >= base.by_priority[1]
        assert o.scheduled >= base.scheduled


def test_whatif_add_door_helps_demo():
    base, add, ext = DEMO_OUTCOMES
    assert add.scheduled > base.scheduled
    assert ext.scheduled > base.scheduled


def test_whatif_text_and_csv():
    text = whatif_text(DEMO_OUTCOMES)
    assert text.splitlines()[0] == "What-if comparison"
    assert "baseline" in text and "add_door" in text and "extend_hours" in text
    rows = whatif_csv(DEMO_OUTCOMES).splitlines()
    assert rows[0].startswith("scenario,description,requests,scheduled")
    assert len(rows) == 4


def test_utilization_rows_and_bounds():
    rows = door_utilization(DEMO_RESULT)
    assert len(rows) == 8 * 17  # 8 doors x hours 05..21
    for r in rows:
        assert 0 <= r["busy_minutes"] <= r["open_minutes"] <= 60
        if r["open_minutes"] == 0:
            assert r["utilization_pct"] is None
    total_busy = sum(r["busy_minutes"] for r in rows)
    assert total_busy == sum(p.end - p.start for p in DEMO_RESULT.placements)


def test_overall_utilization_formula():
    open_total = sum(d.close - d.open for d in DEMO.docks)
    busy = sum(p.end - p.start for p in DEMO_RESULT.placements)
    assert overall_utilization(DEMO_RESULT) == round(100 * busy / open_total, 1)


def test_labor_by_hour_within_capacity():
    for r in labor_by_hour(DEMO_RESULT):
        assert r["crew_minutes_used"] <= r["crew_minutes_available"]
        assert r["peak_concurrent"] <= max(r["limit"], 0) or r["crew_minutes_used"] == 0


def test_schedule_csv_matches_placements():
    lines = schedule_csv(DEMO_RESULT).splitlines()
    assert len(lines) == len(DEMO_RESULT.placements) + 1
    assert lines[0].split(",")[:5] == ["po", "carrier", "door", "start", "end"]


def test_unscheduled_csv():
    lines = unscheduled_csv(DEMO_RESULT).splitlines()
    assert len(lines) == len(DEMO_RESULT.unscheduled) + 1


def test_utilization_csv_header():
    assert utilization_csv(DEMO_RESULT).splitlines()[0] == (
        "door,hour,open_minutes,busy_minutes,utilization_pct")


def test_json_structure():
    data = json.loads(render_outputs(DEMO_RESULT, DEMO_OUTCOMES)["schedule.json"])
    assert set(data) == {"facility", "summary", "appointments", "unscheduled", "conflicts",
                         "door_utilization", "labor_by_hour", "whatif"}
    assert data["summary"]["scheduled"] == len(DEMO_RESULT.placements)
    assert data["conflicts"] == []
    total = sum(Decimal(a["detention_cost"]) for a in data["appointments"])
    assert f"{total:.2f}" == data["summary"]["detention_total"]
    assert all(a["detention_math"].startswith("dwell = ") for a in data["appointments"])


def test_json_without_whatif():
    assert "whatif" not in to_dict(DEMO_RESULT)


def test_summary_text_lines():
    text = summary_text(DEMO_RESULT)
    assert text.startswith("Schedule summary\nFacility: Example Distribution Center (fictional)")
    assert "Conflicts: none" in text
    for m in DEMO_RESULT.unscheduled:
        assert m.po in text and m.reason in text


def test_summary_holiday_flag():
    p = make_problem([door()], [req("A")], holidays=("2026-03-02",))
    text = summary_text(schedule(p))
    assert "HOLIDAY" in text and "Last unload ends: n/a" in text


def test_summary_no_unscheduled():
    text = summary_text(schedule(make_problem([door()], [req("A")])))
    assert "Unscheduled (0):\n  none" in text


HTML = render_html(DEMO_RESULT, DEMO_OUTCOMES)


def test_html_self_contained():
    assert "http://" not in HTML and "https://" not in HTML
    assert "<link" not in HTML and " src=" not in HTML and "@import" not in HTML
    assert "url(" not in HTML


def test_html_has_sections():
    for anchor in ("overview", "timeline", "utilization", "detention", "unscheduled",
                   "conflicts", "whatif", "appointments"):
        assert f'id="{anchor}"' in HTML


def test_html_dark_mode_tokens():
    assert "prefers-color-scheme: dark" in HTML
    assert ':root[data-theme="dark"]' in HTML
    assert ':root:not([data-theme="light"])' in HTML


def test_html_one_bar_per_appointment():
    assert len(re.findall(r'class="g-bar ', HTML)) == len(DEMO_RESULT.placements)


def test_html_escapes_text():
    p = make_problem([door("<D&1>")], [req("<script>x</script>")])
    out = render_html(schedule(p))
    assert "<script>x</script>" not in out
    assert "&lt;script&gt;" in out and "&lt;D&amp;1&gt;" in out


def test_html_without_whatif_has_no_section():
    assert 'id="whatif"' not in render_html(DEMO_RESULT)


def test_html_bar_positions_in_range():
    for left, width in re.findall(r'g-bar[^"]*" style="left:([\d.]+)%;width:([\d.]+)%', HTML):
        assert 0 <= float(left) <= 100 and 0 < float(width) <= 100
        assert float(left) + float(width) <= 100.001


@pytest.mark.parametrize("seed", range(8))
def test_render_random_instances(seed):
    r = schedule(random_problem(seed))
    files = render_outputs(r)
    assert set(files) == {"schedule.csv", "unscheduled.csv", "utilization.csv",
                          "schedule.json", "summary.txt", "report.html"}
    json.loads(files["schedule.json"])
