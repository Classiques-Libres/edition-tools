# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the build-manifest command (CLI layer)."""

import logging
import os
from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from edition_tools.commands.build_manifest import BuildManifest

RunCli = Callable[..., CompletedProcess[str]]

CONTAINER = (
    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="epub/content.opf"/></rootfiles></container>'
)
OPF = (
    '<package xmlns="http://www.idpf.org/2007/opf">\n'
    '\t<metadata/>\n\t<spine>\n\t\t<itemref idref="chapter-1.xhtml"/>\n\t</spine>\n'
    "</package>\n"
)
XHTML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
    "<body><p>Bonjour.</p></body></html>\n"
)


def _project(root: Path, container: str = CONTAINER, opf: str = OPF) -> Path:
    """Create a minimal project and return its directory."""
    epub = root / "src" / "epub"
    (root / "src" / "META-INF").mkdir(parents=True)
    (epub / "xhtml").mkdir(parents=True)
    (root / "src" / "META-INF" / "container.xml").write_text(container, "utf-8")
    (epub / "content.opf").write_text(opf, "utf-8")
    (epub / "xhtml" / "chapter-1.xhtml").write_text(XHTML, "utf-8")
    (epub / "core.css").write_text("p { margin: 0; }\n", "utf-8")
    return root


def _opf(root: Path) -> Path:
    """Return the Metadata_File path of a project."""
    return root / "src" / "epub" / "content.opf"


def _main(argv: list[str]) -> int:
    """Run the command in-process and return its exit status (0 on success)."""
    args = BuildManifest().build_parser(ArgumentParser()).parse_args(argv)
    try:
        BuildManifest().main(args)
    except SystemExit as exc:
        assert isinstance(exc.code, int)
        return exc.code
    return 0


def _run(argv: list[str], caplog: pytest.LogCaptureFixture) -> int:
    """Run the command with DEBUG capture and return its exit status."""
    with caplog.at_level(logging.DEBUG):
        return _main(argv)


def _messages(caplog: pytest.LogCaptureFixture, level: str) -> list[str]:
    """Return the messages logged at ``level``."""
    return [r.getMessage() for r in caplog.records if r.levelname == level]


def test_no_directory_and_unknown_option(run_cli: RunCli) -> None:
    """A missing directory argument or an unknown option exits 2."""
    assert run_cli("build-manifest").returncode == 2
    assert run_cli("build-manifest", "--nope", "x").returncode == 2


def test_help(run_cli: RunCli) -> None:
    """-h exits 0 and lists the options."""
    result = run_cli("build-manifest", "-h")
    assert result.returncode == 0
    assert "--stdout" in result.stdout


def test_stdout_with_two_directories(tmp_path: Path, run_cli: RunCli) -> None:
    """-s with two directories exits 2 through the real CLI, writing nothing."""
    a = _project(tmp_path / "a")
    b = _project(tmp_path / "b")
    before = _opf(a).read_bytes()
    result = run_cli("build-manifest", "-s", str(a), str(b))
    assert result.returncode == 2
    assert _opf(a).read_bytes() == before


def test_missing_directories_reported_first(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Every missing directory is reported and nothing is written."""
    good = _project(tmp_path / "good")
    before = _opf(good).read_bytes()
    gone = [tmp_path / "gone1", tmp_path / "gone2"]
    assert _run([str(good), *map(str, gone)], caplog) == 1
    errors = _messages(caplog, "ERROR")
    assert len(errors) == 2
    assert all(str(p) in e for p, e in zip(gone, errors, strict=True))
    assert _opf(good).read_bytes() == before


def test_duplicate_directory(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A directory given twice is processed once."""
    project = _project(tmp_path)
    assert _run([str(project), str(project)], caplog) == 0
    assert len([m for m in _messages(caplog, "DEBUG") if str(project) in m]) == 1


def test_verbose_debug_lines(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A debug line is logged per directory."""
    one, two = _project(tmp_path / "a"), _project(tmp_path / "b")
    assert _run([str(one), str(two)], caplog) == 0
    debug = _messages(caplog, "DEBUG")
    assert any(str(one) in m for m in debug)
    assert any(str(two) in m for m in debug)


@pytest.mark.parametrize("broken", ["container", "opf"])
def test_broken_project(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, broken: str
) -> None:
    """A broken container or Metadata_File gives exit 1 and one error."""
    project = _project(
        tmp_path,
        container="<container" if broken == "container" else CONTAINER,
        opf="<package" if broken == "opf" else OPF,
    )
    assert _run([str(project)], caplog) == 1
    assert len(_messages(caplog, "ERROR")) == 1


def test_stdout_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], caplog: pytest.LogCaptureFixture
) -> None:
    """-s prints the manifest and leaves the file untouched."""
    project = _project(tmp_path)
    before = _opf(project).read_bytes()
    assert _run(["-s", str(project)], caplog) == 0
    out = capsys.readouterr().out
    assert out.startswith("<manifest")
    assert 'href="xhtml/chapter-1.xhtml"' in out
    assert "\n\t<item" in out
    assert _opf(project).read_bytes() == before


def test_writes_only_metadata_file_and_is_idempotent(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Only the Metadata_File changes; it is indented; a second run is a no-op."""
    project = _project(tmp_path)
    others = {p: p.read_bytes() for p in (tmp_path / "src").rglob("*") if p.is_file()}
    del others[_opf(project)]
    assert _run([str(project)], caplog) == 0
    text = _opf(project).read_text("utf-8")
    assert "\t<manifest>\n\t\t<item" in text
    assert "</manifest>\n\t<spine>" in text
    assert text.index("<manifest") < text.index("<spine")
    assert {p: p.read_bytes() for p in others} == others
    first = _opf(project).read_bytes()
    mtime = _opf(project).stat().st_mtime_ns
    assert _run([str(project)], caplog) == 0
    assert _opf(project).read_bytes() == first
    assert _opf(project).stat().st_mtime_ns == mtime


def test_write_failure(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failing os.replace gives exit 1 and leaves the file unchanged."""
    project = _project(tmp_path)
    before = _opf(project).read_bytes()

    def fail(*_args: object, **_kwargs: object) -> None:
        """Simulate a write failure."""
        raise OSError("boom")

    monkeypatch.setattr(os, "replace", fail)
    assert _run([str(project)], caplog) == 1
    assert _messages(caplog, "ERROR")
    assert _opf(project).read_bytes() == before
