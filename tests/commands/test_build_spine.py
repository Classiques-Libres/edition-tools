# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the build-spine command (CLI layer)."""

import logging
import os
from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from edition_tools.commands.build_spine import BuildSpine
from edition_tools.lib import files
from edition_tools.lib.opf_project import OPF_NAMESPACE

RunCli = Callable[..., CompletedProcess[str]]

CONTAINER = (
    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="epub/content.opf"/></rootfiles></container>'
)
OPF = (
    f'<package xmlns="{OPF_NAMESPACE}"><metadata/><manifest/>'
    '<spine toc="ncx"><itemref idref="c-2.xhtml" linear="no"/></spine></package>'
)
OPF_NO_SPINE = f'<package xmlns="{OPF_NAMESPACE}"><metadata/><manifest/></package>'


def _page(name: str) -> bytes:
    """Return a minimal XHTML body page (no epub:type, so body matter)."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
        f"<body><p>{name}</p></body></html>\n"
    ).encode()


def _project(root: Path, opf: str = OPF, container: str = CONTAINER) -> Path:
    """Create a project with two chapters; return the project directory."""
    meta = root / "src" / "META-INF"
    epub = root / "src" / "epub"
    meta.mkdir(parents=True)
    (epub / "text").mkdir(parents=True)
    (meta / "container.xml").write_text(container, "utf-8")
    (epub / "content.opf").write_text(opf, "utf-8")
    for name in ("c-10.xhtml", "c-2.xhtml"):
        (epub / "text" / name).write_bytes(_page(name))
    return root


def _opf(root: Path) -> Path:
    """Return the Metadata_File of a project made by ``_project``."""
    return (root / "src" / "epub" / "content.opf").resolve()


def _snapshot(root: Path) -> dict[Path, bytes]:
    """Return the bytes of every file under ``root``."""
    return {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _main(argv: list[str]) -> int:
    """Run the command in-process and return its exit status (0 on success)."""
    args = BuildSpine().build_parser(ArgumentParser()).parse_args(argv)
    try:
        BuildSpine().main(args)
    except SystemExit as exc:
        assert isinstance(exc.code, int)
        return exc.code
    return 0


def _messages(caplog: pytest.LogCaptureFixture, level: str) -> list[str]:
    """Return the messages logged at ``level``."""
    return [r.getMessage() for r in caplog.records if r.levelname == level]


def _run(argv: list[str], caplog: pytest.LogCaptureFixture) -> int:
    """Run the command with DEBUG capture and return its exit status."""
    with caplog.at_level(logging.DEBUG):
        return _main(argv)


def test_no_directory_exits_2(run_cli: RunCli) -> None:
    """No directory is a usage error."""
    result = run_cli("build-spine")
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()


def test_unknown_option_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """An unknown option is a usage error and changes nothing."""
    before = _snapshot(_project(tmp_path))
    result = run_cli("build-spine", "--bogus", str(tmp_path))
    assert result.returncode == 2
    assert _snapshot(tmp_path) == before


def test_stdout_two_directories_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """``-s`` with two directories is a usage error and changes nothing."""
    a = _project(tmp_path / "a")
    b = _project(tmp_path / "b")
    before = _snapshot(tmp_path)
    result = run_cli("build-spine", "-s", str(a), str(b))
    assert result.returncode == 2
    assert "only one directory" in result.stderr
    assert _snapshot(tmp_path) == before


def test_help(run_cli: RunCli) -> None:
    """``-h`` exits 0 and lists the options."""
    result = run_cli("build-spine", "-h")
    assert result.returncode == 0
    assert "directories" in result.stdout
    assert "--stdout" in result.stdout


def test_missing_directory_reported_first_nothing_written(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A missing directory is reported (all of them) before anything is built."""
    good = _project(tmp_path / "good")
    before = _snapshot(tmp_path)
    missing = tmp_path / "nope"
    assert _run([str(good), str(missing)], caplog) == 1
    assert _messages(caplog, "ERROR") == [f"the directory does not exist: {missing}."]
    assert not _messages(caplog, "DEBUG")
    assert _snapshot(tmp_path) == before


def test_duplicate_directory_processed_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A directory given twice is built once."""
    project = _project(tmp_path)
    assert _run([str(project), str(project)], caplog) == 0
    assert _messages(caplog, "DEBUG") == [f"building {project}"]
    assert _messages(caplog, "INFO") == [f"file built: {_opf(project)}"]


@pytest.mark.parametrize("verbose", [True, False])
def test_verbose_debug_lines(run_cli: RunCli, tmp_path: Path, verbose: bool) -> None:
    """``-v`` logs one debug line per directory in order; without it, none."""
    a = _project(tmp_path / "a")
    b = _project(tmp_path / "b")
    flags = ["-v"] if verbose else []
    result = run_cli(*flags, "build-spine", str(b), str(a))
    assert result.returncode == 0
    lines = [x for x in result.stdout.splitlines() if x.startswith("DEBUG - building")]
    assert lines == (
        [f"DEBUG - building {b}", f"DEBUG - building {a}"] if verbose else []
    )


@pytest.mark.parametrize("broken", ["container", "opf"])
def test_broken_project_one_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, broken: str
) -> None:
    """A broken Container_File or Metadata_File exits 1 with one error."""
    good = _project(tmp_path / "good")
    bad = _project(tmp_path / "bad")
    if broken == "container":
        (bad / "src" / "META-INF" / "container.xml").write_text("<container", "utf-8")
    else:
        _opf(bad).write_text("<package", "utf-8")
    before = _snapshot(tmp_path)
    assert _run([str(good), str(bad)], caplog) == 1
    assert len(_messages(caplog, "ERROR")) == 1
    assert _snapshot(tmp_path) == before


def test_stdout_prints_spine_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``-s`` prints the spine, in Natural_Order, and writes no file."""
    before = _snapshot(_project(tmp_path))
    assert _main(["-s", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.index("c-2.xhtml") < out.index("c-10.xhtml")
    assert "<spine" in out and out.endswith("</spine>\n")
    assert _snapshot(tmp_path) == before


def test_only_metadata_file_written(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Only the Metadata_File changes; the spine lists the chapters in order."""
    before = _snapshot(_project(tmp_path))
    assert _run([str(tmp_path)], caplog) == 0
    after = _snapshot(tmp_path)
    changed = [p for p in after if after[p] != before[p]]
    assert changed == [_opf(tmp_path)]
    text = _opf(tmp_path).read_text("utf-8")
    assert text.index('idref="c-2.xhtml"') < text.index('idref="c-10.xhtml"')


def test_existing_attributes_kept(tmp_path: Path) -> None:
    """``spine`` attributes and ``itemref`` extras survive the rebuild."""
    _project(tmp_path)
    assert _main([str(tmp_path)]) == 0
    text = _opf(tmp_path).read_text("utf-8")
    assert 'toc="ncx"' in text
    assert '<itemref idref="c-2.xhtml" linear="no"/>' in text
    assert '<itemref idref="c-10.xhtml"/>' in text


def test_missing_spine_inserted_after_manifest(tmp_path: Path) -> None:
    """A package without ``spine`` gets one right after ``manifest``."""
    _project(tmp_path, opf=OPF_NO_SPINE)
    assert _main([str(tmp_path)]) == 0
    text = _opf(tmp_path).read_text("utf-8")
    assert text.index("<manifest") < text.index("<spine") < text.index("</package>")


def test_second_run_byte_identical(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A second run changes nothing and says so."""
    _project(tmp_path)
    assert _main([str(tmp_path)]) == 0
    first = _snapshot(tmp_path)
    assert _run([str(tmp_path)], caplog) == 0
    assert _snapshot(tmp_path) == first
    assert _messages(caplog, "INFO") == ["no file needed changes."]


def test_write_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed replace exits 1 with one error and leaves no temp file."""
    before = _snapshot(_project(tmp_path))

    def replace(src: str, dst: str | Path) -> None:
        """Always fail."""
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(files.os, "replace", replace)
    assert _run([str(tmp_path)], caplog) == 1
    assert _messages(caplog, "ERROR") == [
        f"cannot write {_opf(tmp_path)}: No space left on device."
    ]
    assert _messages(caplog, "WARNING") == ["no file was rewritten."]
    assert _snapshot(tmp_path) == before
    assert os.path.exists(_opf(tmp_path))
