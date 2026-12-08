# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the clean command (CLI layer)."""

import copy
import json
import logging
import os
import re
import string
from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from edition_tools.commands import clean as module
from edition_tools.commands.clean import Clean
from edition_tools.commands.clef_command import CMD_REGISTRY
from edition_tools.i18n import LOCALES, I18n
from edition_tools.lib import batch, cleaner, css_formatter
from edition_tools.lib import files as file_io

RunCli = Callable[..., CompletedProcess[str]]

SRC = Path(module.__file__)
LIB_SRCS = (
    Path(cleaner.__file__),
    Path(css_formatter.__file__),
    Path(file_io.__file__),
)
LOCALES_DIR = SRC.parent.parent / "locales"
MESSY = b"p{color:red}"
CLEAN = b"p {\n\tcolor: red;\n}\n"


def _main(argv: list[str]) -> int:
    """Run the command in-process and return its exit status (0 on success)."""
    args = Clean().build_parser(ArgumentParser()).parse_args(argv)
    try:
        Clean().main(args)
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


def _fails(argv: list[str], caplog: pytest.LogCaptureFixture) -> list[str]:
    """Assert the run exits 1 and return the logged error messages."""
    with caplog.at_level(logging.DEBUG):
        assert _main(argv) == 1
    return _messages(caplog, "ERROR")


# --- Command line interface ---------------------------------------------------


def test_registered_name() -> None:
    """The command is registered as ``clean``."""
    assert CMD_REGISTRY["clean"] is Clean


def test_help(run_cli: RunCli) -> None:
    """``clean -h`` exits 0 and documents the targets and every suffix."""
    result = run_cli("clean", "-h")
    assert result.returncode == 0
    assert "targets" in result.stdout
    for suffix in (".xhtml", ".svg", ".opf", ".ncx", ".xml", ".css"):
        assert suffix in result.stdout


def test_no_target_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """``clean`` with no Target is an argparse usage error and changes nothing."""
    files = _files(tmp_path, {"a.css": MESSY})
    result = run_cli("clean")
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()
    _assert_unchanged(files)


@pytest.mark.parametrize("names", [["a"], ["a", "b.css", "c"]])
def test_missing_targets(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, names: list[str]
) -> None:
    """Each missing Target logs one error naming it; nothing is read or written."""
    files = _files(tmp_path, {"ok.css": MESSY})
    missing = [str(tmp_path / name) for name in names]
    errors = _fails([str(tmp_path / "ok.css"), *missing], caplog)
    assert len(errors) == len(missing)
    for error, target in zip(errors, missing, strict=True):
        assert target in error
    assert not _messages(caplog, "DEBUG")
    _assert_unchanged(files)


def test_unsupported_file_warns(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A non-Supported_File Target is skipped with a warning; the run goes on."""
    files = _files(tmp_path, {"notes.txt": MESSY, "a.css": MESSY})
    txt, css = files
    with caplog.at_level(logging.INFO):
        assert _main([str(txt), str(css)]) == 0
    warnings = _messages(caplog, "WARNING")
    assert len(warnings) == 1
    assert str(txt) in warnings[0]
    assert txt.read_bytes() == MESSY
    assert css.read_bytes() == CLEAN


def test_no_file_found(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Only empty directories and unsupported files: one warning, exit 0."""
    files = _files(tmp_path, {"notes.txt": MESSY})
    (tmp_path / "empty").mkdir()
    with caplog.at_level(logging.INFO):
        assert _main([str(tmp_path / "empty"), str(tmp_path / "notes.txt")]) == 0
    warnings = _messages(caplog, "WARNING")
    assert warnings[-1] == I18n("clean", "en").gettranslation("warning.no-files")
    _assert_unchanged(files)


@pytest.mark.parametrize("verbose", [True, False])
def test_verbose_debug_lines(run_cli: RunCli, tmp_path: Path, verbose: bool) -> None:
    """``-v`` logs one debug line per file in order; without it, none."""
    files = _files(tmp_path, {"b.css": CLEAN, "a/z.xhtml": b"<html/>", "a.css": CLEAN})
    flags = ["-v"] if verbose else []
    result = run_cli(*flags, "clean", str(tmp_path))
    assert result.returncode == 0
    lines = [
        line for line in result.stdout.splitlines() if line.startswith("DEBUG - clean")
    ]
    expected = [f"DEBUG - cleaning {path}" for path in sorted(files)]
    assert lines == (expected if verbose else [])


# --- Reading and writing ------------------------------------------------------


@pytest.mark.parametrize(
    "stored", [b"\xef\xbb\xbf" + CLEAN, CLEAN.replace(b"\n", b"\r\n")]
)
def test_bom_or_crlf_only_difference_rewritten(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, stored: bytes
) -> None:
    """A file differing only by a BOM or CR characters is rewritten."""
    (path,) = _files(tmp_path, {"a.css": stored})
    with caplog.at_level(logging.INFO):
        assert _main([str(path)]) == 0
    assert path.read_bytes() == CLEAN
    assert _messages(caplog, "INFO") == [f"file cleaned: {path}"]


def test_unchanged_file_keeps_mtime(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A file already clean is not written: same bytes, same mtime, no info."""
    (path,) = _files(tmp_path, {"a.css": CLEAN})
    os.utime(path, ns=(1_000_000_000_000_000_000, 1_000_000_000_000_000_000))
    before = path.stat().st_mtime_ns
    with caplog.at_level(logging.INFO):
        assert _main([str(path)]) == 0
    assert path.stat().st_mtime_ns == before
    assert path.read_bytes() == CLEAN
    assert not _messages(caplog, "INFO")


def test_info_line_per_rewritten_file_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """One info line per rewritten file, in order; none for unchanged files."""
    files = _files(tmp_path, {"a.css": MESSY, "b.css": CLEAN, "c.css": MESSY})
    a, _b, c = files
    with caplog.at_level(logging.INFO):
        assert _main([str(tmp_path)]) == 0
    assert _messages(caplog, "INFO") == [f"file cleaned: {a}", f"file cleaned: {c}"]


def test_unreadable_file_first_failure_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unreadable file is the only error, even if a later file is invalid."""
    files = _files(tmp_path, {"a.css": MESSY, "b.css": MESSY, "c.css": b"\xff"})
    _a, b, _c = files
    original = Path.read_bytes

    def read_bytes(self: Path) -> bytes:
        """Deny access to ``b`` only."""
        if self == b:
            raise PermissionError(13, "Permission denied", str(self))
        return original(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    errors = _fails([str(tmp_path)], caplog)
    assert len(errors) == 1
    assert str(b) in errors[0]
    assert "Permission denied" in errors[0]
    monkeypatch.undo()
    _assert_unchanged(files)


def test_invalid_utf8_first_failure_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The first invalid UTF-8 file is reported with its offset, and only it."""
    files = _files(tmp_path, {"a.css": MESSY, "b.css": b"p{\xff}", "c.css": b"\xfe"})
    _a, b, _c = files
    errors = _fails([str(tmp_path)], caplog)
    assert len(errors) == 1
    assert str(b) in errors[0]
    assert "offset 2" in errors[0]
    _assert_unchanged(files)


def test_malformed_second_file_writes_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A malformed second file exits 1 and leaves the first untouched."""
    files = _files(tmp_path, {"a.css": MESSY, "b.xhtml": b"<html><p></html>"})
    _a, b = files
    errors = _fails([str(tmp_path)], caplog)
    assert len(errors) == 1
    assert str(b) in errors[0]
    _assert_unchanged(files)


def test_write_failure_on_second_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed replace stops the run, logs the rewritten list, leaves no temp."""
    files = _files(tmp_path, {"a.css": MESSY, "b.css": MESSY, "c.css": MESSY})
    a, b, c = files
    original = os.replace

    def replace(src: str, dst: str | Path) -> None:
        """Fail when replacing ``b``."""
        if Path(dst) == b:
            raise OSError(28, "No space left on device")
        original(src, dst)

    monkeypatch.setattr(file_io.os, "replace", replace)
    errors = _fails([str(tmp_path)], caplog)
    assert len(errors) == 1
    assert str(b) in errors[0]
    assert "No space left on device" in errors[0]
    assert _messages(caplog, "WARNING") == [f"files already rewritten: {a}."]
    assert not _messages(caplog, "INFO")
    assert a.read_bytes() == CLEAN
    _assert_unchanged({b: files[b], c: files[c]})
    assert sorted(tmp_path.resolve().iterdir()) == [a, b, c]


# --- Internationalization and output channel ----------------------------------


def _locale(lang: str) -> dict[str, str]:
    """Return the ``clean`` namespace of a locale file."""
    data = json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    return data["clean"]


def _placeholders(text: str) -> set[str]:
    """Return the named placeholders of a format string."""
    return {field for _, field, _, _ in string.Formatter().parse(text) if field}


def test_fr_messages(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With a ``fr`` locale, command and library messages use ``fr.json``."""
    for translator in (module.t, batch.t, cleaner.t, file_io.t):
        monkeypatch.setattr(translator, "_lang", "fr")
    fr = _locale("fr")
    missing = tmp_path / "nope"
    assert _fails([str(missing)], caplog) == [
        fr["error.target-missing"].format(path=missing)
    ]
    caplog.clear()
    (bad,) = _files(tmp_path, {"a.css": b"\xff"})
    assert _fails([str(bad)], caplog) == [
        fr["error.invalid-utf8"].format(path=bad, offset=0)
    ]


def test_en_fallback() -> None:
    """An unknown locale, or a key missing from ``fr``, falls back to English."""
    en = _locale("en")
    assert (
        I18n("clean", "xx").gettranslation("description.short")
        == en["description.short"]
    )
    translator = I18n("clean", "fr")
    data = copy.deepcopy(LOCALES["fr"])
    del data["clean"]["description.short"]
    LOCALES["fr"] = data
    assert translator.gettranslation("description.short") == en["description.short"]


def test_keys_and_placeholders_match() -> None:
    """Every used key exists in both locales, with the same placeholders."""
    en, fr = _locale("en"), _locale("fr")
    assert en.keys() == fr.keys()
    for key in en:
        assert _placeholders(en[key]) == _placeholders(fr[key]), key
    pattern = re.compile(r"""\b_\(\s*["']([^"']+)["']""")
    used: set[str] = set()
    for path in (SRC, *LIB_SRCS):
        used |= set(pattern.findall(path.read_text(encoding="utf-8")))
    reasons = re.findall(
        r"""["'](css\.[a-z-]+)["']""", LIB_SRCS[1].read_text(encoding="utf-8")
    )
    used |= set(reasons)
    assert {
        "description.short",
        "targets.help",
        "error.write",
        "css.unclosed-brace",
    } <= used
    assert used <= en.keys()


def test_no_print_call() -> None:
    """The command and its library never call ``print``."""
    for path in (SRC, *LIB_SRCS):
        assert "print(" not in path.read_text(encoding="utf-8"), path
