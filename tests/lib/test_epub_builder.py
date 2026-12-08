# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for the Epub_Builder (archive, timestamp stamping, Proof_Mode)."""

import copy
import datetime
import io
import tempfile
import zipfile
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.lib import epub_builder
from edition_tools.lib.xhtml import OPF_NAMESPACE, XHTML_NAMESPACE

_SETTINGS = settings(max_examples=100, deadline=None)
_OPF = f"{{{OPF_NAMESPACE}}}"
_XHTML = f"{{{XHTML_NAMESPACE}}}"
_CONTAINER = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="epub/content.opf" '
    'media-type="application/oebps-package+xml"/></rootfiles></container>\n'
)
_OPF_TEXT = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    f'<package xmlns="{OPF_NAMESPACE}" xmlns:dc="http://purl.org/dc/elements/1.1/"'
    ' version="3.0" unique-identifier="id"><metadata>'
    '<dc:identifier id="id">url:https://example.org/a/b</dc:identifier>'
    "<dc:title>Titre</dc:title>"
    '<meta property="dcterms:modified">2000-01-01T00:00:00Z</meta>'
    "</metadata><manifest/><spine/></package>\n"
)
_NAME = st.text("abcdefghij", min_size=1, max_size=4)


def _path(dirs: list[str], name: str, dot: bool) -> str:
    return "/".join([*dirs, ("." + name if dot else name + ".bin")])


_PATHS = st.builds(
    _path,
    st.lists(_NAME, max_size=2),
    _NAME,
    st.booleans(),
)
# Dot-named entries are always present: one file and one directory.
_DOT_ENTRIES = {".hidden": b"x", ".dir/inner.bin": b"y"}
_TREES = st.dictionaries(_PATHS, st.binary(max_size=64), max_size=6)
_NO_BREAK = {
    "\u00a0": "proof-nbsp",
    "\u202f": "proof-nnbsp",
    "\u2060": "proof-wj",
    "\u2011": "proof-nbh",
}


def _write_project(root: Path, tree: dict[str, bytes]) -> dict[str, bytes]:
    """Write the project; return the expected non-metadata archive entries."""
    src = root / "src"
    files = {
        "META-INF/container.xml": _CONTAINER.encode(),
        "epub/content.opf": _OPF_TEXT.encode(),
        **{f"epub/{k}": v for k, v in tree.items()},
        **{f"epub/{k}": v for k, v in _DOT_ENTRIES.items()},
        "mimetype": b"not the real one",
    }
    for name, data in files.items():
        path = src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return {
        n: d
        for n, d in files.items()
        if n != "mimetype"
        and not any(part.startswith(".") for part in n.split("/"))
        and n != "epub/content.opf"
    }


def _outline(
    tree: LxmlElementTree,
) -> list[tuple[object, list[tuple[str, str]], str | None]]:
    """Describe every node but the text of ``dcterms:modified`` metas."""
    return [
        (
            e.tag,
            sorted(e.attrib.items()),
            None if e.get("property") == "dcterms:modified" else (e.text or "").strip(),
        )
        for e in tree.getroot().iter()
    ]


# Feature: lint-and-build-commands, Property 23: EPUB archive round trip and determinism
@_SETTINGS
@given(tree=_TREES, proof=st.booleans(), timestamp=st.integers(0, 2**32))
def test_property_23_archive_round_trip(
    tree: dict[str, bytes], proof: bool, timestamp: int
) -> None:
    """The archive keeps every file, drops dot entries, and is deterministic.

    **Validates: Requirements 12.5, 13.1, 13.2, 13.3, 13.5, 13.6, 13.7, 13.8**
    """
    with tempfile.TemporaryDirectory() as tmp:
        expected = _write_project(Path(tmp), tree)
        first = epub_builder.build_project(Path(tmp), proof=proof, timestamp=timestamp)
        second = epub_builder.build_project(Path(tmp), proof=proof, timestamp=timestamp)
    assert first == second
    with zipfile.ZipFile(io.BytesIO(first)) as archive:
        infos = archive.infolist()
        assert infos[0].filename == "mimetype"
        assert infos[0].compress_type == zipfile.ZIP_STORED
        assert archive.read("mimetype") == b"application/epub+zip"
        names = [i.filename for i in infos[1:]]
        assert sorted(names) == sorted([*expected, "epub/content.opf"])
        assert not any(p.startswith(".") or "/." in p for p in names)
        for name, data in expected.items():
            assert archive.read(name) == data
        built = etree.fromstring(archive.read("epub/content.opf"))
    stamp = datetime.datetime.fromtimestamp(timestamp, datetime.UTC)
    modified = [m for m in built.iter(f"{_OPF}meta")]
    assert [m.text for m in modified] == [stamp.strftime("%Y-%m-%dT%H:%M:%SZ")]
    original = etree.ElementTree(etree.fromstring(_OPF_TEXT.encode()))
    assert _outline(etree.ElementTree(built)) == _outline(original)


_META_ATTRS = st.dictionaries(
    st.sampled_from(["id", "refines", "scheme"]), st.text("abc#", max_size=4)
)
_OTHER_METAS = st.lists(
    st.tuples(st.sampled_from(["dcterms:x", "role", "rights"]), _META_ATTRS),
    max_size=4,
)


# Feature: lint-and-build-commands, Property 24: Release timestamp stamping preserves every other node  # noqa: E501
@_SETTINGS
@given(
    others=_OTHER_METAS,
    modified=st.integers(0, 3),
    timestamp=st.integers(0, 2**32),
)
def test_property_24_stamp_preserves_other_nodes(
    others: list[tuple[str, dict[str, str]]], modified: int, timestamp: int
) -> None:
    """Stamping sets every dcterms:modified text and leaves all else unchanged.

    **Validates: Requirements 14.1, 14.2, 14.4, 14.5**
    """
    root = etree.Element(f"{_OPF}package", nsmap={None: OPF_NAMESPACE})
    metadata = etree.SubElement(root, f"{_OPF}metadata")
    for prop, attrs in others:
        meta = etree.SubElement(metadata, f"{_OPF}meta", {"property": prop, **attrs})
        meta.text = "keep"
    for _i in range(modified):
        meta = etree.SubElement(metadata, f"{_OPF}meta")
        meta.set("property", "dcterms:modified")
        meta.text = "old"
    tree = etree.ElementTree(root)
    before = copy.deepcopy(tree)
    moment = datetime.datetime.fromtimestamp(timestamp, datetime.UTC)
    text = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    epub_builder._stamp(tree, text, path=Path("content.opf"), ns="build")  # pyright: ignore[reportPrivateUsage]
    stamped = [
        m for m in root.iter(f"{_OPF}meta") if m.get("property") == "dcterms:modified"
    ]
    assert len(stamped) == max(modified, 1)
    assert all(m.text == text for m in stamped)
    assert _outline(tree)[: len(_outline(before))] == _outline(before)
    assert len(_outline(tree)) == len(_outline(before)) + (modified == 0)
    # Text nodes of the untouched metas are unchanged.
    kept = [m.text for m in root.iter(f"{_OPF}meta") if m.text == "keep"]
    assert len(kept) == len(others)


_TEXT = st.text("ab \u00a0\u202f\u2060\u2011", max_size=12)
_BLOCKS = st.lists(
    st.tuples(_TEXT, st.lists(st.tuples(_TEXT, _TEXT), max_size=3)), max_size=4
)


def _proof_spans(root: LxmlElement) -> list[LxmlElement]:
    """Return every ``proof-*`` span below ``root``."""
    return [
        e
        for e in root.iter(f"{_XHTML}span")
        if (e.get("class") or "").startswith("proof-")
    ]


# Feature: lint-and-build-commands, Property 25: Proof_Mode wrapping round-trips
@_SETTINGS
@given(blocks=_BLOCKS, title=_TEXT)
def test_property_25_proof_mode_round_trips(
    blocks: list[tuple[str, list[tuple[str, str]]]], title: str
) -> None:
    """Every no-break character is wrapped; unwrapping recovers the text.

    **Validates: Requirements 15.2, 15.5**
    """
    root = etree.fromstring(f'<html xmlns="{XHTML_NAMESPACE}"><head/><body/></html>')
    etree.SubElement(root[0], f"{_XHTML}title").text = title
    for text, spans in blocks:
        p = etree.SubElement(root[1], f"{_XHTML}p")
        p.text = text
        for inner, tail in spans:
            span = etree.SubElement(p, f"{_XHTML}span", title="\u00a0")
            span.text, span.tail = inner, tail
    original = "".join(root.itertext())
    tree = etree.ElementTree(root)
    epub_builder.apply_proof_mode(tree)
    assert "".join(root.itertext()) == original
    assert root[0][0].text == title
    assert len(root[0][0]) == 0
    for span in _proof_spans(root):
        assert span.text is not None
        assert len(span.text) == 1
        assert _NO_BREAK[span.text] == span.get("class")
    # No no-break character is left outside a proof span, attributes are kept.
    for e in root[1].iter():
        if e in _proof_spans(root):
            continue
        for part in (e.text, e.tail):
            assert not part or not set(part) & set(_NO_BREAK)
    assert all(
        s.get("title") == "\u00a0"
        for s in root[1].iter(f"{_XHTML}span")
        if s.get("class") is None
    )
