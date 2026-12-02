# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the file-level helpers of ``classiques_libres_tools.lib.cleaner``."""

import os
import stat
from pathlib import Path

import pytest

from classiques_libres_tools.lib import cleaner, files
from classiques_libres_tools.lib.cleaner import format_markup, format_text
from classiques_libres_tools.lib.css_formatter import format_css
from classiques_libres_tools.lib.errors import CleanError
from classiques_libres_tools.lib.files import discover, read_text, replace_file


def test_discover_walks_prunes_dedupes_and_sorts(tmp_path: Path) -> None:
    """Dot subdirectories are pruned, a dot Target is not; files are unique, sorted."""
    book = tmp_path / ".book"
    (book / "text").mkdir(parents=True)
    (book / ".git").mkdir()
    (book / "text" / "b.XHTML").write_text("")
    (book / "a.css").write_text("")
    (book / "notes.txt").write_text("")
    (book / ".git" / "x.xml").write_text("")
    hidden = book / ".git" / "y.svg"
    hidden.write_text("")
    readme = tmp_path / "readme.md"
    readme.write_text("")
    gone = tmp_path / "gone"

    found = discover([book / "text" / "b.XHTML", book, hidden, readme, gone])

    assert found.files == sorted(
        [
            (book / "a.css").resolve(),
            (book / "text" / "b.XHTML").resolve(),
            hidden.resolve(),
        ]
    )
    assert found.missing == [gone]
    assert found.skipped == [readme]


def test_read_text_keeps_crlf_and_removes_one_bom(tmp_path: Path) -> None:
    """Only the first U+FEFF is removed; CR LF is kept; raw bytes are returned."""
    data = "\ufeff\ufeffa\r\nb\n".encode()
    path = tmp_path / "a.css"
    path.write_bytes(data)
    assert read_text(path) == ("\ufeffa\r\nb\n", data)


def test_read_text_invalid_utf8_names_offset(tmp_path: Path) -> None:
    """The error names the file and the offset of the first invalid byte."""
    path = tmp_path / "a.xhtml"
    path.write_bytes(b"abc\xffdef")
    with pytest.raises(CleanError) as info:
        read_text(path)
    message = str(info.value)
    assert str(path) in message
    assert "3" in message.replace(str(path), "")


def test_read_text_unreadable_names_file(tmp_path: Path) -> None:
    """A file removed after discovery is reported as a read error."""
    path = tmp_path / "gone.css"
    with pytest.raises(CleanError, match=r"gone\.css"):
        read_text(path)


def test_format_text_dispatches_on_suffix(tmp_path: Path) -> None:
    """``.css`` goes to the CSS formatter, other suffixes to the markup formatter."""
    css = "a{color:red}"
    assert format_text(tmp_path / "a.CSS", css) == format_css(css)
    assert format_text(tmp_path / "a.xml", "<r/>") == format_markup(
        "<r/>", path=tmp_path / "a.xml"
    )
    assert format_text(tmp_path / "a.CSS", css) != format_markup(
        "<r/>", path=tmp_path / "a.xml"
    )


def test_replace_file_replaces_and_keeps_mode(tmp_path: Path) -> None:
    """Content is replaced, permission bits kept, no temporary file left."""
    path = tmp_path / "a.css"
    path.write_bytes(b"old")
    path.chmod(0o640)
    replace_file(path, b"new")
    assert path.read_bytes() == b"new"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o640
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.css"]


def test_replace_file_failure_leaves_target_and_no_temp(tmp_path: Path) -> None:
    """A failed replace raises CleanError and leaves the directory unchanged."""
    target = tmp_path / "a.css"
    target.mkdir()  # os.replace of a file onto a directory fails
    with pytest.raises(CleanError, match=r"a\.css"):
        replace_file(target, b"new")
    assert target.is_dir()
    assert [p.name for p in tmp_path.iterdir()] == ["a.css"]


def test_discover_overlap_and_target_order(tmp_path: Path) -> None:
    """Overlapping Targets yield each file once, whatever the Target order."""
    (tmp_path / "sub").mkdir()
    inner = tmp_path / "sub" / "a.svg"
    inner.write_text("")
    (tmp_path / "b.opf").write_text("")
    targets = [tmp_path, inner, tmp_path, tmp_path / "sub"]

    found = discover(targets)

    assert found.files == [(tmp_path / "b.opf").resolve(), inner.resolve()]
    assert discover(list(reversed(targets))).files == found.files


def test_read_text_unreadable_names_os_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read failure names the file and the operating system's reason."""
    path = tmp_path / "a.css"
    path.write_text("")

    def deny(self: Path) -> bytes:
        """Fail like an unreadable file."""
        raise PermissionError(13, "Permission denied", str(self))

    monkeypatch.setattr(Path, "read_bytes", deny)
    with pytest.raises(CleanError) as info:
        read_text(path)
    assert str(path) in str(info.value)
    assert "Permission denied" in str(info.value)


def test_replace_file_os_replace_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When ``os.replace`` fails the target is byte-identical and no temp is left."""
    target = tmp_path / "a.xhtml"
    target.write_bytes(b"\xef\xbb\xbfold\r\n")

    def fail(src: str, dst: Path) -> None:
        """Fail like a refused rename."""
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(files.os, "replace", fail)
    with pytest.raises(CleanError, match="Input/output error"):
        replace_file(target, b"new")
    assert target.read_bytes() == b"\xef\xbb\xbfold\r\n"
    assert [p.name for p in tmp_path.iterdir()] == ["a.xhtml"]


def test_cleaner_no_longer_exposes_file_helpers() -> None:
    """File I/O lives in ``lib/files.py`` only, with no re-export from ``cleaner``."""
    for name in ("discover", "Discovery", "read_text", "replace_file"):
        assert not hasattr(cleaner, name), name
