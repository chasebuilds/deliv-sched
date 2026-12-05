"""The README's numbers and sample output must match the engine."""

import re
from decimal import Decimal
from pathlib import Path

import pytest
from _builders import random_problem

from deliv_sched.demo import build_problem, demo_outputs
from deliv_sched.exact import solve_exact
from deliv_sched.scheduler import schedule
from deliv_sched.unload import unload_minutes

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
PROBLEM = build_problem()
RESULT = schedule(PROBLEM)
BY_PO = {p.po: p for p in RESULT.placements}

URL_ALLOWLIST: set[str] = set()
ALLOWED_PREFIX = "https://github.com/chasebuilds/"


def block(name: str) -> str:
    m = re.search(rf"<!-- {name}:start -->\n```\n(.*?)```\n<!-- {name}:end -->", README, re.S)
    assert m, name
    return m.group(1)


def test_title_line():
    assert README.splitlines()[0] == "# deliv-sched"


def test_sample_summary_matches_real_output():
    assert block("summary") == demo_outputs()["summary.txt"]


def test_sample_whatif_matches_real_output():
    assert block("whatif") == demo_outputs()["whatif.txt"]


@pytest.mark.parametrize("po,unload,start,cost,risk", [
    ("PO-48137", 75, "18:45", "165.00", "likely"),
    ("PO-48121", 95, "11:00", "126.67", "likely"),
    ("PO-48120", 116, "13:30", "12.83", "likely"),
])
def test_hand_worked_examples(po, unload, start, cost, risk):
    p = BY_PO[po]
    req = PROBLEM.request_map[po]
    assert unload_minutes(req, PROBLEM.labor) == unload == p.unload_minutes
    assert f"{p.start // 60:02d}:{p.start % 60:02d}" == start
    assert p.detention.cost == Decimal(cost)
    assert p.detention.risk == risk
    assert f"**{po}**" in README
    assert f"**{unload} min**" in README
    assert f"**${cost}**" in README


def test_hand_worked_intermediate_numbers():
    d = BY_PO["PO-48137"].detention
    assert (d.wait, d.dwell, d.over) == (195, 285, 165)
    assert "dwell = 15 + 195 + 75 = 285 min; over = 285 - 120 = 165 min" in README
    d = BY_PO["PO-48121"].detention
    assert (d.wait, d.dwell, d.over) == (60, 170, 80)
    d = BY_PO["PO-48120"].detention
    assert (d.wait, d.dwell, d.over) == (0, 131, 11)


def test_exact_match_count_stated_in_readme():
    hits = sum(solve_exact(p := random_problem(1000 + s, tiny=True))[0] == schedule(p).objective
               for s in range(40))
    assert hits == 39
    assert "39 of 40" in README


def test_readme_urls_allowlisted():
    urls = re.findall(r"https?://[^\s)\]>\"']+", README)
    for url in urls:
        assert url.startswith(ALLOWED_PREFIX) or url in URL_ALLOWLIST, url


def test_readme_sections():
    for heading in ("## Quickstart", "## Input formats", "## Hand-worked examples",
                    "## Sample output", "## Honest limits", "## License"):
        assert heading in README
    assert "docs/overview-light.png" in README and "docs/timeline-dark.png" in README


def test_readme_reason_table_complete():
    from deliv_sched.scheduler import REASONS
    for reason in REASONS:
        assert f"| `{reason}` |" in README
