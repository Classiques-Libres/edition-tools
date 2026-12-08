# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the typogrify command (CLI layer)."""

import json
import logging
import os
import re
import socket
import string
from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from edition_tools.commands import typogrify as module
from edition_tools.commands.clef_command import CMD_REGISTRY
from edition_tools.commands.typogrify import Typogrify
from edition_tools.lib import cleaner, typographer
from edition_tools.lib import files as file_io

RunCli = Callable[..., CompletedProcess[str]]

SRC = Path(module.__file__)
NNBSP = "\u202f"


def _doc(body: str, root: str = ' xml:lang="fr"') -> bytes:
    """Return an XHTML file whose ``body`` content starts on line 5."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml"{root}>\n'
        f"<head><title>T</title></head>\n<body>\n{body}\n</body>\n</html>\n"
    ).encode()


MESSY = _doc("<p>Oui !</p>")
PLAIN = _doc("<p>Bonjour.</p>")


def _main(argv: list[str]) -> int:
    """Run the command in-process and return its exit status (0 on success)."""
    args = Typogrify().build_parser(ArgumentParser()).parse_args(argv)
    try:
        Typogrify().main(args)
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


def _typogrified(path: Path) -> bool:
    """Return whether the file now holds the typogrified ``Oui !``."""
    return f"Oui{NNBSP}!".encode() in path.read_bytes()


# --- Command line interface ---------------------------------------------------


def test_registered_name() -> None:
    """The command is registered as ``typogrify``."""
    assert CMD_REGISTRY["typogrify"] is Typogrify


def test_help(run_cli: RunCli, tmp_path: Path) -> None:
    """``typogrify -h`` exits 0, lists the options and changes nothing."""
    files = _files(tmp_path, {"a.xhtml": MESSY})
    result = run_cli("typogrify", "-h")
    assert result.returncode == 0
    assert "targets" in result.stdout
    assert "-n, --no-quotes" in result.stdout
    _assert_unchanged(files)


def test_no_target_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """No Target is an argparse usage error and changes nothing."""
    files = _files(tmp_path, {"a.xhtml": MESSY})
    result = run_cli("typogrify")
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()
    _assert_unchanged(files)


def test_missing_targets(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Each missing Target logs one error naming it; nothing is read or written."""
    files = _files(tmp_path, {"ok.xhtml": MESSY})
    missing = [str(tmp_path / "a"), str(tmp_path / "b.xhtml")]
    errors = _fails([str(tmp_path / "ok.xhtml"), *missing], caplog)
    assert errors == [f"the target does not exist: {target}." for target in missing]
    assert not _messages(caplog, "DEBUG")
    _assert_unchanged(files)


def test_unsupported_file_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A non-XHTML file Target is skipped with a warning; the run goes on."""
    files = _files(tmp_path, {"a.css": MESSY, "b.xhtml": MESSY})
    css, xhtml = files
    assert _run([str(css), str(xhtml)], caplog) == 0
    assert _messages(caplog, "WARNING") == [f"unsupported file skipped: {css}."]
    assert css.read_bytes() == MESSY
    assert _typogrified(xhtml)


def test_no_file_found(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Only a directory of non-XHTML files: one warning, exit 0, no change."""
    files = _files(tmp_path, {"d/a.css": MESSY, "d/b.html": MESSY})
    assert _run([str(tmp_path / "d")], caplog) == 0
    assert _messages(caplog, "WARNING") == ["no file to typogrify was found."]
    assert not _messages(caplog, "ERROR")
    _assert_unchanged(files)


@pytest.mark.parametrize("verbose", [True, False])
def test_verbose_debug_lines(run_cli: RunCli, tmp_path: Path, verbose: bool) -> None:
    """``-v`` logs one debug line per file in order; without it, none."""
    files = _files(tmp_path, {"b.xhtml": PLAIN, "a/z.xhtml": PLAIN, "a.xhtml": PLAIN})
    flags = ["-v"] if verbose else []
    result = run_cli(*flags, "typogrify", str(tmp_path))
    assert result.returncode == 0
    lines = [
        line
        for line in result.stdout.splitlines()
        if line.startswith("DEBUG - typogrifying")
    ]
    expected = [f"DEBUG - typogrifying {path}" for path in sorted(files)]
    assert lines == (expected if verbose else [])


def test_duplicate_target_processed_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A file given directly and through its parent is processed once."""
    (path,) = _files(tmp_path, {"a.xhtml": MESSY})
    assert _run([str(path), str(tmp_path)], caplog) == 0
    assert _messages(caplog, "DEBUG") == [f"typogrifying {path}"]
    assert _messages(caplog, "INFO") == [f"file typogrified: {path}"]


def test_dot_directories_pruned(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Dot-named subdirectories are skipped, a dot-named Target is not."""
    files = _files(tmp_path, {".target/a.xhtml": MESSY, ".target/.git/b.xhtml": MESSY})
    a, b = files
    assert _run([str(tmp_path / ".target")], caplog) == 0
    assert _messages(caplog, "DEBUG") == [f"typogrifying {a}"]
    assert _typogrified(a)
    _assert_unchanged({b: MESSY})


# --- Reading and parsing ------------------------------------------------------


def test_unreadable_file_first_failure_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unreadable file is the only error, even if a later file is invalid."""
    files = _files(tmp_path, {"a.xhtml": MESSY, "b.xhtml": MESSY, "c.xhtml": b"\xff"})
    _a, b, _c = files
    original = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        """Deny access to ``b`` only."""
        if self == b:
            raise PermissionError(13, "Permission denied", str(self))
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    errors = _fails([str(tmp_path)], caplog)
    monkeypatch.undo()
    assert errors == [f"cannot read {b}: Permission denied."]
    _assert_unchanged(files)


@pytest.mark.parametrize(
    ("bad", "fragment"),
    [
        (b"<p>\xff", "offset 3"),
        (b"", "not well-formed"),
        (_doc("<p>Oui !"), "line 6"),
    ],
    ids=["invalid-utf8", "empty", "malformed"],
)
def test_bad_second_file_stops_and_writes_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, bad: bytes, fragment: str
) -> None:
    """The first bad file is the only error; nothing is written, not even ``a``."""
    files = _files(tmp_path, {"a.xhtml": MESSY, "b.xhtml": bad, "c.xhtml": b"\xfe"})
    _a, b, c = files
    errors = _fails([str(tmp_path)], caplog)
    assert len(errors) == 1
    assert str(b) in errors[0]
    assert fragment in errors[0]
    assert f"typogrifying {c}" not in _messages(caplog, "DEBUG")
    assert not _messages(caplog, "INFO")
    _assert_unchanged(files)


def test_external_dtd_not_fetched(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A DOCTYPE naming a remote DTD opens no socket; the file is processed."""

    def refuse(*args: object, **kwargs: object) -> None:
        """Refuse to open a socket."""
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", refuse)
    doctype = (
        b'<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
        b'"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd">\n'
    )
    head, rest = MESSY.split(b"\n", 1)
    (path,) = _files(tmp_path, {"a.xhtml": head + b"\n" + doctype + rest})
    assert _run([str(path)], caplog) == 0
    assert not _messages(caplog, "ERROR")
    assert _typogrified(path)


def test_duplicate_attribute_serialization_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``ID`` and ``id`` on one changed element fail at serialization; no write."""
    files = _files(
        tmp_path,
        {"a.xhtml": MESSY, "b.xhtml": _doc('<p ID="x" id="y">Oui !</p>')},
    )
    _a, b = files
    errors = _fails([str(tmp_path)], caplog)
    assert errors == [f"{b}, line 5: duplicate attribute id once lower-cased."]
    _assert_unchanged(files)


def test_no_language_root_left_unwritten(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A root without language warns, stays unwritten; later files are processed."""
    files = _files(
        tmp_path, {"a.xhtml": _doc("<p>Oui !</p>", root=""), "b.xhtml": MESSY}
    )
    a, b = files
    assert _run([str(tmp_path)], caplog) == 0
    assert len(_messages(caplog, "WARNING")) == 1
    assert str(a) in _messages(caplog, "WARNING")[0]
    _assert_unchanged({a: files[a]})
    assert _typogrified(b)


# --- Writing files ------------------------------------------------------------


def test_unchanged_file_keeps_mtime(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """No typography change: not written, even though not in Formatted_Output."""
    (path,) = _files(tmp_path, {"a.xhtml": PLAIN})
    os.utime(path, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
    before = path.stat().st_mtime_ns
    assert _run([str(path)], caplog) == 0
    assert path.stat().st_mtime_ns == before
    assert path.read_bytes() == PLAIN
    assert _messages(caplog, "INFO") == ["no file needed changes."]


def test_info_line_per_rewritten_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """One info line per rewritten file, in order; written as Formatted_Output."""
    files = _files(tmp_path, {"a.xhtml": MESSY, "b.xhtml": PLAIN, "c.xhtml": MESSY})
    a, b, c = files
    assert _run([str(tmp_path)], caplog) == 0
    assert _messages(caplog, "INFO") == [
        f"file typogrified: {a}",
        f"file typogrified: {c}",
    ]
    assert b.read_bytes() == PLAIN
    text = a.read_text(encoding="utf-8")
    assert text == cleaner.format_markup(text, path=a)


def test_write_failure_on_second_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed replace stops the run, logs the rewritten list, leaves no temp."""
    files = _files(tmp_path, {"a.xhtml": MESSY, "b.xhtml": MESSY, "c.xhtml": MESSY})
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
    assert _typogrified(a)
    _assert_unchanged({b: MESSY, c: MESSY})
    assert sorted(tmp_path.resolve().iterdir()) == [a, b, c]


def test_write_failure_on_first_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed first replace states that no file was rewritten."""
    files = _files(tmp_path, {"a.xhtml": MESSY})

    def replace(src: str, dst: str | Path) -> None:
        """Always fail."""
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(file_io.os, "replace", replace)
    assert len(_fails([str(tmp_path)], caplog)) == 1
    assert _messages(caplog, "WARNING") == ["no file was rewritten."]
    _assert_unchanged(files)
    assert sorted(tmp_path.resolve().iterdir()) == list(files)


# --- Quotes -------------------------------------------------------------------


def test_odd_quotes_warn_with_line(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Odd straight quotes: one warning with the line, other rules apply, exit 0."""
    (path,) = _files(tmp_path, {"a.xhtml": _doc('<p>a</p>\n<p>Il dit "oui !</p>')})
    assert _run([str(path)], caplog) == 0
    assert _messages(caplog, "WARNING") == [
        f"{path}, line 6: odd number of straight double quotes in the paragraph."
    ]
    assert f'Il dit "oui{NNBSP}!'.encode() in path.read_bytes()
    assert _messages(caplog, "INFO") == [f"file typogrified: {path}"]


def test_no_quotes_flag(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """``-n`` keeps straight quotes and apostrophes, logs no odd-quote warning."""
    body = '<p>Il dit "oui" !</p>\n<p>L\'ami "seul.</p>'
    (path,) = _files(tmp_path, {"a.xhtml": _doc(body)})
    assert _run(["-n", str(path)], caplog) == 0
    assert not _messages(caplog, "WARNING")
    data = path.read_bytes().decode()
    assert f'Il dit "oui"{NNBSP}!' in data
    assert "L'ami \"seul." in data


def test_second_run_rewrites_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A second run on a French project rewrites zero files and exits 0."""
    body = (
        "<p>-- Bonjour, dit-il ; \"viens\" : c'est l'heure !</p>\n"
        "<p>Le 1er chapitre... et le 2e -- enfin -- l'oeuvre.</p>"
    )
    files = _files(tmp_path, {"a.xhtml": _doc(body), "b/c.xhtml": MESSY})
    assert _run([str(tmp_path)], caplog) == 0
    assert len(_messages(caplog, "INFO")) == len(files)
    after = {path: path.read_bytes() for path in files}
    caplog.clear()
    assert _run([str(tmp_path)], caplog) == 0
    assert _messages(caplog, "INFO") == ["no file needed changes."]
    _assert_unchanged(after)


# --- Output channel -----------------------------------------------------------


def test_no_print_call() -> None:
    """The command and the Typographer never call ``print``."""
    for path in (SRC, Path(typographer.__file__)):
        assert "print(" not in path.read_text(encoding="utf-8"), path


# --- Locales ------------------------------------------------------------------
# Keys raised by lib/cleaner.py helpers when called with ``ns="typogrify"``.
CLEANER_KEYS = {
    "error.read",
    "error.invalid-utf8",
    "error.parse",
    "error.entity",
    "error.duplicate-attribute",
    "error.write",
}


def _locale(lang: str) -> dict[str, str]:
    """Return the ``typogrify`` namespace of ``locales/<lang>.json``."""
    path = SRC.parent.parent / "locales" / f"{lang}.json"
    return json.loads(path.read_text(encoding="utf-8"))["typogrify"]


def _placeholders(text: str) -> set[str]:
    """Return the named placeholders of a format string."""
    return {field for _, field, _, _ in string.Formatter().parse(text) if field}


def test_keys_and_placeholders_match() -> None:
    """Every used key exists in both locales, with the same placeholders."""
    pattern = re.compile(r"""\b_\(\s*["']([^"']+)["']""")
    used = set(CLEANER_KEYS)
    for path in (SRC, Path(typographer.__file__)):
        used |= set(pattern.findall(path.read_text(encoding="utf-8")))
    assert {"description.short", "no-quotes.help", "warning.odd-quotes"} <= used
    en, fr = _locale("en"), _locale("fr")
    for key in sorted(used):
        assert key in en, f"en.json: missing typogrify.{key}"
        assert key in fr, f"fr.json: missing typogrify.{key}"
        assert _placeholders(en[key]) == _placeholders(fr[key]), key


# --- create-draft round trip --------------------------------------------------


@pytest.mark.parametrize("language", ["fr", "en"])
def test_create_draft_round_trip(
    run_cli: RunCli, tmp_path: Path, language: str
) -> None:
    """A fresh create-draft project (clean values) is left byte-identical."""
    created = run_cli(
        "create-draft",
        "--author",
        "Jules Verne",
        "--title",
        "Le Tour du monde",
        "--language",
        language,
        "--output-dir",
        str(tmp_path),
    )
    assert created.returncode == 0, created.stderr
    before = {path: path.read_bytes() for path in tmp_path.rglob("*.xhtml")}
    assert before
    result = run_cli("typogrify", str(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ERROR" not in result.stdout + result.stderr
    for path, data in before.items():
        assert path.read_bytes() == data, path
