# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the semanticate command (CLI layer)."""

import json
import logging
import os
import re
import socket
import stat
import string
from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from edition_tools.commands import semanticate as module
from edition_tools.commands.clef_command import CMD_REGISTRY
from edition_tools.commands.semanticate import Semanticate
from edition_tools.lib import cleaner, semanticator
from edition_tools.lib import files as file_io

RunCli = Callable[..., CompletedProcess[str]]

SRC = Path(module.__file__)
ROMAN = b'<span epub:type="z3998:roman">XIV</span>'


def _doc(body: str, root: str = ' xml:lang="fr"', body_attrs: str = "") -> bytes:
    """Return an XHTML file whose ``body`` content starts on line 5."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml"{root}>\n'
        f"<head><title>T</title></head>\n<body{body_attrs}>\n{body}\n</body>\n</html>\n"
    ).encode()


MESSY = _doc("<p>Louis XIV régna.</p>")
PLAIN = _doc("<p>Bonjour.</p>")
EPUB = ' xml:lang="fr" xmlns:epub="http://www.idpf.org/2007/ops"'
IGNORED = _doc("<p>Louis XIV régna.</p>", root=EPUB, body_attrs=' epub:type="imprint"')


def _main(argv: list[str]) -> int:
    """Run the command in-process and return its exit status (0 on success)."""
    args = Semanticate().build_parser(ArgumentParser()).parse_args(argv)
    try:
        Semanticate().main(args)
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


def _semanticated(path: Path) -> bool:
    """Return whether the file now holds the wrapped ``XIV``."""
    return ROMAN in path.read_bytes()


# --- Command line interface ---------------------------------------------------


def test_registered_name() -> None:
    """The command is registered as ``semanticate``."""
    assert CMD_REGISTRY["semanticate"] is Semanticate


def test_help(run_cli: RunCli, tmp_path: Path) -> None:
    """``semanticate -h`` exits 0, lists ``targets`` and changes nothing."""
    files = _files(tmp_path, {"a.xhtml": MESSY})
    result = run_cli("semanticate", "-h")
    assert result.returncode == 0
    assert "targets" in result.stdout
    _assert_unchanged(files)


def test_no_target_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """No Target is an argparse usage error and changes nothing."""
    files = _files(tmp_path, {"a.xhtml": MESSY})
    result = run_cli("semanticate")
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()
    _assert_unchanged(files)


def test_unknown_option_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """An unknown option is a usage error naming it; nothing is written."""
    files = _files(tmp_path, {"a.xhtml": MESSY})
    result = run_cli("semanticate", "--dry-run", str(tmp_path))
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()
    assert "--dry-run" in result.stderr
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
    assert _semanticated(xhtml)


def test_no_file_found(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Only a directory of non-XHTML files: one warning, exit 0, no change."""
    files = _files(tmp_path, {"d/a.css": MESSY, "d/b.html": MESSY})
    assert _run([str(tmp_path / "d")], caplog) == 0
    assert _messages(caplog, "WARNING") == ["no file to semanticate was found."]
    assert not _messages(caplog, "ERROR")
    _assert_unchanged(files)


@pytest.mark.parametrize("verbose", [True, False])
def test_verbose_debug_lines(run_cli: RunCli, tmp_path: Path, verbose: bool) -> None:
    """``-v`` logs one debug line per file in order; without it, none."""
    files = _files(tmp_path, {"b.xhtml": PLAIN, "a/z.xhtml": PLAIN, "a.xhtml": PLAIN})
    flags = ["-v"] if verbose else []
    result = run_cli(*flags, "semanticate", str(tmp_path))
    assert result.returncode == 0
    lines = [
        line
        for line in result.stdout.splitlines()
        if line.startswith("DEBUG - semanticating")
    ]
    expected = [f"DEBUG - semanticating {path}" for path in sorted(files)]
    assert lines == (expected if verbose else [])


def test_directory_walk_skips_silently(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Non-XHTML files under a directory are skipped without a warning."""
    files = _files(tmp_path, {"a.css": MESSY, "b.xhtml": MESSY, "c.txt": MESSY})
    css, xhtml, txt = files
    assert _run([str(tmp_path)], caplog) == 0
    assert not _messages(caplog, "WARNING")
    assert _messages(caplog, "DEBUG") == [f"semanticating {xhtml}"]
    assert _semanticated(xhtml)
    _assert_unchanged({css: MESSY, txt: MESSY})


def test_duplicate_target_processed_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A file given directly and through its parent is processed once."""
    (path,) = _files(tmp_path, {"a.xhtml": MESSY})
    assert _run([str(path), str(tmp_path)], caplog) == 0
    assert _messages(caplog, "DEBUG") == [f"semanticating {path}"]
    assert _messages(caplog, "INFO") == [f"file semanticated: {path}"]


def test_dot_directories_pruned(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Dot-named subdirectories are skipped, a dot-named Target is not."""
    files = _files(tmp_path, {".target/a.xhtml": MESSY, ".target/.git/b.xhtml": MESSY})
    a, b = files
    assert _run([str(tmp_path / ".target")], caplog) == 0
    assert _messages(caplog, "DEBUG") == [f"semanticating {a}"]
    assert _semanticated(a)
    _assert_unchanged({b: MESSY})


# --- Reading, parsing and Ignored_Files ---------------------------------------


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
        (b" \n\t", "not well-formed"),
        (_doc("<p>Louis XIV"), "line 6"),
        (_doc("<p>Louis XIV", root=EPUB, body_attrs=' epub:type="toc"'), "line 6"),
    ],
    ids=["invalid-utf8", "empty", "whitespace", "malformed", "malformed-ignored"],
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
    assert f"semanticating {c}" not in _messages(caplog, "DEBUG")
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
    assert _semanticated(path)


def test_ignored_file_skipped(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """An Ignored_File keeps bytes and mtime and logs one skip debug line."""
    files = _files(tmp_path, {"a.xhtml": IGNORED, "b.xhtml": MESSY})
    a, b = files
    os.utime(a, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
    before = a.stat().st_mtime_ns
    assert _run([str(tmp_path)], caplog) == 0
    skips = [m for m in _messages(caplog, "DEBUG") if m.startswith("skipping")]
    assert len(skips) == 1
    assert str(a) in skips[0]
    assert a.stat().st_mtime_ns == before
    _assert_unchanged({a: IGNORED})
    assert _messages(caplog, "INFO") == [f"file semanticated: {b}"]


def test_ignored_skip_line_needs_verbose(run_cli: RunCli, tmp_path: Path) -> None:
    """The skip line appears under ``-v`` and not without it."""
    (path,) = _files(tmp_path, {"a.xhtml": IGNORED})
    quiet = run_cli("semanticate", str(path))
    verbose = run_cli("-v", "semanticate", str(path))
    assert quiet.returncode == verbose.returncode == 0
    assert "skipping" not in quiet.stdout + quiet.stderr
    assert f"DEBUG - skipping {path}" in verbose.stdout
    assert path.read_bytes() == IGNORED


def test_no_language_root_left_unwritten(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A root without language warns, stays unwritten; later files are processed."""
    files = _files(
        tmp_path, {"a.xhtml": _doc("<p>Louis XIV.</p>", root=""), "b.xhtml": MESSY}
    )
    a, b = files
    assert _run([str(tmp_path)], caplog) == 0
    warnings = _messages(caplog, "WARNING")
    assert len(warnings) == 1
    assert str(a) in warnings[0]
    _assert_unchanged({a: files[a]})
    assert _semanticated(b)


def test_conflicting_root_language_uses_xml_lang(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``xml:lang`` and ``lang`` disagree: one warning, ``xml:lang`` rules apply."""
    root = ' xml:lang="fr" lang="de"'
    (path,) = _files(tmp_path, {"a.xhtml": _doc("<p>Louis XIV régna.</p>", root)})
    assert _run([str(path)], caplog) == 0
    warnings = _messages(caplog, "WARNING")
    assert len(warnings) == 1
    assert str(path) in warnings[0]
    assert '"fr"' in warnings[0]
    assert '"de"' in warnings[0]
    assert _semanticated(path)


def test_no_body_left_unwritten(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A file without an XHTML ``body`` warns, stays unwritten; the run goes on."""
    nobody = (
        b'<?xml version="1.0" encoding="utf-8"?>\n'
        b'<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="fr">\n'
        b"<head><title>Louis XIV</title></head>\n</html>\n"
    )
    files = _files(tmp_path, {"a.xhtml": nobody, "b.xhtml": MESSY})
    a, b = files
    assert _run([str(tmp_path)], caplog) == 0
    assert _messages(caplog, "WARNING") == [
        f"{a} has no XHTML body element: file left unchanged."
    ]
    _assert_unchanged({a: nobody})
    assert _semanticated(b)


def test_epub_prefix_bound_elsewhere(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """``epub`` bound to another namespace: one error, zero files written."""
    bad = _doc("<p>Louis XIV.</p>", root=' xml:lang="fr" xmlns:epub="urn:x"')
    files = _files(tmp_path, {"a.xhtml": MESSY, "b.xhtml": bad, "c.xhtml": MESSY})
    _a, b, _c = files
    errors = _fails([str(tmp_path)], caplog)
    ops = "http://www.idpf.org/2007/ops"
    assert errors == [f"{b}: the epub prefix is bound to urn:x instead of {ops}."]
    assert not _messages(caplog, "INFO")
    _assert_unchanged(files)


# --- Writing files ------------------------------------------------------------


def test_unchanged_file_keeps_mtime(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """No semantic change: not written, even though not in Formatted_Output."""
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
    """One info line per rewritten file, in order; mode kept, no stray file."""
    files = _files(tmp_path, {"a.xhtml": MESSY, "b.xhtml": PLAIN, "c.xhtml": MESSY})
    a, b, c = files
    a.chmod(0o640)
    assert _run([str(tmp_path)], caplog) == 0
    assert _messages(caplog, "INFO") == [
        f"file semanticated: {a}",
        f"file semanticated: {c}",
    ]
    assert b.read_bytes() == PLAIN
    if os.name != "nt":  # Windows only keeps the read-only bit (0o666/0o444)
        assert stat.S_IMODE(a.stat().st_mode) == 0o640
    assert sorted(tmp_path.resolve().iterdir()) == [a, b, c]
    text = a.read_text(encoding="utf-8")
    assert text == cleaner.format_markup(text, path=a)
    assert _semanticated(a)
    assert _semanticated(c)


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
    assert _semanticated(a)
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


# --- Output channel -----------------------------------------------------------


def test_no_print_call() -> None:
    """The command and the Semanticator never call ``print``."""
    for path in (SRC, Path(semanticator.__file__)):
        assert "print(" not in path.read_text(encoding="utf-8"), path


# --- Locales ------------------------------------------------------------------
# Keys raised by lib/cleaner.py and lib/typographer.py helpers with
# ``ns="semanticate"``.
SHARED_KEYS = {
    "error.read",
    "error.invalid-utf8",
    "error.parse",
    "error.entity",
    "error.duplicate-attribute",
    "error.write",
    "warning.no-language",
    "warning.language-conflict",
}


def _locale(lang: str) -> dict[str, str]:
    """Return the ``semanticate`` namespace of ``locales/<lang>.json``."""
    path = SRC.parent.parent / "locales" / f"{lang}.json"
    return json.loads(path.read_text(encoding="utf-8"))["semanticate"]


def _placeholders(text: str) -> set[str]:
    """Return the named placeholders of a format string."""
    return {field for _, field, _, _ in string.Formatter().parse(text) if field}


def test_keys_and_placeholders_match() -> None:
    """Every key is in both locales, non-empty, with the same placeholders."""
    pattern = re.compile(r"""\b_\(\s*["']([^"']+)["']""")
    used = set(SHARED_KEYS)
    for path in (SRC, Path(semanticator.__file__)):
        used |= set(pattern.findall(path.read_text(encoding="utf-8")))
    assert {"description.short", "targets.help", "error.epub-prefix"} <= used
    en, fr = _locale("en"), _locale("fr")
    assert used <= set(en), sorted(used - set(en))
    assert set(en) == set(fr), sorted(set(en) ^ set(fr))
    for key in sorted(en):
        assert en[key].strip(), f"en.json: empty semanticate.{key}"
        assert fr[key].strip(), f"fr.json: empty semanticate.{key}"
        assert _placeholders(en[key]) == _placeholders(fr[key]), key


# --- create-draft round trip --------------------------------------------------


def test_create_draft_twice_idempotent(run_cli: RunCli, tmp_path: Path) -> None:
    """Semanticate a fresh French draft twice: the second run changes nothing."""
    created = run_cli(
        "create-draft",
        "--author",
        "Jules Verne",
        "--title",
        "Le Tour du monde",
        "--language",
        "fr",
        "--output-dir",
        str(tmp_path),
    )
    assert created.returncode == 0, created.stderr
    first = run_cli("semanticate", str(tmp_path))
    assert first.returncode == 0, first.stdout + first.stderr
    assert "ERROR" not in first.stdout + first.stderr
    after = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert after
    second = run_cli("semanticate", str(tmp_path))
    assert second.returncode == 0, second.stdout + second.stderr
    assert "no file needed changes." in second.stdout + second.stderr
    assert {p for p in tmp_path.rglob("*") if p.is_file()} == set(after)
    _assert_unchanged(after)
