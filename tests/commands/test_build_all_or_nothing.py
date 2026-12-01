# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property test: the four build commands write all or nothing (Req 3.5 to 3.9)."""

import tempfile
from argparse import ArgumentParser
from pathlib import Path
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from classiques_libres_tools.commands.build_manifest import BuildManifest
from classiques_libres_tools.commands.build_spine import BuildSpine
from classiques_libres_tools.commands.build_title import BuildTitle
from classiques_libres_tools.commands.build_toc import BuildToc
from classiques_libres_tools.lib import cleaner

CONTAINER = (
    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="epub/content.opf"/></rootfiles></container>'
)
OPF = (
    '<package xmlns="http://www.idpf.org/2007/opf"'
    ' xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata>'
    "<dc:language>fr</dc:language></metadata><manifest>"
    '<item id="chapter.xhtml" href="text/chapter.xhtml"/>'
    '<item id="toc.xhtml" href="toc.xhtml" properties="nav"/></manifest>'
    '<spine><itemref idref="chapter.xhtml"/><itemref idref="toc.xhtml"/></spine>'
    "</package>"
)
NS = 'xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
CHAPTER = (
    f"<html {NS}><head><title>T</title></head><body>"
    '<section id="c" epub:type="chapter"><h1>Chapitre</h1></section></body></html>'
)
TOC = (
    f"<html {NS}><head><title>Toc</title></head><body>"
    '<nav epub:type="toc"><ol/></nav><nav epub:type="landmarks"><ol/></nav>'
    "</body></html>"
)
BROKEN = "<html><body><p>oops</body>"

COMMANDS = {
    "build-title": BuildTitle,
    "build-manifest": BuildManifest,
    "build-spine": BuildSpine,
    "build-toc": BuildToc,
}
READ_FAILURES = ["container", "opf", "xhtml"]


def _project(root: Path) -> None:
    """Create a project whose four build commands each have a change to write."""
    (root / "src" / "META-INF").mkdir(parents=True)
    (root / "src" / "epub" / "text").mkdir(parents=True)
    (root / "src" / "META-INF" / "container.xml").write_text(CONTAINER, "utf-8")
    (root / "src" / "epub" / "content.opf").write_text(OPF, "utf-8")
    (root / "src" / "epub" / "text" / "chapter.xhtml").write_text(CHAPTER, "utf-8")
    (root / "src" / "epub" / "toc.xhtml").write_text(TOC, "utf-8")


def _break(root: Path, kind: str) -> None:
    """Break one project in the way ``kind`` names."""
    src = root / "src"
    broken = {
        "container": src / "META-INF" / "container.xml",
        "opf": src / "epub" / "content.opf",
        "xhtml": src / "epub" / "text" / "chapter.xhtml",
    }[kind]
    broken.write_text(BROKEN, "utf-8")


def _snapshot(root: Path) -> dict[Path, bytes]:
    """Return the bytes of every file under ``root``."""
    return {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _run(name: str, argv: list[str]) -> int:
    """Run a command in-process and return its exit status."""
    command = COMMANDS[name]()
    args = command.build_parser(ArgumentParser()).parse_args(argv)
    try:
        command.main(args)
    except SystemExit as exc:
        return exc.code
    return 0


def _argv(name: str, root: Path, count: int) -> list[str]:
    """Return the targets of a run (files for build-title, directories else)."""
    if name == "build-title":
        return [
            str(root / str(i) / "src/epub/text/chapter.xhtml") for i in range(count)
        ]
    return [str(root / str(i)) for i in range(count)]


def _roots(root: Path, count: int) -> list[Path]:
    """Create ``count`` projects ``root/0`` ... and return them."""
    roots = [root / str(i) for i in range(count)]
    for project in roots:
        _project(project)
    return roots


# Feature: build-commands, Property 18: All-or-nothing writes across the whole run
@pytest.mark.parametrize("name", list(COMMANDS))
@settings(max_examples=100, deadline=None)
@given(count=st.integers(2, 5), data=st.data())
def test_read_failure_writes_nothing(
    name: str, count: int, data: st.DataObject
) -> None:
    """**Validates: Requirements 3.5, 3.6**: one broken project, no file changes."""
    bad = data.draw(st.integers(0, count - 1))
    kinds = ["xhtml"] if name == "build-title" else READ_FAILURES
    kind = data.draw(st.sampled_from(kinds))
    with tempfile.TemporaryDirectory() as tmp:
        roots = _roots(Path(tmp), count)
        _break(roots[bad], kind)
        before = _snapshot(Path(tmp))
        assert _run(name, _argv(name, Path(tmp), count)) == 1
        assert _snapshot(Path(tmp)) == before


# Feature: build-commands, Property 18: All-or-nothing writes across the whole run
@pytest.mark.parametrize("name", list(COMMANDS))
@settings(max_examples=100, deadline=None)
@given(count=st.integers(2, 5), data=st.data())
def test_write_failure(name: str, count: int, data: st.DataObject) -> None:
    """**Validates: Requirements 3.7, 3.8, 3.9**: a failed replace exits 1.

    The write phase replaces files one by one, so files replaced before the
    failure stay rewritten (the warning names them); the failing file and every
    file after it are as before the run. See the task report for Requirement 3.9.
    """
    fail_at = data.draw(st.integers(0, count - 1))
    real_replace = cleaner.os.replace
    calls = 0

    def replace(src: str, dst: str | Path) -> None:
        """Fail on the ``fail_at``-th replace."""
        nonlocal calls
        calls += 1
        if calls - 1 == fail_at:
            raise OSError(28, "No space left on device")
        real_replace(src, dst)

    with tempfile.TemporaryDirectory() as tmp:
        _roots(Path(tmp), count)
        before = _snapshot(Path(tmp))
        with mock.patch.object(cleaner.os, "replace", replace):
            assert _run(name, _argv(name, Path(tmp), count)) == 1
        after = _snapshot(Path(tmp))
        assert after.keys() == before.keys()  # no temporary file left behind
        changed = [p for p in before if after[p] != before[p]]
        assert len(changed) == fail_at
        if fail_at == 0:
            assert after == before


# Feature: build-commands, Property 18: All-or-nothing writes across the whole run
@pytest.mark.parametrize("name", list(COMMANDS))
def test_all_succeed_writes_changed_files(name: str) -> None:
    """**Validates: Requirements 3.7, 3.8**: success changes files; a rerun none."""
    with tempfile.TemporaryDirectory() as tmp:
        _roots(Path(tmp), 3)
        before = _snapshot(Path(tmp))
        assert _run(name, _argv(name, Path(tmp), 3)) == 0
        first = _snapshot(Path(tmp))
        assert first != before
        assert _run(name, _argv(name, Path(tmp), 3)) == 0
        assert _snapshot(Path(tmp)) == first
