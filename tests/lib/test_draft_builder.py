# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for ``lib.draft_builder`` (no network)."""

import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree

from classiques_libres_tools.lib import draft_builder
from classiques_libres_tools.lib.draft_builder import build_draft
from classiques_libres_tools.lib.errors import DraftBuilderError
from classiques_libres_tools.lib.gutenberg_importer import ImportResult
from classiques_libres_tools.lib.metadata_writer import DraftMetadata
from classiques_libres_tools.lib.slug import author_slug, slugify
from classiques_libres_tools.lib.xml_writer import parse_xml

DC = {"d": "http://purl.org/dc/elements/1.1/"}
_NAME = st.text(
    alphabet=st.sampled_from("abcdefghijklmnopqrstuvwxyzÉéèàç &'-.<>\""),
    min_size=1,
    max_size=15,
)
_SLUGGABLE = _NAME.filter(lambda s: _safe_slug(s))
_META = st.builds(
    DraftMetadata,
    authors=st.lists(_SLUGGABLE, min_size=1, max_size=3),
    title=_SLUGGABLE,
    language_tag=st.sampled_from(["fr", "en", "fr-CA", "en-GB"]),
    translator=st.none() | _SLUGGABLE,
    illustrator=st.none() | _SLUGGABLE,
    email=st.none() | st.just("a@b.org"),
)
_SETTINGS = settings(max_examples=100, deadline=None)


def _safe_slug(s: str) -> bool:
    """Return True if ``s`` can be slugified."""
    try:
        slugify(s)
    except ValueError:
        return False
    return True


def _files(root: Path) -> dict[str, bytes]:
    """Map every file under ``root`` (posix relative path) to its bytes."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _snapshot(root: Path) -> list[str]:
    """List every entry (files and dirs) under ``root``."""
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


def _xml_files(project: Path) -> list[Path]:
    """Return every XML-based file of a project."""
    exts = {".xhtml", ".opf", ".xml"}
    return [p for p in sorted(project.rglob("*")) if p.suffix in exts]


# Feature: create-draft-command, Property 7: valid input yields the draft layout
@_SETTINGS
@given(md=_META)
def test_property_7_layout(md: DraftMetadata) -> None:
    """Valid metadata builds the expected layout, mimetype and container.xml."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        project = build_draft(md, out, source_url=None, force=False)
        assert project == out / f"{author_slug(md.authors)}_{slugify(md.title)}"
        assert [p.name for p in out.iterdir()] == [project.name]
        epub = project / "src" / "epub"
        assert (epub / "images").is_dir()
        for f in (
            "content.opf",
            "toc.xhtml",
            "css/core.css",
            "text/body.xhtml",
            "text/titlepage.xhtml",
            "text/colophon.xhtml",
            "text/imprint.xhtml",
            "text/uncopyright.xhtml",
        ):
            assert (epub / f).is_file(), f
        assert (project / "mimetype").read_bytes() == b"application/epub+zip"
        container = parse_xml((project / "src/META-INF/container.xml").read_bytes())
        paths = container.xpath("//@full-path")
        assert paths
        assert all((project / "src" / p).is_file() for p in paths)


# Feature: create-draft-command, Property 9: existing dir untouched without force
@_SETTINGS
@given(md=_META)
def test_property_9_existing_untouched(md: DraftMetadata) -> None:
    """Without force an existing project directory is left byte-identical."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        existing = out / f"{author_slug(md.authors)}_{slugify(md.title)}"
        existing.mkdir()
        (existing / "keep.txt").write_bytes(b"precious")
        before = _snapshot(out)
        with pytest.raises(DraftBuilderError):
            build_draft(md, out, source_url=None, force=False)
        assert _snapshot(out) == before
        assert (existing / "keep.txt").read_bytes() == b"precious"


# Feature: create-draft-command, Property 10: force replaces the directory fully
@_SETTINGS
@given(md=_META)
def test_property_10_force_replaces(md: DraftMetadata) -> None:
    """With force, the result equals a fresh build and no old content remains."""
    with tempfile.TemporaryDirectory() as d:
        out = Path(d)
        existing = out / f"{author_slug(md.authors)}_{slugify(md.title)}"
        (existing / "src").mkdir(parents=True)
        (existing / "stale.txt").write_bytes(b"old")
        (existing / "src" / "stale2.txt").write_bytes(b"old")
        project = build_draft(md, out, source_url=None, force=True)
        assert project == existing
        assert not (project / "stale.txt").exists()
        assert not (project / "src" / "stale2.txt").exists()
        assert [p.name for p in out.iterdir()] == [project.name]
        with tempfile.TemporaryDirectory() as d2:
            fresh = build_draft(md, Path(d2), source_url=None, force=False)
            assert _files(project).keys() == _files(fresh).keys()


_STEPS = ("write_container", "write_metadata_files", "write_body", "write_mimetype")


# Feature: create-draft-command, Property 11: failure leaves no partial draft
@settings(max_examples=100, deadline=None)
@given(
    md=_META,
    step=st.sampled_from([*_STEPS, "swap"]),
    exc=st.sampled_from([OSError("boom"), RuntimeError("boom")]),
    force=st.booleans(),
)
def test_property_11_failure_leaves_nothing(
    md: DraftMetadata, step: str, exc: Exception, force: bool
) -> None:
    """A failure at any step leaves neither partial draft nor temp directory."""
    name = "_swap_in" if step == "swap" else step

    def boom(*_args: object, **_kwargs: object) -> None:
        raise exc

    with tempfile.TemporaryDirectory() as d, pytest.MonkeyPatch.context() as mp:
        out = Path(d)
        existing = out / f"{author_slug(md.authors)}_{slugify(md.title)}"
        if force:
            existing.mkdir()
            (existing / "keep.txt").write_bytes(b"precious")
        before = _snapshot(out)
        mp.setattr(draft_builder, name, boom)
        expected = DraftBuilderError if isinstance(exc, OSError) else RuntimeError
        with pytest.raises(expected):
            build_draft(md, out, source_url=None, force=force)
        assert _snapshot(out) == before
        if force:
            assert (existing / "keep.txt").read_bytes() == b"precious"


# Feature: create-draft-command, Property 11: failed swap restores forced target
def test_property_11_failed_rename_restores_old(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If the final rename fails under force, the old project is restored."""
    md = DraftMetadata(["Hugo"], "Titre", "fr")
    existing = tmp_path / "hugo_titre"
    existing.mkdir()
    (existing / "keep.txt").write_bytes(b"precious")
    before = _snapshot(tmp_path)

    def fail(self: Path, target: Path) -> Path:
        raise OSError("no")

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(DraftBuilderError):
        build_draft(md, tmp_path, source_url=None, force=True)
    monkeypatch.undo()
    assert _snapshot(tmp_path) == before
    assert (existing / "keep.txt").read_bytes() == b"precious"


# Feature: create-draft-command, Property 13: every XML document round-trips
@_SETTINGS
@given(md=_META)
def test_property_13_xml_roundtrip(md: DraftMetadata) -> None:
    """Parse, serialize and re-parse gives an equal document for every XML file."""
    with tempfile.TemporaryDirectory() as d:
        project = build_draft(md, Path(d), source_url=None, force=False)
        xml = _xml_files(project)
        assert len(xml) >= 8
        for p in xml:
            first = parse_xml(p.read_bytes())
            second = parse_xml(etree.tostring(first, encoding="utf-8"))
            assert etree.tostring(first, method="c14n") == etree.tostring(
                second, method="c14n"
            ), p


# Feature: create-draft-command, Property 14: UTF-8, LF, no BOM
@_SETTINGS
@given(md=_META)
def test_property_14_encoding(md: DraftMetadata) -> None:
    """Every generated file is UTF-8, LF-only and BOM-free."""
    with tempfile.TemporaryDirectory() as d:
        project = build_draft(md, Path(d), source_url=None, force=False)
        for rel, data in _files(project).items():
            assert not data.startswith(b"\xef\xbb\xbf"), rel
            assert b"\r" not in data, rel
            data.decode("utf-8")


# Feature: create-draft-command, Property 17: source URL recorded verbatim
@_SETTINGS
@given(
    md=_META,
    num=st.integers(1, 9999999),
    query=st.sampled_from(["", "?a=1&b=2", "?x=<y>"]),
)
def test_property_17_source_verbatim(md: DraftMetadata, num: int, query: str) -> None:
    """The given source URL ends up verbatim in dc:source (importer mocked)."""
    url = f"https://www.gutenberg.org/ebooks/{num}{query}"
    imported = ImportResult(body_xhtml="<p>Texte</p>", source_url=url)
    with tempfile.TemporaryDirectory() as d:
        project = build_draft(
            md, Path(d), source_url=url, force=False, imported=imported
        )
        opf = parse_xml((project / "src/epub/content.opf").read_bytes())
        sources = [e.text for e in opf.xpath("//d:source", namespaces=DC)]
        assert sources == [url]
