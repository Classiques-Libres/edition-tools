# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Repository hygiene and runner checks for the test suite (Req 1)."""

import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

import pytest

TESTS_DIR = Path(__file__).resolve().parent
ROOT = TESTS_DIR.parent
SRC = ROOT / "src" / "classiques_libres_tools"
ALLOWED_IMPORTS = {*sys.stdlib_module_names, "classiques_libres_tools", "pytest"}
CROSS_CUTTING = {"test_infrastructure.py", "test_isolation.py"}

TEST_FILES = sorted(TESTS_DIR.rglob("test_*.py"))
MIRRORED = [
    p.relative_to(TESTS_DIR).as_posix()
    for p in TEST_FILES
    if p.parent != TESTS_DIR or p.name not in CROSS_CUTTING
]


def all_test_sources() -> list[Path]:
    """Return every Python file under tests/ (excluding caches)."""
    return sorted(p for p in TESTS_DIR.rglob("*.py") if "__pycache__" not in p.parts)


def load_pyproject() -> dict:
    """Parse pyproject.toml."""
    with (ROOT / "pyproject.toml").open("rb") as f:
        return tomllib.load(f)


@pytest.mark.parametrize(
    "path", all_test_sources(), ids=lambda p: p.relative_to(TESTS_DIR).as_posix()
)
def test_header_present(path: Path) -> None:
    """Every test file starts with the 4-line SPDX header (Req 1.8)."""
    header = (SRC / "version.py").read_text(encoding="utf-8").splitlines()[:4]
    lines = path.read_text(encoding="utf-8").splitlines()[:4]
    assert lines == header


@pytest.mark.parametrize(
    ("body", "code", "expected"),
    [
        ("def test_ok() -> None:\n    assert True\n", 0, "1 passed"),
        (
            "def test_bad() -> None:\n    assert False\n",
            1,
            "FAILED test_sample.py::test_bad",
        ),
        ("X = 1\n", 5, "no tests ran"),
    ],
    ids=["pass", "fail", "no-tests"],
)
def test_runner_exit_codes(
    run_pytest: Callable[..., CompletedProcess[str]],
    tmp_path: Path,
    body: str,
    code: int,
    expected: str,
) -> None:
    """Pytest exits 0, 1 or 5 on pass, fail and no tests."""
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_sample.py").write_text(body, encoding="utf-8")
    proc = run_pytest("-rf", cwd=tmp_path)
    assert proc.returncode == code, proc.stdout + proc.stderr
    assert expected in proc.stdout


def test_package_metadata() -> None:
    """License matches the SPDX headers, real description, exact ruff pin.

    **Validates: Requirements 2.4, 2.5, 2.6**
    """
    data = load_pyproject()
    project = data["project"]
    assert project["license"] == "GPL-3.0-only"
    assert project["description"].strip()
    assert project["description"] != "Add your description here"
    assert "ruff==0.17.6" in data["dependency-groups"]["dev"]
