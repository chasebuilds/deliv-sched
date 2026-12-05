"""Repo hygiene: no em dashes, no local paths in published text, required files present."""

import re
from pathlib import Path

import pytest

from deliv_sched.demo import demo_outputs

ROOT = Path(__file__).resolve().parent.parent
EM_DASH = chr(0x2014)
LOCAL_PATH = re.compile(r"(?<![A-Za-z])[A-Za-z]:[\\/]|[\\/](Users|home)[\\/]")
SKIP_DIRS = {".git", "build", "dist", "__pycache__", ".pytest_cache", ".ruff_cache", ".venv",
             "venv"}
TEXT_SUFFIXES = {".py", ".md", ".toml", ".csv", ".json", ".txt", ".html", ".yml", ".yaml",
                 ".cfg", ".ini", ""}


def repo_text_files():
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or any(part in SKIP_DIRS or part.endswith(".egg-info")
                                     for part in path.relative_to(ROOT).parts):
            continue
        if path.suffix in TEXT_SUFFIXES or path.name.startswith("."):
            yield path


TEXT_FILES = list(repo_text_files())


def test_found_text_files():
    names = {p.relative_to(ROOT).as_posix() for p in TEXT_FILES}
    for required in ("README.md", "LICENSE", "pyproject.toml", ".gitignore", ".gitattributes",
                     ".github/workflows/ci.yml", "src/deliv_sched/cli.py"):
        assert required in names


@pytest.mark.parametrize("path", TEXT_FILES, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_em_dash(path):
    assert EM_DASH not in path.read_text(encoding="utf-8")


def published_files():
    yield ROOT / "README.md"
    yield from sorted(p for p in (ROOT / "docs").rglob("*") if p.suffix in {".html", ".md"})
    yield from sorted(p for p in (ROOT / "examples").rglob("*") if p.is_file())


@pytest.mark.parametrize("path", list(published_files()),
                         ids=lambda p: p.relative_to(ROOT).as_posix())
def test_no_local_paths_in_published_files(path):
    assert not LOCAL_PATH.search(path.read_text(encoding="utf-8"))


def test_no_local_paths_or_em_dash_in_generated_outputs(tmp_path):
    from deliv_sched.cli import main
    assert main(["demo", "--out", str(tmp_path / "d")]) == 0
    for path in (tmp_path / "d").rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert not LOCAL_PATH.search(text), path.name
            assert EM_DASH not in text, path.name
    for name, text in demo_outputs().items():
        assert not LOCAL_PATH.search(text), name


def test_local_path_regex_works():
    assert LOCAL_PATH.search("C:" + chr(92) + "data")
    assert LOCAL_PATH.search("/" + "home" + "/someone")
    assert not LOCAL_PATH.search("https://github.com/chasebuilds/deliv-sched")
    assert not LOCAL_PATH.search("window 07:30-09:00")


def test_license_text():
    text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert text.startswith("MIT License")
    assert "Copyright (c) 2026 chasebuilds" in text


def test_gitattributes():
    lines = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    assert "* text=auto eol=lf" in lines and "*.png binary" in lines


def test_ci_workflow():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    for needle in ("ubuntu-latest", "windows-latest", '"3.11"', '"3.14"', "actions/checkout@v7",
                   "actions/setup-python@v7", "contents: read", "ruff check .", "pytest"):
        assert needle in ci


def test_pyproject_settings():
    import tomllib
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert data["project"]["scripts"]["deliv-sched"] == "deliv_sched.cli:main"
    assert data["project"]["requires-python"] == ">=3.11"
    assert data["project"]["dependencies"] == []
    ini = data["tool"]["pytest"]["ini_options"]
    assert ini["pythonpath"] == ["src"]
    assert "-q" not in str(ini.get("addopts", ""))
    assert {"build", "dist"} <= set(data["tool"]["ruff"]["extend-exclude"])


def test_runtime_imports_are_stdlib_only():
    import sys
    allowed = set(sys.stdlib_module_names) | {"deliv_sched"}
    pattern = re.compile(r"^\s*(?:from|import)\s+([A-Za-z_][\w]*)", re.M)
    for path in (ROOT / "src" / "deliv_sched").glob("*.py"):
        for mod in pattern.findall(path.read_text(encoding="utf-8")):
            assert mod in allowed, f"{path.name}: {mod}"
