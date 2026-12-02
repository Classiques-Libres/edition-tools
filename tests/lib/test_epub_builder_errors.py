# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Unit tests for the Epub_Builder preconditions and proof build."""

import io
import zipfile
from pathlib import Path

import pytest

from classiques_libres_tools.lib import opf_project
from classiques_libres_tools.lib.epub_builder import (
    PROOF_CSS,
    build_project,
    epub_stem,
    release_timestamp,
)
from classiques_libres_tools.lib.errors import BuildError

CONTAINER = (
    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="epub/content.opf"/></rootfiles></container>'
)
IDENT = "<dc:identifier>https://example.org/a/b</dc:identifier>"
TITLE = "<dc:title>T</dc:title>"
OPF = (
    '<package xmlns="http://www.idpf.org/2007/opf" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata>{meta}</metadata>'
    '<manifest><item id="c" href="c.xhtml"/><item id="s" href="s.css"/>'
    "</manifest><spine/></package>"
)
XHTML = (
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>t</title></head>'
    "<body><p>a\u00a0b</p></body></html>"
)


def _project(root: Path, meta: str = IDENT + TITLE, manifest_ok: bool = True) -> Path:
    """Create a minimal buildable project and return its directory."""
    epub = root / "src" / "epub"
    (root / "src" / "META-INF").mkdir(parents=True)
    epub.mkdir(parents=True)
    (root / "src" / "META-INF" / "container.xml").write_text(CONTAINER, "utf-8")
    (epub / "content.opf").write_text(OPF.replace("{meta}", meta), "utf-8")
    if manifest_ok:
        (epub / "c.xhtml").write_text(XHTML, "utf-8")
        (epub / "s.css").write_bytes(b"p { }")
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    """Return every file of a tree with its bytes."""
    return {str(p): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _entries(data: bytes) -> dict[str, bytes]:
    """Read an archive into ``{name: bytes}``."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {n: archive.read(n) for n in archive.namelist()}


@pytest.mark.parametrize("meta", [TITLE, IDENT + "<dc:title/>"])
def test_missing_identifier_or_title(tmp_path: Path, meta: str) -> None:
    """A missing identifier or an empty title raises a BuildError."""
    _project(tmp_path, meta)
    with pytest.raises(BuildError):
        build_project(tmp_path, proof=False, timestamp=0)


def test_empty_stem(tmp_path: Path) -> None:
    """An identifier with no letter or digit gives no stem."""
    _project(tmp_path, "<dc:identifier>///</dc:identifier>" + TITLE)
    with pytest.raises(BuildError):
        epub_stem(opf_project.load_project(tmp_path, ns="build"))
    with pytest.raises(BuildError):
        build_project(tmp_path, proof=False, timestamp=0)


def test_stem_of_url(tmp_path: Path) -> None:
    """Scheme and host are removed and segments joined by an underscore."""
    _project(tmp_path)
    assert epub_stem(opf_project.load_project(tmp_path, ns="build")) == "a_b"


def test_missing_manifest_file(tmp_path: Path) -> None:
    """A manifest item without a file raises a BuildError naming it."""
    _project(tmp_path, manifest_ok=False)
    with pytest.raises(BuildError, match=r"c\.xhtml|s\.css"):
        build_project(tmp_path, proof=False, timestamp=0)


@pytest.mark.parametrize("value", ["abc", "-1", "1.5", "", "99999999999999999999"])
def test_invalid_source_date_epoch(value: str) -> None:
    """A SOURCE_DATE_EPOCH that is not a valid timestamp raises a BuildError."""
    with pytest.raises(BuildError, match="SOURCE_DATE_EPOCH"):
        release_timestamp({"SOURCE_DATE_EPOCH": value})


def test_valid_source_date_epoch() -> None:
    """A decimal integer is returned as is."""
    assert release_timestamp({"SOURCE_DATE_EPOCH": "86400"}) == 86400


def test_proof_adds_spans_and_css(tmp_path: Path) -> None:
    """Proof_Mode wraps no-break characters and appends the proof CSS."""
    _project(tmp_path)
    proof = _entries(build_project(tmp_path, proof=True, timestamp=0))
    assert b'class="proof-nbsp"' in proof["epub/c.xhtml"]
    assert proof["epub/s.css"].endswith(PROOF_CSS.encode("utf-8"))
    assert proof["epub/s.css"].startswith(b"p { }\n")


def test_normal_build_has_no_proof(tmp_path: Path) -> None:
    """Without Proof_Mode there is no span and no CSS rule."""
    _project(tmp_path)
    entries = _entries(build_project(tmp_path, proof=False, timestamp=0))
    assert b"proof-" not in entries["epub/c.xhtml"]
    assert entries["epub/s.css"] == b"p { }"


@pytest.mark.parametrize("proof", [False, True])
def test_project_directory_unchanged(tmp_path: Path, proof: bool) -> None:
    """A build leaves every file of the Project_Directory untouched."""
    _project(tmp_path)
    before = _snapshot(tmp_path)
    build_project(tmp_path, proof=proof, timestamp=0)
    assert _snapshot(tmp_path) == before
