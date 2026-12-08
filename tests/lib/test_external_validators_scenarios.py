# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Scenario tests of ``lib/external_validators`` with a fake Command_Runner.

No real process is started and no network is used.
"""

import json
import subprocess
import zipfile
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

import pytest

from edition_tools.lib import external_validators as ev
from edition_tools.lib.errors import BuildError, ReportedError

TIMEOUT = 42.0
EXES = {
    "epubcheck": Path("/bin/epubcheck"),
    "vnu": Path("/bin/vnu"),
    "ace": Path("/bin/ace"),
}


class FakeRunner:
    """Records every call and delegates to ``handler(args)``."""

    def __init__(
        self, handler: Callable[[list[str]], subprocess.CompletedProcess[str]]
    ):
        """Store the handler (returns a CompletedProcess or raises)."""
        self.handler = handler
        self.calls: list[tuple[Sequence[str], float]] = []

    def run(
        self, args: Sequence[str], *, timeout: float
    ) -> subprocess.CompletedProcess[str]:
        """Record the call and answer through the handler."""
        self.calls.append((args, timeout))
        return self.handler(list(args))


def done(
    returncode: int = 0, stdout: str = "", stderr: str = ""
) -> subprocess.CompletedProcess[str]:
    """Build a CompletedProcess."""
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


@pytest.fixture
def epub(tmp_path: Path) -> Path:
    """Return a small EPUB archive with two xhtml files and one other file."""
    path = tmp_path / "book.epub"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("mimetype", "application/epub+zip")
        archive.writestr("EPUB/a.xhtml", "<html/>")
        archive.writestr("EPUB/b.xhtml", "<html/>")
    return path


def run_one(tool: str, runner: FakeRunner, epub: Path) -> list[ev.ExternalMessage]:
    """Run one tool through ``run_selected``."""
    return ev.run_selected(
        [tool], EXES, epub, runner=runner, timeout=TIMEOUT, language="fr"
    )


def epubcheck_handler(
    report: object, status: int = 0
) -> Callable[[list[str]], subprocess.CompletedProcess[str]]:
    """Return a handler writing ``report`` where ``--json`` points."""

    def handle(args: list[str]) -> subprocess.CompletedProcess[str]:
        if report is not None:
            Path(args[2]).write_text(json.dumps(report), encoding="utf-8")
        return done(status)

    return handle


def ace_handler(
    report: str | None, status: int = 0
) -> Callable[[list[str]], subprocess.CompletedProcess[str]]:
    """Return a handler writing ``report.json`` in the ``--outdir``."""

    def handle(args: list[str]) -> subprocess.CompletedProcess[str]:
        outdir = Path(args[2])
        outdir.mkdir(parents=True)
        if report is not None:
            (outdir / "report.json").write_text(report, encoding="utf-8")
        return done(status)

    return handle


def assert_failure(messages: list[ev.ExternalMessage], tool: str) -> str:
    """Assert exactly one error message for ``tool`` and return its text."""
    assert len(messages) == 1
    assert messages[0].tool == tool
    assert messages[0].severity == "error"
    return messages[0].text


# --- epubcheck -----------------------------------------------------------


def test_epubcheck_clean_and_exact_arguments(epub: Path):
    """A clean run gives no message; arguments are a list, timeout is passed."""
    runner = FakeRunner(epubcheck_handler({"messages": []}))
    assert run_one("epubcheck", runner, epub) == []
    ((args, timeout),) = runner.calls
    assert isinstance(args, list)
    assert args[0] == str(EXES["epubcheck"])
    assert args[1] == "--json"
    assert args[3:] == [str(epub)]
    assert timeout == TIMEOUT


def test_epubcheck_errors_and_warnings(epub: Path):
    """Errors and warnings are parsed, with exit status 1."""
    report: dict[str, list[dict[str, object]]] = {
        "messages": [
            {
                "severity": "ERROR",
                "message": "bad",
                "locations": [{"path": "a.xhtml", "line": 3}],
            },
            {"severity": "WARNING", "message": "meh", "locations": []},
        ]
    }
    messages = run_one("epubcheck", FakeRunner(epubcheck_handler(report, 1)), epub)
    assert sorted(m.severity for m in messages) == ["error", "warning"]


def test_epubcheck_unexpected_status(epub: Path):
    """Exit status 2 becomes one error carrying the first stderr lines."""
    runner = FakeRunner(lambda args: done(2, stderr="boom\n" + "x\n" * 10))
    text = assert_failure(run_one("epubcheck", runner, epub), "epubcheck")
    assert "2" in text
    assert "boom" in text
    assert text.endswith("boom\nx\nx\nx\nx")  # only the first 5 stderr lines


def test_epubcheck_missing_report(epub: Path):
    """No report file is a failure, not a clean run."""
    runner = FakeRunner(epubcheck_handler(None))
    assert_failure(run_one("epubcheck", runner, epub), "epubcheck")


def test_epubcheck_unparsable_report(epub: Path):
    """A report without a messages array is a failure."""
    runner = FakeRunner(epubcheck_handler({"nope": 1}))
    assert_failure(run_one("epubcheck", runner, epub), "epubcheck")


def test_epubcheck_exit_one_without_error(epub: Path):
    """Exit status 1 with only warnings adds the hidden-error message."""
    report = {"messages": [{"severity": "WARNING", "message": "w"}]}
    messages = run_one("epubcheck", FakeRunner(epubcheck_handler(report, 1)), epub)
    assert [m.severity for m in messages].count("error") == 1
    assert len(messages) == 2


def test_epubcheck_timeout(epub: Path):
    """A timeout becomes one error naming the tool and timeout."""

    def handle(args: list[str]) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(args, TIMEOUT)

    text = assert_failure(run_one("epubcheck", FakeRunner(handle), epub), "epubcheck")
    assert "42" in text


def test_epubcheck_cannot_start(epub: Path):
    """An OSError on start becomes one error."""

    def handle(args: list[str]) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(2, "No such file")

    text = assert_failure(run_one("epubcheck", FakeRunner(handle), epub), "epubcheck")
    assert "No such file" in text


# --- vnu -----------------------------------------------------------------


def vnu_handler(
    payload: str, status: int = 0, stream: Literal["stdout", "stderr"] = "stderr"
) -> Callable[[list[str]], subprocess.CompletedProcess[str]]:
    """Return a handler answering ``payload`` on the given stream."""

    def handle(args: list[str]) -> subprocess.CompletedProcess[str]:
        return done(status, **{stream: payload})

    return handle


def test_vnu_clean_and_exact_arguments(epub: Path):
    """Only xhtml files are given, after the fixed options."""
    runner = FakeRunner(vnu_handler(json.dumps({"messages": []})))
    assert run_one("vnu", runner, epub) == []
    ((args, timeout),) = runner.calls
    assert isinstance(args, list)
    assert args[:4] == [str(EXES["vnu"]), "--format", "json", "--also-check-svg"]
    assert [Path(a).name for a in args[4:]] == ["a.xhtml", "b.xhtml"]
    assert timeout == TIMEOUT


def test_vnu_errors_and_warnings_from_stdout(epub: Path):
    """The JSON may be on stdout; error and warning are both reported."""
    payload = json.dumps(
        {
            "messages": [
                {"type": "error", "message": "e", "lastLine": 2},
                {"type": "info", "subType": "warning", "message": "w"},
                {"type": "info", "message": "ignored"},
            ]
        }
    )
    messages = run_one("vnu", FakeRunner(vnu_handler(payload, 1, "stdout")), epub)
    assert sorted(m.severity for m in messages) == ["error", "warning"]


def test_vnu_unexpected_status(epub: Path):
    """Exit status 3 is a failure."""
    runner = FakeRunner(lambda args: done(3, stderr="bad"))
    assert_failure(run_one("vnu", runner, epub), "vnu")


def test_vnu_unparsable_output(epub: Path):
    """Output that is not JSON is a failure."""
    assert_failure(run_one("vnu", FakeRunner(vnu_handler("not json")), epub), "vnu")


def test_vnu_timeout_and_start_failure(epub: Path):
    """Timeout and OSError each give one error."""

    def timeout(args: list[str]) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(args, TIMEOUT)

    def start(args: list[str]) -> subprocess.CompletedProcess[str]:
        raise PermissionError(13, "denied")

    assert_failure(run_one("vnu", FakeRunner(timeout), epub), "vnu")
    assert "denied" in assert_failure(run_one("vnu", FakeRunner(start), epub), "vnu")


def test_vnu_unreadable_archive(tmp_path: Path):
    """An archive that cannot be extracted is a failure; no process runs."""
    bad = tmp_path / "bad.epub"
    bad.write_bytes(b"not a zip")
    runner = FakeRunner(lambda args: done())
    assert_failure(run_one("vnu", runner, bad), "vnu")
    assert runner.calls == []


# --- ace -----------------------------------------------------------------


ACE_FAIL = json.dumps(
    {
        "assertions": [
            {
                "earl:testSubject": {"url": "a.xhtml"},
                "assertions": [
                    {
                        "earl:result": {"earl:outcome": "fail", "dct:description": "d"},
                        "earl:test": {"earl:impact": "serious"},
                    },
                    {
                        "earl:result": {"earl:outcome": "fail", "dct:description": "m"},
                        "earl:test": {"earl:impact": "minor"},
                    },
                ],
            }
        ]
    }
)


def test_ace_clean_and_exact_arguments(epub: Path):
    """Arguments include the language and the epub last."""
    runner = FakeRunner(ace_handler(json.dumps({"assertions": []})))
    assert run_one("ace", runner, epub) == []
    ((args, timeout),) = runner.calls
    assert isinstance(args, list)
    assert args[0] == str(EXES["ace"])
    assert args[1] == "--outdir"
    assert args[3:] == ["--force", "--silent", "--lang", "fr", str(epub)]
    assert timeout == TIMEOUT


def test_ace_errors_and_warnings(epub: Path):
    """Failing assertions map to error or warning by impact."""
    messages = run_one("ace", FakeRunner(ace_handler(ACE_FAIL)), epub)
    assert sorted(m.severity for m in messages) == ["error", "warning"]


def test_ace_unexpected_status(epub: Path):
    """Any status but 0 is a failure, even with a valid report."""
    runner = FakeRunner(ace_handler(ACE_FAIL, 1))
    assert_failure(run_one("ace", runner, epub), "ace")


def test_ace_missing_and_unparsable_report(epub: Path):
    """A missing or malformed report is a failure."""
    assert_failure(run_one("ace", FakeRunner(ace_handler(None)), epub), "ace")
    assert_failure(run_one("ace", FakeRunner(ace_handler("{")), epub), "ace")


def test_ace_timeout_and_start_failure(epub: Path):
    """Timeout and OSError each give one error."""

    def timeout(args: list[str]) -> subprocess.CompletedProcess[str]:
        raise subprocess.TimeoutExpired(args, TIMEOUT)

    def start(args: list[str]) -> subprocess.CompletedProcess[str]:
        raise FileNotFoundError(2, "gone")

    assert_failure(run_one("ace", FakeRunner(timeout), epub), "ace")
    assert "gone" in assert_failure(run_one("ace", FakeRunner(start), epub), "ace")


# --- run_selected ----------------------------------------------------------


def test_run_selected_order_and_workdir_cleanup(epub: Path):
    """Tools run in fixed order, and each Validation_Directory is deleted."""
    workdirs: list[Path] = []

    def handle(args: list[str]) -> subprocess.CompletedProcess[str]:
        exe = Path(args[0]).name
        if exe == "epubcheck":
            workdirs.append(Path(args[2]).parent)
            Path(args[2]).write_text('{"messages": []}', encoding="utf-8")
        elif exe == "vnu":
            return done(0, stderr='{"messages": []}')
        else:
            workdirs.append(Path(args[2]).parent)
            ace_handler('{"assertions": []}')(args)
        return done(0)

    runner = FakeRunner(handle)
    result = ev.run_selected(
        ["ace", "vnu", "epubcheck"], EXES, epub, runner=runner, timeout=TIMEOUT
    )
    assert result == []
    assert [Path(c[0][0]).name for c in runner.calls] == ["epubcheck", "vnu", "ace"]
    assert workdirs
    assert not any(w.exists() for w in workdirs)


def test_workdir_deleted_after_timeout(epub: Path):
    """The Validation_Directory is removed when the tool times out."""
    seen: list[Path] = []

    def handle(args: list[str]) -> subprocess.CompletedProcess[str]:
        seen.append(Path(args[2]).parent)
        raise subprocess.TimeoutExpired(args, TIMEOUT)

    run_one("epubcheck", FakeRunner(handle), epub)
    assert seen
    assert not seen[0].exists()


# --- resolution (Tool_Variable, missing executable) -----------------------------


def make_exe(path: Path) -> Path:
    """Create an executable file."""
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_tool_variable_overrides_path(tmp_path: Path):
    """The Tool_Variable wins over PATH."""
    exe = make_exe(tmp_path / "custom")
    other = tmp_path / "bin"
    other.mkdir()
    make_exe(other / "epubcheck")
    env = {"EPUBCHECK": str(exe), "PATH": str(other)}
    assert ev.resolve("epubcheck", env=env) == exe


def test_tool_variable_invalid_has_no_path_fallback(tmp_path: Path):
    """A bad Tool_Variable raises even when the tool is on PATH."""
    other = tmp_path / "bin"
    other.mkdir()
    make_exe(other / "vnu")
    env = {"VNU": str(tmp_path / "missing"), "PATH": str(other)}
    with pytest.raises(BuildError, match="VNU"):
        ev.resolve("vnu", env=env)


def test_missing_executable_names_variable_and_hint(tmp_path: Path):
    """A tool found nowhere names the variable and the install hint."""
    with pytest.raises(BuildError) as info:
        ev.resolve("ace", env={"PATH": str(tmp_path)})
    assert "ACE" in str(info.value)
    assert ev.INSTALL_HINTS["ace"] in str(info.value)


def test_resolve_all_logs_every_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    """Every failing tool is logged before one ReportedError is raised."""
    with pytest.raises(ReportedError):
        ev.resolve_all(["epubcheck", "ace"], env={"PATH": str(tmp_path)})
    text = caplog.text
    assert "EPUBCHECK" in text
    assert "ACE" in text
