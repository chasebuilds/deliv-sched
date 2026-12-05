"""Regenerate examples/demo/ and docs/example-report.html from the demo generator.

Run from the repo root:  python scripts/regen_examples.py
tests/test_demo.py fails if the committed files drift from this output.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from deliv_sched.demo import demo_outputs  # noqa: E402


def main() -> None:
    files = demo_outputs()
    for rel, text in files.items():
        target = ROOT / "docs" / "example-report.html" if rel == "report.html" else (
            ROOT / "examples" / "demo" / rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    print(f"wrote {len(files)} files")


if __name__ == "__main__":
    main()
