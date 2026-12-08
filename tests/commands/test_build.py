# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the build command wiring and output safety (fake Command_Runner)."""

import contextlib
import io
import json
import logging
import subprocess
import tempfile
from argparse import ArgumentParser
from collections.abc import Callable, Sequence
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from edition_tools.commands import build as build_module
from edition_tools.commands.build import Build
from edition_tools.lib import build_runner
from edition_tools.lib.linter import LintMessage

RunCli = Callable[..., CompletedProcess[str]]

CONTAINER = (
    '<?xml version="1.0"?><container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
    '<rootfile full-path="epub/content.opf" '
    'media-type="application/oebps-package+xml"/></rootfiles></container>'
)
OPF = (
    '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0">'
    "<metadata><dc:identifier>https://example.org/author/book</dc:identifier>"
    "<dc:title>T</dc:title><dc:language>fr</dc:language></metadata><manifest>"
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
    'properties="nav"/>'
    '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>'
    '</manifest><spine><itemref idref="a"/></spine></package>'
)
PAGE = (
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
    "<body><section>{body}</section></body></html>"
)
# An anchor without href: fires the error x-008 on a.xhtml.
DEFECT = "<p><a>x</a></p>"
STEM = "author_book"
REVIEW = LintMessage("m-009", "review", None, None, "needs a look")


def _review_lint(_directory: Path) -> list[LintMessage]:
    return [REVIEW]


def _no_lint(_directory: Path) -> list[LintMessage]:
    return []


EPUBCHECK_WARNING = {
    "messages": [
        {
            "severity": "WARNING",
            "message": "odd",
            "locations": [{"path": "a.xhtml", "line": 1}],
        }
    ]
}


def _project(root: Path, body: str = "") -> Path:
    """Write a small buildable project under ``root`` and return it."""
    files = {
        "mimetype": "application/epub+zip",
        "src/META-INF/container.xml": CONTAINER,
        "src/epub/content.opf": OPF,
        "src/epub/a.xhtml": PAGE.format(body=body),
        "src/epub/nav.xhtml": PAGE.format(body=""),
    }
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, "utf-8")
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    """Return the bytes of every file under ``root`` (empty if absent)."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


class FakeRunner:
    """A Command_Runner that records calls and never starts a process."""

    def __init__(self, behavior: Callable[[Sequence[str]], CompletedProcess[str]]):
        """Keep the ``behavior`` called for every run."""
        self.behavior = behavior
        self.calls: list[tuple[list[str], float]] = []
        self.epub_existed: list[bool] = []

    def run(self, args: Sequence[str], *, timeout: float) -> CompletedProcess[str]:
        """Record the call, then delegate to the behavior."""
        self.calls.append((list(args), timeout))
        self.epub_existed.append(Path(args[-1]).exists())
        return self.behavior(args)

    @property
    def tools(self) -> list[str]:
        """Return the executable base names called, in order."""
        return [Path(args[0]).name for args, _timeout in self.calls]


def _warning_epubcheck(args: Sequence[str]) -> CompletedProcess[str]:
    """Behave like epubcheck: write a warning report, exit 0."""
    if Path(args[0]).name == "epubcheck":
        Path(args[2]).write_text(json.dumps(EPUBCHECK_WARNING), "utf-8")
    return CompletedProcess(list(args), 0, "", "")


def _timeout(args: Sequence[str]) -> CompletedProcess[str]:
    """Behave like a tool that never ends."""
    raise subprocess.TimeoutExpired(list(args), 1)


def _run_main(runner: FakeRunner, *argv: str) -> tuple[int, str]:
    """Run the command in process; return the exit status and stdout."""
    command = Build(runner)
    args = command.build_parser(ArgumentParser()).parse_args(argv)
    out = io.StringIO()
    status = 0
    with contextlib.redirect_stdout(out):
        try:
            command.main(args)
        except SystemExit as exit_:
            assert exit_.code is None or isinstance(exit_.code, int)
            status = exit_.code or 0
    return status, out.getvalue()


@pytest.fixture(autouse=True)
def release_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fix the Release_Timestamp so builds do not depend on the clock."""
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1700000000")


@pytest.fixture
def scratch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Redirect ``tempfile`` into an empty directory to detect leftovers."""
    directory = tmp_path / "scratch"
    directory.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(directory))
    return directory


def _tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *names: str
) -> dict[str, Path]:
    """Create fake executables and point each Tool_Variable at its file."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    found: dict[str, Path] = {}
    for name in names:
        path = bin_dir / name
        path.write_text("#!/bin/sh\n", "utf-8")
        path.chmod(0o755)
        monkeypatch.setenv(name.upper(), str(path))
        found[name] = path
    return found


def test_help(run_cli: RunCli) -> None:
    """``build -h`` lists the options and exits 0."""
    proc = run_cli("build", "-h")
    assert proc.returncode == 0, proc.stderr
    for option in ("--output-dir", "--check-only", "--proof", "--check-external"):
        assert option in proc.stdout


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["-y", "-c", "."],
        ["-y", "-p", "."],
        ["-y", "-o", "out", "."],
        ["--external-timeout", "0", "."],
        ["--external-timeout", "abc", "."],
    ],
)
def test_usage_errors(run_cli: RunCli, argv: list[str]) -> None:
    """Missing directories, conflicting options and a bad timeout exit 2."""
    assert run_cli("build", *argv).returncode == 2


def test_check_refuses_on_error(tmp_path: Path) -> None:
    """``-c`` reports an error message and builds nothing."""
    project = _project(tmp_path / "p", DEFECT)
    out = tmp_path / "out"
    status, stdout = _run_main(
        FakeRunner(_warning_epubcheck), "-c", "-o", str(out), str(project)
    )
    assert status == 1
    assert "x-008 [Error]" in stdout
    assert not out.exists()


def test_check_builds_on_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``-c`` builds when only Manual Review messages are found."""
    monkeypatch.setattr(build_runner, "lint_for_build", _review_lint)
    project = _project(tmp_path / "p")
    out = tmp_path / "out"
    runner = FakeRunner(_warning_epubcheck)
    status, stdout = _run_main(runner, "-c", "-o", str(out), str(project))
    assert status == 0
    assert "m-009 [Manual Review] needs a look" in stdout
    assert (out / f"{STEM}.epub").is_file()
    assert runner.calls == []  # -c alone runs no validator


def test_check_only_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``-y`` alone lints but writes neither an EPUB nor anything in the project."""
    monkeypatch.setattr(build_runner, "lint_for_build", _no_lint)
    project = _project(tmp_path / "p")
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    before = _snapshot(project)
    runner = FakeRunner(_warning_epubcheck)
    status, _stdout = _run_main(runner, "-y", str(project))
    assert status == 0
    assert _snapshot(project) == before
    assert list(cwd.iterdir()) == []
    assert runner.calls == []


def test_check_only_timeout_cleans_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scratch: Path
) -> None:
    """After a timeout, ``-y`` leaves no Temporary_Epub or Validation_Directory."""
    monkeypatch.setattr(build_runner, "lint_for_build", _no_lint)
    _tools(tmp_path, monkeypatch, "epubcheck")
    project = _project(tmp_path / "p")
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    before = _snapshot(project)
    runner = FakeRunner(_timeout)
    status, stdout = _run_main(
        runner, "-y", "--epubcheck", "--external-timeout", "7", str(project)
    )
    assert status == 1
    assert "timed out" in stdout
    assert runner.calls[0][1] == 7
    assert runner.epub_existed == [True]  # the Temporary_Epub was there to validate
    assert list(scratch.iterdir()) == []
    assert list(cwd.iterdir()) == []
    assert _snapshot(project) == before


def test_output_directory_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing output directory is created with its parents."""
    project = _project(tmp_path / "p")
    out = tmp_path / "new" / "deeper"
    status, _stdout = _run_main(
        FakeRunner(_warning_epubcheck), "-o", str(out), str(project)
    )
    assert status == 0
    assert [p.name for p in out.iterdir()] == [f"{STEM}.epub"]


def test_output_directory_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An output path that is a file is reported and exits 1."""
    project = _project(tmp_path / "p")
    blocker = tmp_path / "blocker"
    blocker.write_text("x", "utf-8")
    with caplog.at_level(logging.ERROR):
        status, _stdout = _run_main(
            FakeRunner(_warning_epubcheck), "-o", str(blocker), str(project)
        )
    assert status == 1
    assert "cannot use the output directory" in caplog.text
    assert blocker.read_text("utf-8") == "x"


def test_atomic_replace_keeps_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failing replace leaves the previous EPUB intact and no temp file."""
    project = _project(tmp_path / "p")
    out = tmp_path / "out"
    out.mkdir()
    old = out / f"{STEM}.epub"
    old.write_bytes(b"old")

    def boom(*_args: object, **_kwargs: object) -> None:
        """Fail like a disk error."""
        raise OSError("disk full")

    monkeypatch.setattr(build_module.os, "replace", boom)
    status, _stdout = _run_main(
        FakeRunner(_warning_epubcheck), "-o", str(out), str(project)
    )
    assert status == 1
    assert old.read_bytes() == b"old"
    assert [p.name for p in out.iterdir()] == [old.name]


def test_check_external_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The EPUB is built first, tools run in fixed order, reports follow the lint."""
    monkeypatch.setattr(build_runner, "lint_for_build", _review_lint)
    _tools(tmp_path, monkeypatch, "ace", "vnu", "epubcheck")
    project = _project(tmp_path / "p")
    out = tmp_path / "out"
    runner = FakeRunner(_warning_epubcheck)
    _status, stdout = _run_main(
        runner, "-c", "--check-external", "-o", str(out), str(project)
    )
    assert runner.tools == ["epubcheck", "vnu", "ace"]
    assert (out / f"{STEM}.epub").is_file()
    assert stdout.index("m-009") < stdout.index("epubcheck [Warning]")


def test_missing_tool_aborts_before_build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unresolvable tool exits 1 before any directory is built."""
    monkeypatch.delenv("EPUBCHECK", raising=False)
    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    first = _project(tmp_path / "p1")
    second = _project(tmp_path / "p2")
    out = tmp_path / "out"
    runner = FakeRunner(_warning_epubcheck)
    with caplog.at_level(logging.ERROR):
        status, _stdout = _run_main(
            runner, "--epubcheck", "-o", str(out), str(first), str(second)
        )
    assert status == 1
    assert "epubcheck was not found" in caplog.text
    assert not out.exists()
    assert runner.calls == []
