# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the build-title command (CLI layer)."""

import logging
import os
import tempfile
from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree

from edition_tools.commands import build_title as module
from edition_tools.commands.build_title import BuildTitle
from edition_tools.commands.clef_command import CMD_REGISTRY
from edition_tools.lib import files as file_io
from edition_tools.lib.cleaner import format_tree, parse_markup

XHTML = "http://www.w3.org/1999/xhtml"
RunCli = Callable[..., CompletedProcess[str]]

SRC = Path(module.__file__)


def _doc(body: str, head: str = "<title>T</title>") -> bytes:
    """Return an XHTML file with the given ``head`` content and ``body``."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="fr">\n'
        f"<head>{head}</head>\n<body>\n{body}\n</body>\n</html>\n"
    ).encode()


CHAPTER = _doc("<section><h2>Chapitre I</h2></section>")
OTHER = _doc("<section><h2>Chapitre II</h2></section>")
NO_TITLE_ELEMENT = _doc("<section><h2>Chapitre I</h2></section>", head="")
EMPTY_RESULT = _doc("<p>Rien.</p>")


def _main(argv: list[str]) -> int:
    """Run the command in-process and return its exit status (0 on success)."""
    parser = ArgumentParser()
    args = BuildTitle().build_parser(parser).parse_args(argv)
    try:
        BuildTitle().main(args)
    except SystemExit as exc:
        assert isinstance(exc.code, int)
        return exc.code
    return 0


def _files(root: Path, contents: dict[str, bytes]) -> dict[Path, bytes]:
    """Write ``contents`` under ``root`` (resolved) and return path to bytes."""
    written: dict[Path, bytes] = {}
    for name, data in contents.items():
        path = root.resolve() / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        written[path] = data
    return written


def _assert_unchanged(files: dict[Path, bytes]) -> None:
    """Assert every file still holds the bytes it had before the run."""
    for path, data in files.items():
        assert path.read_bytes() == data, path


def _messages(caplog: pytest.LogCaptureFixture, level: str) -> list[str]:
    """Return the messages logged at ``level``."""
    return [r.getMessage() for r in caplog.records if r.levelname == level]


def _run(argv: list[str], caplog: pytest.LogCaptureFixture) -> int:
    """Run the command with DEBUG capture and return its exit status."""
    with caplog.at_level(logging.DEBUG):
        return _main(argv)


def _fails(argv: list[str], caplog: pytest.LogCaptureFixture) -> list[str]:
    """Assert the run exits 1 and return the logged error messages."""
    assert _run(argv, caplog) == 1
    return _messages(caplog, "ERROR")


def _titled(path: Path, title: str) -> bool:
    """Return whether the file's ``head/title`` now holds ``title``."""
    return f"<title>{title}</title>".encode() in path.read_bytes()


# --- Command line interface ---------------------------------------------------


def test_registered_name() -> None:
    """The command is registered as ``build-title``."""
    assert CMD_REGISTRY["build-title"] is BuildTitle


def test_help(run_cli: RunCli) -> None:
    """``build-title -h`` exits 0 and lists targets and both options."""
    result = run_cli("build-title", "-h")
    assert result.returncode == 0
    assert "targets" in result.stdout
    assert "-s, --stdout" in result.stdout
    assert "-n, --no-newline" in result.stdout


def test_no_target_exits_2(run_cli: RunCli) -> None:
    """No Target is an argparse usage error."""
    result = run_cli("build-title")
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()


def test_unknown_option_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """An unrecognized option is a usage error naming it; nothing is written."""
    files = _files(tmp_path, {"a.xhtml": CHAPTER})
    result = run_cli("build-title", "--bogus", str(tmp_path))
    assert result.returncode == 2
    assert "--bogus" in result.stderr
    _assert_unchanged(files)


def test_no_newline_without_stdout_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """``-n`` without ``-s`` is a usage error naming ``--no-newline``."""
    files = _files(tmp_path, {"a.xhtml": CHAPTER})
    result = run_cli("build-title", "-n", str(tmp_path / "a.xhtml"))
    assert result.returncode == 2
    assert "--no-newline" in result.stderr
    _assert_unchanged(files)


def test_stdout_with_two_files_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """``-s`` resolving to two files is a usage error; nothing is written."""
    files = _files(tmp_path, {"a.xhtml": CHAPTER, "b.xhtml": OTHER})
    result = run_cli("build-title", "-s", str(tmp_path))
    assert result.returncode == 2
    assert result.stdout == ""
    assert "usage" in result.stderr.lower()
    _assert_unchanged(files)


def test_missing_targets(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Each missing Target logs one error naming it; nothing is read or written."""
    files = _files(tmp_path, {"ok.xhtml": CHAPTER})
    missing = [str(tmp_path / "a"), str(tmp_path / "b.xhtml")]
    errors = _fails([str(tmp_path / "ok.xhtml"), *missing], caplog)
    assert errors == [f"the target does not exist: {target}." for target in missing]
    assert not _messages(caplog, "DEBUG")
    _assert_unchanged(files)


def test_unsupported_file_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A non-XHTML file Target is skipped with a warning; the run goes on."""
    css, xhtml = _files(tmp_path, {"a.css": CHAPTER, "b.xhtml": CHAPTER})
    assert _run([str(css), str(xhtml)], caplog) == 0
    assert _messages(caplog, "WARNING") == [f"unsupported file skipped: {css}."]
    assert css.read_bytes() == CHAPTER
    assert _titled(xhtml, "Chapitre I")


def test_no_file_found(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A directory of non-XHTML files: one warning, exit 0, no change."""
    files = _files(tmp_path, {"d/a.css": CHAPTER, "d/b.html": CHAPTER})
    assert _run([str(tmp_path / "d")], caplog) == 0
    assert _messages(caplog, "WARNING") == ["no file was found."]
    assert not _messages(caplog, "ERROR")
    _assert_unchanged(files)


def test_dot_directories_pruned(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Dot-named subdirectories are skipped, a dot-named Target is not."""
    a, b = _files(tmp_path, {".t/a.xhtml": CHAPTER, ".t/.git/b.xhtml": CHAPTER})
    assert _run([str(tmp_path / ".t")], caplog) == 0
    assert _messages(caplog, "DEBUG") == [f"building the title of {a}"]
    assert _titled(a, "Chapitre I")
    assert b.read_bytes() == CHAPTER


def test_ordering_and_dedup(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Files are processed once, in ascending resolved-path order."""
    files = _files(
        tmp_path, {"b.xhtml": CHAPTER, "a/z.xhtml": CHAPTER, "a.xhtml": CHAPTER}
    )
    b = tmp_path.resolve() / "b.xhtml"
    assert _run([str(b), str(tmp_path), str(b)], caplog) == 0
    expected = [f"building the title of {path}" for path in sorted(files)]
    assert _messages(caplog, "DEBUG") == expected
    assert [m for m in _messages(caplog, "INFO") if m.startswith("file built")] == [
        f"file built: {path}" for path in sorted(files)
    ]


@pytest.mark.parametrize("verbose", [True, False])
def test_verbose_debug_lines(run_cli: RunCli, tmp_path: Path, verbose: bool) -> None:
    """``-v`` logs one debug line per file in order; without it, none."""
    files = _files(tmp_path, {"b.xhtml": CHAPTER, "a.xhtml": CHAPTER})
    flags = ["-v"] if verbose else []
    result = run_cli(*flags, "build-title", str(tmp_path))
    assert result.returncode == 0
    lines = [
        line
        for line in result.stdout.splitlines()
        if line.startswith("DEBUG - building")
    ]
    expected = [f"DEBUG - building the title of {path}" for path in sorted(files)]
    assert lines == (expected if verbose else [])


# --- --stdout -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "out"), [(["-s"], "Chapitre I\n"), (["-s", "-n"], "Chapitre I")]
)
def test_stdout_output(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    flags: list[str],
    out: str,
) -> None:
    """``-s`` prints the title with a LF, ``-s -n`` without; no file is written."""
    (path,) = _files(tmp_path, {"a.xhtml": CHAPTER}).keys()
    before = path.stat().st_mtime_ns
    assert _run([*flags, str(path)], caplog) == 0
    assert capsys.readouterr().out == out
    assert path.read_bytes() == CHAPTER
    assert path.stat().st_mtime_ns == before


def test_stdout_empty_title_warns_and_prints_empty(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An empty title with ``-s`` warns and prints an empty line."""
    (path,) = _files(tmp_path, {"a.xhtml": EMPTY_RESULT})
    assert _run(["-s", str(path)], caplog) == 0
    assert capsys.readouterr().out == "\n"
    assert _messages(caplog, "WARNING") == [f"{path}: no title element found."]


# --- Warnings -----------------------------------------------------------------


def test_no_head_title_warns(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """No ``head/title``: one warning, file unchanged, exit 0."""
    (path,) = _files(tmp_path, {"a.xhtml": NO_TITLE_ELEMENT})
    assert _run([str(path)], caplog) == 0
    assert _messages(caplog, "WARNING") == [f"{path}: no title element to update."]
    assert path.read_bytes() == NO_TITLE_ELEMENT


def test_empty_title_warns_and_continues(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An empty deduced title warns, leaves the file, and later files are built."""
    a, b = _files(tmp_path, {"a.xhtml": EMPTY_RESULT, "b.xhtml": CHAPTER})
    assert _run([str(tmp_path)], caplog) == 0
    assert _messages(caplog, "WARNING") == [f"{a}: no title element found."]
    assert a.read_bytes() == EMPTY_RESULT
    assert _titled(b, "Chapitre I")


# --- Reading and parsing ------------------------------------------------------


@pytest.mark.parametrize(
    ("bad", "fragment"),
    [
        (b"<p>\xff", "offset 3"),
        (_doc("<p>Oui !"), "not well-formed"),
    ],
    ids=["invalid-utf8", "malformed"],
)
def test_bad_file_stops_and_writes_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, bad: bytes, fragment: str
) -> None:
    """The bad file is the only error; nothing is written, not even ``a``."""
    files = _files(tmp_path, {"a.xhtml": CHAPTER, "b.xhtml": bad, "c.xhtml": b"\xfe"})
    _a, b, c = files
    errors = _fails([str(tmp_path)], caplog)
    assert len(errors) == 1
    assert str(b) in errors[0]
    assert fragment in errors[0]
    assert f"building the title of {c}" not in _messages(caplog, "DEBUG")
    assert not _messages(caplog, "INFO")
    _assert_unchanged(files)


# --- Writing files ------------------------------------------------------------


def test_unchanged_file_keeps_mtime(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A file already titled is not written: bytes and mtime stay the same."""
    (path,) = _files(tmp_path, {"a.xhtml": CHAPTER})
    assert _run([str(path)], caplog) == 0
    built = path.read_bytes()
    os.utime(path, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
    before = path.stat().st_mtime_ns
    caplog.clear()
    assert _run([str(path)], caplog) == 0
    assert path.stat().st_mtime_ns == before
    assert path.read_bytes() == built
    assert _messages(caplog, "INFO") == ["no file needed changes."]


def test_write_failure_on_second_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed replace stops the run, logs the rewritten list, leaves no temp."""
    files = _files(
        tmp_path, {"a.xhtml": CHAPTER, "b.xhtml": CHAPTER, "c.xhtml": CHAPTER}
    )
    a, b, c = files
    original = os.replace

    def replace(src: str, dst: str | Path) -> None:
        """Fail when replacing ``b``."""
        if Path(dst) == b:
            raise OSError(28, "No space left on device")
        original(src, dst)

    monkeypatch.setattr(file_io.os, "replace", replace)
    errors = _fails([str(tmp_path)], caplog)
    assert errors == [f"cannot write {b}: No space left on device."]
    assert _messages(caplog, "WARNING") == [f"files already rewritten: {a}."]
    assert not _messages(caplog, "INFO")
    assert _titled(a, "Chapitre I")
    _assert_unchanged({b: CHAPTER, c: CHAPTER})
    assert sorted(tmp_path.resolve().iterdir()) == [a, b, c]


def test_write_failure_on_first_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed first replace states that no file was rewritten."""
    files = _files(tmp_path, {"a.xhtml": CHAPTER})

    def replace(src: str, dst: str | Path) -> None:
        """Always fail."""
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(file_io.os, "replace", replace)
    assert len(_fails([str(tmp_path)], caplog)) == 1
    assert _messages(caplog, "WARNING") == ["no file was rewritten."]
    _assert_unchanged(files)
    assert sorted(tmp_path.resolve().iterdir()) == list(files)


# --- Output channel -----------------------------------------------------------


def test_print_only_on_stdout_path() -> None:
    """The command never calls ``print``; only the ``-s`` path writes to stdout."""
    text = SRC.read_text(encoding="utf-8")
    assert "print(" not in text
    assert text.count("sys.stdout.write(") == 1


# --- Property 4 ---------------------------------------------------------------

_WORDS = st.text(alphabet="abcdéxyz ", min_size=1, max_size=12).filter(
    lambda s: s.strip() != ""
)
_PRIOR_TITLE = (
    st.builds("<title>{}<i>{}</i>{}</title>".format, _WORDS, _WORDS, _WORDS)
    | st.builds("<title>{}</title>".format, _WORDS)
    | st.just("<title/>")
)


# Feature: build-commands, Property 4: Writing a title is idempotent and touches only title elements  # noqa: E501
@settings(max_examples=100, deadline=None)
@given(
    heading=_WORDS.map(str.strip),
    titles=st.lists(_PRIOR_TITLE, max_size=3),
    extra=st.sampled_from(["", "<meta charset='utf-8'/>"]),
)
def test_property_write_idempotent_touches_only_titles(
    heading: str, titles: list[str], extra: str
) -> None:
    """Validates: Requirements 5.1, 5.4, 5.5."""
    source = _doc(
        f"<section><h2>{heading}</h2><p>Texte.</p></section>",
        head=extra + "".join(titles),
    )
    with tempfile.TemporaryDirectory() as tmp:
        (path,) = _files(Path(tmp), {"a.xhtml": source})
        assert _main([str(path)]) == 0
        built = path.read_bytes()
        root = etree.fromstring(built)
        found = root.xpath("//x:head/x:title", namespaces={"x": XHTML})
        assert len(found) == len(titles)
        for element in found:
            assert element.text == " ".join(heading.split())
            assert len(element) == 0
        # Nothing but title content changed: blank every title on both sides.
        assert _blank_titles(built) == _blank_titles(source)
        # Second run: no change at all.
        os.utime(path, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
        before = path.stat().st_mtime_ns
        assert _main([str(path)]) == 0
        assert path.read_bytes() == built
        assert path.stat().st_mtime_ns == before


def _blank_titles(data: bytes) -> bytes:
    """Return the formatted document with every ``head/title`` emptied."""
    path = Path("x.xhtml")
    tree = parse_markup(data.decode(), path=path, ns="build-title")
    for element in tree.getroot().xpath("//x:head/x:title", namespaces={"x": XHTML}):
        for child in list(element):
            element.remove(child)
        element.text = None
    return format_tree(tree, path=path, ns="build-title").encode()
