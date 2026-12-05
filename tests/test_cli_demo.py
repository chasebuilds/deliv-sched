import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from deliv_sched import __version__
from deliv_sched.cli import main
from deliv_sched.demo import demo_outputs, generate_inputs, generate_requests, write_inputs

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples" / "demo"


@pytest.fixture()
def inputs(tmp_path):
    write_inputs(tmp_path / "in")
    return tmp_path / "in"


def test_schedule_prints_summary(inputs, capsys):
    assert main(["schedule", "--input", str(inputs)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Schedule summary")
    assert out == (EXAMPLES / "summary.txt").read_text(encoding="utf-8")


def test_schedule_writes_outputs(inputs, tmp_path, capsys):
    out_dir = tmp_path / "out"
    assert main(["schedule", "-i", str(inputs), "-o", str(out_dir)]) == 0
    names = sorted(p.name for p in out_dir.iterdir())
    assert names == ["report.html", "schedule.csv", "schedule.json", "summary.txt",
                     "unscheduled.csv", "utilization.csv"]
    assert (out_dir / "schedule.csv").read_bytes().count(b"\r") == 0


def test_schedule_json(inputs, capsys):
    assert main(["schedule", "-i", str(inputs), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["requests"] == 60


def test_schedule_greedy_only(inputs, capsys):
    assert main(["schedule", "-i", str(inputs), "--no-local-search"]) == 0
    assert "insert 0, bump 0, shift 0, swap 0" in capsys.readouterr().out


def test_check_clean_on_engine_output(inputs, tmp_path, capsys):
    out_dir = tmp_path / "out"
    main(["schedule", "-i", str(inputs), "-o", str(out_dir)])
    capsys.readouterr()
    code = main(["check", "-i", str(inputs), "-s", str(out_dir / "schedule.csv")])
    out = capsys.readouterr().out
    assert code == 0
    assert "0 violation(s)" in out


def test_check_finds_violations(inputs, tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("po,door,start,end\nPO-48101,D05,05:00,05:10\nPO-48101,D01,06:00,07:00\n"
                   "PO-99999,D01,06:00,07:00\n", encoding="utf-8")
    code = main(["check", "-i", str(inputs), "-s", str(bad)])
    out = capsys.readouterr().out
    assert code == 1
    for c in ("load_type_mismatch", "outside_door_hours", "duplicate_po", "unknown_po"):
        assert c in out


def test_check_json(inputs, tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("po,door,start,end\nPO-48101,D01,06:07,06:10\n", encoding="utf-8")
    assert main(["check", "-i", str(inputs), "-s", str(bad), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["rows"] == 1
    assert {"off_grid", "duration_short"} <= {v["code"] for v in data["violations"]}


def test_check_missing_file(inputs, tmp_path, capsys):
    assert main(["check", "-i", str(inputs), "-s", str(tmp_path / "none.csv")]) == 2
    assert "not found" in capsys.readouterr().err


def test_check_bad_header(inputs, tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("po,door\nA,B\n", encoding="utf-8")
    assert main(["check", "-i", str(inputs), "-s", str(bad)]) == 2
    assert "missing column" in capsys.readouterr().err


def test_whatif_default(inputs, capsys):
    assert main(["whatif", "-i", str(inputs)]) == 0
    assert capsys.readouterr().out == (EXAMPLES / "whatif.txt").read_text(encoding="utf-8")


def test_whatif_custom_json(inputs, capsys):
    assert main(["whatif", "-i", str(inputs), "--extend-hours", "60", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [d["scenario"] for d in data] == ["baseline", "extend_hours"]


def test_whatif_writes(inputs, tmp_path, capsys):
    out_dir = tmp_path / "w"
    assert main(["whatif", "-i", str(inputs), "--add-door", "type=dry,floor=yes", "-o",
                 str(out_dir)]) == 0
    assert (out_dir / "whatif.csv").is_file() and (out_dir / "whatif.txt").is_file()


def test_whatif_bad_spec(inputs, capsys):
    assert main(["whatif", "-i", str(inputs), "--add-door", "type=frozen"]) == 2
    assert "type must be" in capsys.readouterr().err


def test_missing_input_dir(tmp_path, capsys):
    assert main(["schedule", "-i", str(tmp_path / "nope")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("deliv-sched: error:")


def test_bad_input_reports_line(inputs, capsys):
    p = inputs / "requests.csv"
    p.write_text(p.read_text(encoding="utf-8").replace(",palletized,", ",boxed,", 1),
                 encoding="utf-8")
    assert main(["schedule", "-i", str(inputs)]) == 2
    assert "requests.csv:2" in capsys.readouterr().err


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_no_command(capsys):
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


def test_demo_writes_everything(tmp_path, capsys):
    out = tmp_path / "demo"
    assert main(["demo", "--out", str(out)]) == 0
    expected = demo_outputs()
    for rel, text in expected.items():
        assert (out / rel).read_text(encoding="utf-8") == text, rel


def test_module_entry_point(tmp_path):
    env_path = str(ROOT / "src")
    proc = subprocess.run(
        [sys.executable, "-m", "deliv_sched", "demo", "--out", str(tmp_path / "d")],
        capture_output=True, text=True, env={**os.environ, "PYTHONPATH": env_path}, check=False)
    assert proc.returncode == 0, proc.stderr
    assert "Schedule summary" in proc.stdout


# ---- demo determinism and committed examples ----

def test_generator_deterministic():
    assert generate_inputs() == generate_inputs()
    assert generate_requests(7) == generate_requests(7)
    assert generate_requests(7) != generate_requests(8)


def test_generator_size_and_names():
    texts = generate_inputs()
    assert texts["requests.csv"].count("\n") == 61
    assert texts["docks.csv"].count("\n") == 9
    assert "Example Distribution Center (fictional)" in texts["facility.toml"]


@pytest.mark.parametrize("rel", sorted(k for k in demo_outputs() if k != "report.html"))
def test_examples_match_generator(rel):
    committed = (EXAMPLES / rel).read_text(encoding="utf-8")
    assert committed == demo_outputs()[rel], f"regenerate with scripts/regen_examples.py: {rel}"


def test_docs_report_matches_generator():
    committed = (ROOT / "docs" / "example-report.html").read_text(encoding="utf-8")
    assert committed == demo_outputs()["report.html"]


def test_no_extra_example_files():
    on_disk = sorted(p.relative_to(EXAMPLES).as_posix() for p in EXAMPLES.rglob("*")
                     if p.is_file())
    assert on_disk == sorted(k for k in demo_outputs() if k != "report.html")


def test_demo_shows_every_reason():
    from deliv_sched.demo import build_problem
    from deliv_sched.scheduler import schedule
    reasons = {m.reason for m in schedule(build_problem()).unscheduled}
    assert reasons == {"no_compatible_door", "window_too_short", "outside_hours",
                       "after_cutoff", "no_labor_shift", "labor_cap", "doors_full"}


def test_screenshots_present():
    for name in ("overview-light.png", "timeline-dark.png"):
        data = (ROOT / "docs" / name).read_bytes()
        assert data[:8] == bytes([0x89]) + b"PNG\r\n" + bytes([0x1A, 0x0A])
        assert len(data) > 20_000
