# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the OPF project loader and write helper."""

from pathlib import Path

import pytest
from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]

from edition_tools.lib.errors import BuildError
from edition_tools.lib.opf_project import (
    OPF_NAMESPACE,
    content_files,
    load_project,
    replace_or_insert,
    spine_files,
    toc_path,
    write_changed,
)

NS = "build-manifest"
CONTAINER = (
    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="epub/content.opf"/></rootfiles></container>'
)
OPF = (
    f'<package xmlns="{OPF_NAMESPACE}"><metadata/>'
    '<manifest><item id="a.xhtml" href="a%20b.xhtml"/>'
    '<item id="toc.xhtml" href="toc.xhtml" properties="nav"/></manifest>'
    '<spine><itemref idref="a.xhtml"/></spine></package>'
)


def _project(root: Path, container: str = CONTAINER, opf: str = OPF) -> Path:
    """Create a minimal project and return its directory."""
    (root / "src" / "META-INF").mkdir(parents=True)
    (root / "src" / "epub").mkdir()
    (root / "src" / "META-INF" / "container.xml").write_text(container, "utf-8")
    (root / "src" / "epub" / "content.opf").write_text(opf, "utf-8")
    return root


def test_load_and_navigate(tmp_path: Path) -> None:
    """Loading finds the Metadata_File, spine files and Toc_File."""
    project = load_project(_project(tmp_path), ns=NS)
    content = tmp_path / "src" / "epub"
    assert project.content_dir == content.resolve()
    assert spine_files(project, ns=NS) == [("a.xhtml", content.resolve() / "a b.xhtml")]
    assert toc_path(project, ns=NS) == content.resolve() / "toc.xhtml"


@pytest.mark.parametrize(
    ("container", "opf", "named"),
    [
        ("<container", OPF, "dir"),
        (CONTAINER.replace(' full-path="epub/content.opf"', ""), OPF, "dir"),
        (CONTAINER, "<package", "opf"),
        (CONTAINER, "<other/>", "opf"),
    ],
)
def test_load_errors(tmp_path: Path, container: str, opf: str, named: str) -> None:
    """Each broken case raises one BuildError naming the right path."""
    _project(tmp_path, container, opf)
    with pytest.raises(BuildError) as info:
        load_project(tmp_path, ns=NS)
    expected = tmp_path if named == "dir" else tmp_path / "src" / "epub"
    assert str(expected) in str(info.value)


@pytest.mark.parametrize(
    ("victim", "named"),
    [
        ("src/META-INF/container.xml", "dir"),
        ("src/epub/content.opf", "opf"),
    ],
)
def test_load_missing_file(tmp_path: Path, victim: str, named: str) -> None:
    """A missing Container_File or Metadata_File raises a BuildError."""
    _project(tmp_path)
    (tmp_path / victim).unlink()
    with pytest.raises(BuildError) as info:
        load_project(tmp_path, ns=NS)
    expected = tmp_path if named == "dir" else tmp_path / "src" / "epub"
    assert str(expected) in str(info.value)


def test_load_non_utf8(tmp_path: Path) -> None:
    """A non-UTF-8 Metadata_File raises a BuildError naming it."""
    _project(tmp_path)
    opf = tmp_path / "src" / "epub" / "content.opf"
    opf.write_bytes(b"<package>\xff\xfe</package>")
    with pytest.raises(BuildError) as info:
        load_project(tmp_path, ns=NS)
    assert str(opf.parent) in str(info.value)


def test_content_files_pruning(tmp_path: Path) -> None:
    """Dot-directories, dot-files and the excluded file are left out."""
    for name in ("b.css", "a.xhtml", ".hidden", ".git/x", "sub/c.png", "content.opf"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", "utf-8")
    found = content_files(tmp_path, exclude=(tmp_path / "content.opf").resolve())
    assert [p.relative_to(tmp_path.resolve()).as_posix() for p in found] == [
        "a.xhtml",
        "b.css",
        "sub/c.png",
    ]


def _names(package: LxmlElement) -> list[str]:
    """Return the local names of the children."""
    return [etree.QName(child).localname for child in package]


def test_replace_or_insert() -> None:
    """Existing elements collapse in place; absent ones go to their anchor."""
    package = etree.fromstring(
        f'<package xmlns="{OPF_NAMESPACE}"><metadata/><spine/><x/><spine/></package>'
    )
    replace_or_insert(
        package, "spine", etree.Element(f"{{{OPF_NAMESPACE}}}spine"), after="manifest"
    )
    assert _names(package) == ["metadata", "spine", "x"]
    replace_or_insert(
        package,
        "manifest",
        etree.Element(f"{{{OPF_NAMESPACE}}}manifest"),
        after="metadata",
    )
    assert _names(package) == ["metadata", "manifest", "spine", "x"]
    bare = etree.fromstring(f'<package xmlns="{OPF_NAMESPACE}"><x/></package>')
    replace_or_insert(
        bare,
        "manifest",
        etree.Element(f"{{{OPF_NAMESPACE}}}manifest"),
        after="metadata",
        at_start=True,
    )
    replace_or_insert(
        bare,
        "spine",
        etree.Element(f"{{{OPF_NAMESPACE}}}spine"),
        after=("manifest", "metadata"),
    )
    assert _names(bare) == ["manifest", "spine", "x"]


def test_write_changed_only_differing(tmp_path: Path) -> None:
    """A file is written once, then left alone when the bytes match."""
    path = load_project(_project(tmp_path), ns=NS).metadata_path
    tree = etree.parse(str(path))
    assert write_changed([(path, tree)], ns=NS) == [path]
    mtime = path.stat().st_mtime_ns
    assert write_changed([(path, etree.parse(str(path)))], ns=NS) == []
    assert path.stat().st_mtime_ns == mtime
