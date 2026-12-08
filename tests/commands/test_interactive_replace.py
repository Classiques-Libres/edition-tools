# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the interactive-replace command (CLI layer).

The command runs in-process through ``cli.main`` (so ``-v``, ``-q`` and the
intermixed flag parsing are the real ones) with ``io.StringIO`` streams in place
of the terminal; ``run_cli`` covers ``-h`` and usage errors in a subprocess.
"""

import io
import logging
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from edition_tools import cli
from edition_tools.commands import interactive_replace as module
from edition_tools.commands.clef_command import CMD_REGISTRY
from edition_tools.commands.interactive_replace import InteractiveReplace
from edition_tools.lib import batch, interactive_replacer
from edition_tools.lib import files as file_io

RunCli = Callable[..., CompletedProcess[str]]

NAME = "interactive-replace"
SRC = Path(module.__file__)
PROMPT = "[y] yes, [n] no, [a] all, [r] reject rest, [q] save and quit? "
INVALID = "please answer y, n, a, r or q."
OLD_NS = 1_000_000_000_000_000_000
BOM = b"\xef\xbb\xbf"
LOGGERS = (module._logger.name, interactive_replacer._logger.name, batch._logger.name)  # pyright: ignore[reportPrivateUsage]


@dataclass
class Result:
    """Outcome of one in-process run."""

    status: int
    output: str


class InterruptingInput(io.StringIO):
    """Input stream that raises ``KeyboardInterrupt`` once its lines are used up."""

    def readline(self, size: int = -1) -> str:
        """Return the next line, or raise ``KeyboardInterrupt`` at end of input."""
        line = super().readline(size)
        if not line:
            raise KeyboardInterrupt
        return line


@pytest.fixture
def run(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> Callable[..., Result]:
    """Return a runner of ``clet *argv`` with scripted streams."""

    def runner(*argv: str, answers: str = "", stdin: io.StringIO | None = None):
        """Run the CLI in-process; return the exit status and the output text.

        A leading ``-v`` or ``-q`` is passed as a global flag, before the command.
        """
        out = io.StringIO()
        inp = io.StringIO(answers) if stdin is None else stdin
        root = [arg for arg in argv[:1] if arg in ("-v", "-q")]
        command = [*root, NAME, *argv[len(root) :]]
        monkeypatch.setitem(CMD_REGISTRY, NAME, lambda: InteractiveReplace(inp, out))
        monkeypatch.setattr(sys, "argv", ["clet", *command])
        logging.getLogger().setLevel(logging.INFO)
        caplog.clear()
        try:
            cli.main()
        except SystemExit as exc:
            assert isinstance(exc.code, int)
            return Result(exc.code, out.getvalue())
        return Result(0, out.getvalue())

    return runner


def _files(root: Path, contents: dict[str, bytes]) -> dict[Path, bytes]:
    """Write ``contents`` under ``root`` (resolved) with an old mtime; return them."""
    written: dict[Path, bytes] = {}
    for name, data in contents.items():
        path = root.resolve() / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        os.utime(path, ns=(OLD_NS, OLD_NS))
        written[path] = data
    return written


def _assert_unwritten(files: dict[Path, bytes]) -> None:
    """Assert every file holds its original bytes and was never rewritten."""
    for path, data in files.items():
        assert path.read_bytes() == data, path
        assert path.stat().st_mtime_ns == OLD_NS, path


def _messages(caplog: pytest.LogCaptureFixture, level: str) -> list[str]:
    """Return the command's messages logged at ``level``."""
    return [
        r.getMessage()
        for r in caplog.records
        if r.levelname == level and r.name in LOGGERS
    ]


def _no_traceback(
    capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """Assert no traceback reached the captured streams or the log records."""
    captured = capsys.readouterr()
    assert "Traceback" not in captured.out + captured.err
    assert all(r.exc_info is None for r in caplog.records)
    assert all("Traceback" not in r.getMessage() for r in caplog.records)


def _summary(files: int, count: int) -> str:
    """Return the end-of-run info line."""
    return f"{files} file(s) written, {count} replacement(s) in total."


# --- Command line interface ---------------------------------------------------


def test_registered_name() -> None:
    """The command is registered as ``interactive-replace``."""
    assert CMD_REGISTRY[NAME] is InteractiveReplace


def test_help(run_cli: RunCli, tmp_path: Path) -> None:
    """``-h`` exits 0, lists the arguments and flags, and changes nothing."""
    files = _files(tmp_path, {"a.xhtml": b"a"})
    result = run_cli(NAME, "-h")
    assert result.returncode == 0
    for word in ("regex", "replace", "targets", "-d, --dot-all"):
        assert word in result.stdout
    assert "-i, --ignore-case" in result.stdout
    assert "-m, --multiline" in result.stdout
    assert "match letters regardless of case." in result.stdout
    _assert_unwritten(files)


@pytest.mark.parametrize(
    "argv",
    [[], ["a"], ["a", "b"], ["a", "b", "{target}", "--bogus"]],
    ids=["none", "one", "two", "unknown-option"],
)
def test_usage_error_exits_2(run_cli: RunCli, tmp_path: Path, argv: list[str]) -> None:
    """Too few positionals or an unknown option: usage error, exit 2, no change."""
    files = _files(tmp_path, {"a.xhtml": b"a"})
    target = str(next(iter(files)))
    result = run_cli(NAME, *(arg.format(target=target) for arg in argv))
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()
    _assert_unwritten(files)


@pytest.mark.parametrize(
    ("regex", "replace", "expected"),
    [
        ("(", "x", "invalid regular expression: missing ), unterminated subpattern"),
        ("(a)", r"\9", "invalid replacement template: invalid group reference 9"),
        ("a", r"\q", r"invalid replacement template: bad escape \q"),
        ("(a)", r"\g<x>", "invalid replacement template: unknown group name 'x'"),
    ],
    ids=["regex", "group-number", "escape", "group-name"],
)
def test_bad_pattern_or_template(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    regex: str,
    replace: str,
    expected: str,
) -> None:
    """One error, before any Target is checked (a missing one logs nothing)."""
    files = _files(tmp_path, {"a.xhtml": b"a"})
    result = run(regex, replace, str(tmp_path / "missing"), str(tmp_path))
    assert result.status == 1
    errors = _messages(caplog, "ERROR")
    assert len(errors) == 1
    assert errors[0].startswith(expected)
    if regex == "(":
        assert "(at position 0)" in errors[0]
    assert result.output == ""
    _assert_unwritten(files)
    _no_traceback(capsys, caplog)


def test_missing_targets(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One error per missing Target, in order; nothing is read or written."""
    files = _files(tmp_path, {"ok.xhtml": b"a"})
    missing = [str(tmp_path / "b"), str(tmp_path / "a.xhtml")]
    result = run("-v", "a", "b", str(tmp_path / "ok.xhtml"), *missing, answers="a\n")
    assert result.status == 1
    assert _messages(caplog, "ERROR") == [
        f"the target does not exist: {target}." for target in missing
    ]
    assert not _messages(caplog, "DEBUG")
    assert result.output == ""
    _assert_unwritten(files)
    _no_traceback(capsys, caplog)


def test_unsupported_file_warns(
    run: Callable[..., Result], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A non-XHTML file Target is skipped with one warning; the run goes on."""
    files = _files(tmp_path, {"a.css": b"a", "b.xhtml": b"a"})
    css, xhtml = files
    result = run("a", "b", str(css), str(xhtml), answers="y\n")
    assert result.status == 0
    assert _messages(caplog, "WARNING") == [f"unsupported file skipped: {css}."]
    _assert_unwritten({css: b"a"})
    assert xhtml.read_bytes() == b"b"


@pytest.mark.parametrize("only_unsupported", [False, True])
def test_no_file_found(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    only_unsupported: bool,
) -> None:
    """No XHTML_File: one no-file warning (after any skip warning), exit 0."""
    files = _files(tmp_path, {"d/a.css": b"a", "d/b.html": b"a"})
    target = str(tmp_path / "d" / "a.css") if only_unsupported else str(tmp_path / "d")
    result = run("a", "b", target)
    assert result.status == 0
    warnings = _messages(caplog, "WARNING")
    assert warnings[-1] == "no file to search was found."
    assert len(warnings) == (2 if only_unsupported else 1)
    assert not _messages(caplog, "INFO")
    assert result.output == ""
    _assert_unwritten(files)


@pytest.mark.parametrize(
    "argv",
    [
        ["-i", "-m", "-d", "^X.Y$", "z", "{a}", "{b}"],
        ["-m", "^X.Y$", "-d", "z", "{a}", "-i", "{b}"],
        ["^X.Y$", "z", "{a}", "{b}", "-d", "--ignore-case", "--multiline"],
    ],
    ids=["before", "between", "after"],
)
def test_flags_anywhere(
    run: Callable[..., Result], tmp_path: Path, argv: list[str]
) -> None:
    """``-d``, ``-i`` and ``-m`` work before, between and after the Targets."""
    files = _files(tmp_path, {"a.xhtml": b"q\nx\ny\n", "b.xhtml": b"x\ny"})
    a, b = (str(path) for path in files)
    result = run(*(arg.format(a=a, b=b) for arg in argv), answers="y\ny\n")
    assert result.status == 0
    assert [path.read_bytes() for path in files] == [b"q\nz\n", b"z"]
    assert result.output.count(PROMPT) == 2


def test_no_flag_by_default(
    run: Callable[..., Result], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Without flags the same Pattern finds no Match."""
    files = _files(tmp_path, {"a.xhtml": b"q\nx\ny\n"})
    result = run("^X.Y$", "z", str(tmp_path))
    assert result.status == 0
    assert _messages(caplog, "WARNING") == ["no match was found."]
    _assert_unwritten(files)


@pytest.mark.parametrize("verbose", [True, False])
def test_verbose_debug_lines(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    verbose: bool,
) -> None:
    """``-v`` logs one debug line per file in order; without it, none."""
    files = _files(tmp_path, {"b.xhtml": b"x", "a/z.xhtml": b"x", "a.xhtml": b"x"})
    flags = ["-v"] if verbose else []
    assert run(*flags, "a", "b", str(tmp_path)).status == 0
    expected = [f"searching {path}" for path in sorted(files)]
    assert _messages(caplog, "DEBUG") == (expected if verbose else [])


def test_debug_line_before_display(
    run: Callable[..., Result], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The debug line of a file is logged before its first Match_Display."""
    (path,) = _files(tmp_path, {"a.xhtml": b"a"})
    seen: list[str] = []

    class Spy(io.StringIO):
        """Input stream that records the debug lines logged before the first read."""

        def readline(self, size: int = -1) -> str:
            """Record the debug messages so far, then answer ``y``."""
            seen.extend(_messages(caplog, "DEBUG"))
            return "y\n"

    result = run("-v", "a", "b", str(path), stdin=Spy())
    assert result.status == 0
    assert seen == [f"searching {path}"]
    assert path.read_bytes() == b"b"


def test_duplicate_target_processed_once(
    run: Callable[..., Result], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A file given directly and through its parent is processed once."""
    (path,) = _files(tmp_path, {"a.xhtml": b"a"})
    result = run("-v", "a", "b", str(path), str(tmp_path), str(path), answers="a\n")
    assert result.status == 0
    assert _messages(caplog, "DEBUG") == [f"searching {path}"]
    assert result.output.count(f"{path}: 1 match(es)") == 1
    assert path.read_bytes() == b"b"


def test_dot_directories_pruned(
    run: Callable[..., Result], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Dot-named subdirectories are skipped, a dot-named Target is not."""
    files = _files(tmp_path, {".target/a.xhtml": b"a", ".target/.git/b.xhtml": b"a"})
    a, b = files
    result = run("-v", "a", "b", str(tmp_path / ".target"), answers="y\n")
    assert result.status == 0
    assert _messages(caplog, "DEBUG") == [f"searching {a}"]
    assert a.read_bytes() == b"b"
    _assert_unwritten({b: b"a"})


# --- Reading files ------------------------------------------------------------


def test_no_match(
    run: Callable[..., Result], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """No Match anywhere: no output, one warning, summary 0/0, exit 0."""
    files = _files(tmp_path, {"a.xhtml": b"abc", "b.xhtml": b"<p>not xml"})
    result = run("zzz", "y", str(tmp_path))
    assert result.status == 0
    assert result.output == ""
    assert _messages(caplog, "WARNING") == ["no match was found."]
    assert _messages(caplog, "INFO") == [_summary(0, 0)]
    _assert_unwritten(files)


def test_no_match_with_invalid_utf8(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An invalid UTF-8 file and no Match elsewhere: error, warning, exit 1."""
    files = _files(tmp_path, {"a.xhtml": b"<p>\xff", "b.xhtml": b"abc"})
    a, _b = files
    result = run("zzz", "y", str(tmp_path))
    assert result.status == 1
    assert _messages(caplog, "ERROR") == [
        f"{a} is not valid UTF-8 (first invalid byte at offset 3)."
    ]
    assert _messages(caplog, "WARNING") == ["no match was found."]
    assert result.output == ""
    _assert_unwritten(files)
    _no_traceback(capsys, caplog)


def test_read_error_continues(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A bad file shows nothing; later files are processed and kept; exit 1."""
    files = _files(tmp_path, {"a.xhtml": b"a\xff", "b.xhtml": b"a"})
    a, b = files
    result = run("a", "b", str(tmp_path), answers="y\n")
    assert result.status == 1
    assert len(_messages(caplog, "ERROR")) == 1
    assert str(a) not in result.output
    assert result.output.count(PROMPT) == 1
    _assert_unwritten({a: files[a]})
    assert b.read_bytes() == b"b"
    _no_traceback(capsys, caplog)


def test_bom_and_crlf_kept(run: Callable[..., Result], tmp_path: Path) -> None:
    """A byte order mark and CRLF line endings survive byte for byte."""
    (path,) = _files(tmp_path, {"a.xhtml": BOM + b"a\r\nx a\r\n"})
    result = run("a", "é", str(path), answers="a\n")
    assert result.status == 0
    assert path.read_bytes() == BOM + "é\r\nx é\r\n".encode()
    assert "-    1 | [[a]]\n" in result.output
    assert "\r" not in result.output


# --- Finding and showing Matches ----------------------------------------------


def test_matches_from_original_text(run: Callable[..., Result], tmp_path: Path) -> None:
    """Matches and lookbehinds use the text as read, not the replaced text."""
    (path,) = _files(tmp_path, {"a.xhtml": b"aaa"})
    result = run("(?<=a)a", "x", str(path), answers="y\ny\n")
    assert result.status == 0
    assert f"{path}: 2 match(es)" in result.output
    assert path.read_bytes() == b"axx"


def test_empty_matches_offered_once(run: Callable[..., Result], tmp_path: Path) -> None:
    """Each empty Match is offered once and its Expansion inserted at its offset."""
    (path,) = _files(tmp_path, {"a.xhtml": b"ab"})
    result = run("x*", "-", str(path), answers="y\nn\ny\n")
    assert result.status == 0
    assert result.output.count(PROMPT) == 3
    assert "-    1 | [[]]ab\n" in result.output
    assert path.read_bytes() == b"-ab-"


def test_display_layout(run: Callable[..., Result], tmp_path: Path) -> None:
    """Header, location line, original and replacement lines, then the Prompt."""
    (path,) = _files(tmp_path, {"a.xhtml": b"one\ntwo cat\n"})
    result = run("cat", "dog", str(path), answers="y\n")
    assert result.output == (
        f"{path}: 1 match(es)\n"
        "line 2 (match 1 of 1)\n"
        "-    2 | two [[cat]]\n"
        "+    2 | two [[dog]]\n" + PROMPT
    )


# --- Decisions ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("answers", "expected", "prompts"),
    [
        ("y\ny\ny\n", b"b b b", 3),
        ("Y\nN\ny\n", b"b a b", 3),
        ("n\nn\nn\n", b"a a a", 3),
        ("n\nN\nn\n", b"a a a", 3),
        ("n\na\n", b"a b b", 2),
        ("n\nA\n", b"a b b", 2),
        ("y\nr\n", b"b a a", 2),
        ("y\nR\n", b"b a a", 2),
    ],
)
def test_answers(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    answers: str,
    expected: bytes,
    prompts: int,
) -> None:
    """``y``/``n`` decide one Match; ``a``/``r`` settle the rest of the file."""
    files = _files(tmp_path, {"a.xhtml": b"a a a", "b.xhtml": b"a"})
    a, b = files
    result = run("a", "b", str(tmp_path), answers=answers + "y\n")
    assert result.status == 0
    assert result.output.count(PROMPT) == prompts + 1
    assert result.output.count("line 1 (match ") == prompts + 1
    assert b.read_bytes() == b"b"
    count = expected.count(b"b")
    if count:
        assert a.read_bytes() == expected
        info = [f"file written: {a} ({count} replacement(s))"]
    else:
        _assert_unwritten({a: b"a a a"})
        info = []
    info += [
        f"file written: {b} (1 replacement(s))",
        _summary(len(info) + 1, count + 1),
    ]
    assert _messages(caplog, "INFO") == info


@pytest.mark.parametrize("quit_answers", ["q\n", "Q\n", ""], ids=["q", "Q", "eof"])
def test_quit_saves_and_stops(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    quit_answers: str,
) -> None:
    """``q`` or end of input mid-file saves the file and reads no later file."""
    files = _files(tmp_path, {"a.xhtml": b"a a a", "b.xhtml": b"a"})
    a, b = files
    result = run("-v", "a", "b", str(tmp_path), answers="y\n" + quit_answers)
    assert result.status == 0
    assert a.read_bytes() == b"b a a"
    _assert_unwritten({b: b"a"})
    assert str(b) not in result.output
    assert _messages(caplog, "DEBUG") == [f"searching {a}"]
    assert _messages(caplog, "INFO") == [
        f"file written: {a} (1 replacement(s))",
        _summary(1, 1),
    ]
    assert not _messages(caplog, "WARNING")


def test_invalid_answer_retried(run: Callable[..., Result], tmp_path: Path) -> None:
    """Invalid Answers repeat the Prompt only; a padded valid one is accepted."""
    (path,) = _files(tmp_path, {"a.xhtml": b"a"})
    result = run("a", "b", str(path), answers="x\n\nyes\n  Y  \n")
    assert result.status == 0
    assert result.output.count(INVALID) == 3
    assert result.output.count(PROMPT) == 4
    assert result.output.count("line 1 (match 1 of 1)") == 1
    assert path.read_bytes() == b"b"


def test_keyboard_interrupt(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Ctrl+C at a Prompt saves the current file, warns, and exits 130."""
    files = _files(tmp_path, {"a.xhtml": b"a a", "b.xhtml": b"a"})
    a, b = files
    result = run("a", "b", str(tmp_path), stdin=InterruptingInput("y\n"))
    assert result.status == 130
    assert a.read_bytes() == b"b a"
    _assert_unwritten({b: b"a"})
    assert _messages(caplog, "WARNING") == [
        "interrupted: the current file was saved with the decisions already made."
    ]
    assert _messages(caplog, "INFO")[-1] == _summary(1, 1)
    _no_traceback(capsys, caplog)


# --- Writing files ------------------------------------------------------------


def test_identical_expansion_not_written(
    run: Callable[..., Result], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Accepting a Match equal to its Expansion leaves the file unwritten."""
    files = _files(tmp_path, {"a.xhtml": b"a a"})
    result = run("a", "a", str(tmp_path), answers="a\n")
    assert result.status == 0
    _assert_unwritten(files)
    assert _messages(caplog, "INFO") == [_summary(0, 0)]


def test_summary_counts(
    run: Callable[..., Result], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """One info line per written file with its count, then the run totals."""
    files = _files(tmp_path, {"a.xhtml": b"a a", "b.xhtml": b"x", "c.xhtml": b"a"})
    a, b, c = files
    result = run("a", "b", str(tmp_path), answers="a\ny\n")
    assert result.status == 0
    assert _messages(caplog, "INFO") == [
        f"file written: {a} (2 replacement(s))",
        f"file written: {c} (1 replacement(s))",
        _summary(2, 3),
    ]
    _assert_unwritten({b: b"x"})


def test_quiet_still_shows_display(
    run: Callable[..., Result], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """With ``-q`` the Match_Display and the Prompt are still written."""
    (path,) = _files(tmp_path, {"a.xhtml": b"a"})
    result = run("-q", "a", "b", str(path), answers="y\n")
    assert result.status == 0
    assert "-    1 | [[a]]\n+    1 | [[b]]\n" + PROMPT in result.output
    assert not _messages(caplog, "INFO")
    assert path.read_bytes() == b"b"


def test_write_failure_stops_run(
    run: Callable[..., Result],
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed write keeps earlier files, leaves no temp file, stops, exits 1."""
    files = _files(tmp_path, {"a.xhtml": b"a", "b.xhtml": b"a", "c.xhtml": b"a"})
    a, b, c = files
    original = os.replace

    def replace(src: str, dst: str | Path) -> None:
        """Fail when replacing ``b``."""
        if Path(dst) == b:
            raise OSError(28, "No space left on device")
        original(src, dst)

    monkeypatch.setattr(file_io.os, "replace", replace)
    result = run("a", "b", str(tmp_path), answers="y\ny\ny\n")
    monkeypatch.undo()
    assert result.status == 1
    assert _messages(caplog, "ERROR") == [f"cannot write {b}: No space left on device."]
    assert _messages(caplog, "INFO") == [
        f"file written: {a} (1 replacement(s))",
        _summary(1, 1),
    ]
    assert not _messages(caplog, "WARNING")
    assert a.read_bytes() == b"b"
    _assert_unwritten({b: b"a", c: b"a"})
    assert str(c) not in result.output
    assert sorted(tmp_path.resolve().iterdir()) == [a, b, c]
    _no_traceback(capsys, caplog)


# --- Output channel -----------------------------------------------------------


def test_no_print_call() -> None:
    """The command and its library never call ``print``."""
    for path in (SRC, Path(interactive_replacer.__file__)):
        assert "print(" not in path.read_text(encoding="utf-8"), path
