# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Example tests for edition_tools.lib.manifest_generator."""

import itertools
import logging
import re
from pathlib import Path
from urllib.parse import unquote

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.lib.cleaner import format_tree, parse_markup
from edition_tools.lib.errors import BuildError
from edition_tools.lib.manifest_generator import generate_manifest
from edition_tools.lib.opf_project import replace_or_insert
from edition_tools.lib.xhtml import OPF_NAMESPACE

ROOT = Path("/book/epub")
_NS = {"o": OPF_NAMESPACE}
_OPS = 'xmlns:epub="http://www.idpf.org/2007/ops"'
_X = 'xmlns="http://www.w3.org/1999/xhtml"'


def _xhtml(body: str, root_attrs: str = "") -> LxmlElementTree:
    """Parse a small XHTML document."""
    xml = f"<html {_X} {_OPS} {root_attrs}><body>{body}</body></html>"
    return etree.ElementTree(etree.fromstring(xml))


def _items(files: list[tuple[Path, LxmlElementTree | None]]) -> list[LxmlElement]:
    """Generate the manifest and return its items."""
    manifest = generate_manifest(files, ROOT)
    return manifest.findall("o:item", _NS)


def _props(tree: LxmlElementTree | None, name: str = "a.xhtml") -> str | None:
    """Return the properties attribute of the only item of one file."""
    (item,) = _items([(ROOT / name, tree)])
    return item.get("properties")


@pytest.mark.parametrize(
    ("name", "media_type"),
    [
        ("a.gif", "image/gif"),
        ("a.jpg", "image/jpeg"),
        ("a.png", "image/png"),
        ("a.svg", "image/svg+xml"),
        ("a.webp", "image/webp"),
        ("a.mp3", "audio/mpeg"),
        ("a.mp4", "audio/mp4"),
        ("a.ogg", "audio/ogg; codecs=opus"),
        ("a.css", "text/css"),
        ("a.ttf", "application/font-sfnt"),
        ("a.otf", "application/vnd.ms-opentype"),
        ("a.woff", "font/woff"),
        ("a.woff2", "font/woff2"),
        ("a.xhtml", "application/xhtml+xml"),
    ],
)
def test_suffix_table(name: str, media_type: str) -> None:
    """Each suffix maps to its media type, with id and href set (6.1, 6.2, 6.5)."""
    (item,) = _items([(ROOT / name, None)])
    assert item.get("media-type") == media_type
    assert item.get("id") == name
    assert item.get("href") == name
    assert item.get("properties") is None


@pytest.mark.parametrize("name", ["a.JPG", "a.txt", "a.opf", "a"])
def test_other_suffixes_have_no_item(name: str) -> None:
    """Unknown or wrongly cased suffixes produce no item (6.1, 6.2)."""
    assert _items([(ROOT / name, None)]) == []


def test_search_key_map_xml() -> None:
    """A search-key-map root gives the media type and both properties (6.3)."""
    tree = etree.ElementTree(etree.fromstring("<search-key-map/>"))
    (item,) = _items([(ROOT / "k.xml", tree)])
    assert item.get("media-type") == "application/vnd.epub.search-key-map+xml"
    assert item.get("properties") == "glossary search-key-map"


def test_other_xml_has_no_item() -> None:
    """An .xml file with another root produces no item (6.4)."""
    tree = etree.ElementTree(etree.fromstring("<other/>"))
    assert _items([(ROOT / "k.xml", tree)]) == []


def test_cover_image() -> None:
    """Any file named cover gets cover-image (6.6)."""
    (item,) = _items([(ROOT / "cover.jpg", None)])
    assert item.get("properties") == "cover-image"


def test_glossary_trigger() -> None:
    """An epub:type glossary outside nav gives glossary (6.7)."""
    assert _props(_xhtml('<section epub:type="x glossary"/>')) == "glossary"
    assert _props(_xhtml('<nav epub:type="glossary"/>')) is None
    assert _props(_xhtml('<nav><p epub:type="glossary"/></nav>')) is None


def test_mathml_trigger() -> None:
    """A MathML namespace on the root gives mathml (6.8)."""
    tree = _xhtml("", 'xmlns:m="http://www.w3.org/1998/Math/MathML"')
    assert _props(tree) == "mathml"


def test_svg_trigger() -> None:
    """An img with an .svg src gives svg (6.9)."""
    assert _props(_xhtml('<img src="x.svg" alt=""/>')) == "svg"
    assert _props(_xhtml('<img src="x.png" alt=""/>')) is None


def test_nav_trigger() -> None:
    """A nav with epub:type toc gives nav (6.10)."""
    assert _props(_xhtml('<nav epub:type="toc"/>')) == "nav"
    assert _props(_xhtml('<nav epub:type="landmarks"/>')) is None


def test_properties_combined_in_fixed_order() -> None:
    """All properties come out in the fixed order, space separated (6.11)."""
    tree = _xhtml(
        '<nav epub:type="toc"/><img src="x.svg" alt=""/><p epub:type="glossary"/>',
        'xmlns:m="http://www.w3.org/1998/Math/MathML"',
    )
    (item,) = _items([(ROOT / "cover.xhtml", tree)])
    assert item.get("properties") == "cover-image glossary mathml svg nav"


def test_items_in_natural_order_of_href() -> None:
    """Items are sorted naturally by href (6.12)."""
    names = ["c10.xhtml", "c2.xhtml", "c1.xhtml"]
    items = _items([(ROOT / n, None) for n in names])
    assert [i.get("href") for i in items] == ["c1.xhtml", "c2.xhtml", "c10.xhtml"]


def test_duplicate_names_raise() -> None:
    """Two files with the same name raise a BuildError naming both (6.13)."""
    files: list[tuple[Path, LxmlElementTree | None]] = [
        (ROOT / "a" / "x.png", None),
        (ROOT / "b" / "x.png", None),
    ]
    with pytest.raises(BuildError) as info:
        generate_manifest(files, ROOT)
    message = str(info.value)
    assert "x.png" in message
    assert "a" in message
    assert "b" in message


def test_invalid_ncname_warns_once(caplog: pytest.LogCaptureFixture) -> None:
    """An invalid NCName logs one warning and the item is kept (6.14)."""
    with caplog.at_level(logging.WARNING):
        items = _items([(ROOT / "1bad name.png", None), (ROOT / "ok.png", None)])
    assert len(items) == 2
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "1bad name.png" in warnings[0].getMessage()


def test_subdirectory_href_is_percent_encoded() -> None:
    """Each path segment is percent-encoded, '/' kept (6.5)."""
    (item,) = _items([(ROOT / "im ages" / "é.png", None)])
    assert item.get("href") == "im%20ages/%C3%A9.png"
    assert item.get("id") == "é.png"


def test_independent_of_input_order() -> None:
    """The same files in another order give the same manifest (6.15)."""
    files: list[tuple[Path, LxmlElementTree | None]] = [
        (ROOT / n, None) for n in ("b.png", "a.css", "c.gif")
    ]
    first = etree.tostring(generate_manifest(files, ROOT))
    second = etree.tostring(generate_manifest(files[::-1], ROOT))
    assert first == second


# --- Property 5 -------------------------------------------------------------

_P5_TYPES = {
    ".gif": "image/gif",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".mp3": "audio/mpeg",
    ".mp4": "audio/mp4",
    ".ogg": "audio/ogg; codecs=opus",
    ".css": "text/css",
    ".ttf": "application/font-sfnt",
    ".otf": "application/vnd.ms-opentype",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".xhtml": "application/xhtml+xml",
}
_P5_SUFFIXES = [*_P5_TYPES, ".xml", ".opf", ".txt", ".JPG", ".XHTML", ""]
_P5_ORDER = ["cover-image", "glossary", "mathml", "svg", "nav", "search-key-map"]
_P5_FLAGS = ("glossary", "mathml", "svg", "nav")


def _p5_xhtml(flags: dict[str, bool]) -> LxmlElementTree:
    """Build an XHTML tree holding exactly the triggers set in ``flags``."""
    body = ""
    if flags["glossary"]:
        body += '<section epub:type="glossary"/>'
    if flags["svg"]:
        body += '<img src="x.svg" alt=""/>'
    if flags["nav"]:
        body += '<nav epub:type="toc"/>'
    return _xhtml(
        body, 'xmlns:m="http://www.w3.org/1998/Math/MathML"' if flags["mathml"] else ""
    )


@st.composite
def _p5_case(
    draw: st.DrawFn,
) -> tuple[
    list[tuple[Path, LxmlElementTree | None]], dict[str, tuple[str, str | None]]
]:
    """Draw files with trees, and the expected ``{id: (media type, properties)}``."""
    stems = draw(
        st.lists(st.sampled_from(["cover", "a", "b", "c1", "c10"]), unique=True)
    )
    files: list[tuple[Path, LxmlElementTree | None]] = []
    expected: dict[str, tuple[str, str | None]] = {}
    for stem in stems:
        suffix = draw(st.sampled_from(_P5_SUFFIXES))
        name = stem + suffix
        flags = {k: draw(st.booleans()) for k in _P5_FLAGS}
        props: set[str] = {"cover-image"} if stem == "cover" else set()
        tree = None
        if suffix == ".xhtml":
            tree = _p5_xhtml(flags)
            props |= {k for k, v in flags.items() if v}
            media = _P5_TYPES[suffix]
        elif suffix == ".xml":
            kind = draw(st.sampled_from(["search-key-map", "other", "namespaced"]))
            root = {"search-key-map": "<search-key-map/>", "other": "<other/>"}.get(
                kind, '<search-key-map xmlns="urn:x"/>'
            )
            tree = etree.ElementTree(etree.fromstring(root))
            media = None
            if kind == "search-key-map":
                media = "application/vnd.epub.search-key-map+xml"
                props |= {"glossary", "search-key-map"}
        else:
            media = _P5_TYPES.get(suffix)
        files.append((ROOT / name, tree))
        if media is not None:
            ordered = [p for p in _P5_ORDER if p in props]
            expected[name] = (media, " ".join(ordered) or None)
    return draw(st.permutations(files)), expected


# Feature: build-commands, Property 5: Manifest item set and property tokens
@settings(max_examples=200)
@given(case=_p5_case())
def test_property_manifest_items_and_properties(
    case: tuple[
        list[tuple[Path, LxmlElementTree | None]], dict[str, tuple[str, str | None]]
    ],
) -> None:
    """One item per file with a media type, with the right ordered properties.

    **Validates: Requirements 6.1, 6.2, 6.3, 6.4, 6.6, 6.7, 6.8, 6.9, 6.10, 6.11**
    """
    files, expected = case
    items = _items(files)
    actual = {i.get("id"): (i.get("media-type"), i.get("properties")) for i in items}
    assert len(items) == len(expected)
    assert actual == expected


# --- Property 6 -------------------------------------------------------------

_P6_SEGMENT = st.text(alphabet="ab01 9é#%?+&", min_size=1, max_size=6).filter(
    lambda s: not s.startswith(".")
)


@st.composite
def _p6_paths(draw: st.DrawFn) -> list[str]:
    """Draw relative paths (with '/') whose file names are unique."""
    stems = draw(st.lists(_P6_SEGMENT, min_size=1, max_size=8, unique=True))
    paths: list[str] = []
    for stem in stems:
        dirs = draw(st.lists(_P6_SEGMENT, max_size=2))
        paths.append("/".join([*dirs, stem + ".png"]))
    names = [p.rsplit("/", 1)[-1] for p in paths]
    return [p for p, n in zip(paths, names, strict=True) if names.count(n) == 1]


def _p6_key(text: str) -> list[str | int]:
    """Oracle natural key: alternating text and integer parts."""
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", text) if p]


def _p6_less_or_equal(a: str, b: str) -> bool:
    """Oracle comparison: digit runs before text at a mismatch, ints by value."""
    for x, y in zip(_p6_key(a), _p6_key(b), strict=False):
        if x == y:
            continue
        if isinstance(x, int) != isinstance(y, int):
            return isinstance(x, int)
        if isinstance(x, int):
            assert isinstance(y, int)
            return x < y
        assert isinstance(y, str)
        return x < y
    return len(_p6_key(a)) <= len(_p6_key(b))


# Feature: build-commands, Property 6: Manifest href and ordering
@settings(max_examples=200)
@given(paths=_p6_paths(), data=st.data())
def test_property_manifest_href_and_ordering(paths: list[str], data: st.DataObject):
    """Hrefs decode to the relative paths, ids are names, order is natural.

    **Validates: Requirements 6.5, 6.12, 6.15**
    """
    shuffled = data.draw(st.permutations(paths))
    items = _items([(ROOT / p, None) for p in shuffled])
    hrefs: list[str] = []
    for item in items:
        href = item.get("href")
        assert href is not None
        hrefs.append(href)
    assert sorted(unquote(h) for h in hrefs) == sorted(paths)
    for item in items:
        href = item.get("href")
        assert href is not None
        assert "%2F" not in href
        assert item.get("id") == unquote(href).rsplit("/", 1)[-1]
    assert all(_p6_less_or_equal(a, b) for a, b in itertools.pairwise(hrefs))
    again = _items([(ROOT / p, None) for p in sorted(paths)])
    assert etree.tostring(
        generate_manifest([(ROOT / p, None) for p in paths], ROOT)
    ) == (etree.tostring(generate_manifest([(ROOT / p, None) for p in shuffled], ROOT)))
    assert hrefs == [i.get("href") for i in again]


def test_natural_order_ties_are_input_order_independent() -> None:
    """Hrefs equal in Natural_Order (01 vs 1) still sort deterministically (6.15)."""
    one = [
        i.get("href") for i in _items([(ROOT / n, None) for n in ("01.png", "1.png")])
    ]
    two = [
        i.get("href") for i in _items([(ROOT / n, None) for n in ("1.png", "01.png")])
    ]
    assert one == two


# --- Property 7 -------------------------------------------------------------

_P7_DIR = st.sampled_from(["", "a/", "b/", "c/d/"])
_P7_STEM = st.sampled_from(["x", "y", "z", "c1"])


@st.composite
def _p7_case(draw: st.DrawFn) -> tuple[list[Path], list[tuple[Path, Path]]]:
    """Draw paths with unique full paths, and the colliding item-bearing pairs."""
    names = draw(
        st.lists(
            st.tuples(_P7_STEM, st.sampled_from([".png", ".css", ".txt", ".opf"])),
            min_size=1,
            max_size=6,
        )
    )
    paths: list[Path] = []
    for stem, suffix in names:
        path = ROOT / (draw(_P7_DIR) + stem + suffix)
        if path not in paths:
            paths.append(path)
    pairs = [
        (p, q)
        for p, q in itertools.combinations(paths, 2)
        if p.name == q.name and p.suffix in (".png", ".css")
    ]
    return draw(st.permutations(paths)), pairs


# Feature: build-commands, Property 7: Manifest duplicate file name guard
@settings(max_examples=200)
@given(case=_p7_case())
def test_property_manifest_duplicate_file_name_guard(
    case: tuple[list[Path], list[tuple[Path, Path]]],
) -> None:
    """Item-bearing files sharing a name raise naming both; otherwise no error.

    **Validates: Requirements 6.13**
    """
    paths, pairs = case
    files: list[tuple[Path, LxmlElementTree | None]] = [(p, None) for p in paths]
    if not pairs:
        generate_manifest(files, ROOT)
        return
    with pytest.raises(BuildError) as info:
        generate_manifest(files, ROOT)
    message = str(info.value)
    assert any(str(p) in message and str(q) in message for p, q in pairs)


# --- Property 13 (manifest half) ---------------------------------------------

_P13_OTHERS = ["spine", "guide", "bindings"]


@st.composite
def _p13_package(draw: st.DrawFn) -> tuple[str, list[str]]:
    """Draw an OPF document and the child tags in document order."""
    tags = draw(
        st.lists(st.sampled_from([*_P13_OTHERS, "manifest"]), max_size=6).filter(
            lambda ts: ts.count("manifest") <= 3
        )
    )
    tags.insert(draw(st.integers(0, len(tags))), "metadata")
    text = st.text(alphabet="abc é", max_size=5)
    parts: list[str] = []
    for tag in tags:
        attrs = f' id="{draw(st.sampled_from(["i", "j"]))}" x="{draw(text)}"'
        if tag == "metadata":
            parts.append(
                f"<metadata{attrs}><dc:title>{draw(text)}</dc:title></metadata>"
            )
        else:
            parts.append(
                f'<{tag}{attrs}><item id="o" href="o" media-type="x"/></{tag}>'
            )
    xml = (
        f'<package xmlns="{OPF_NAMESPACE}" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        + "".join(parts)
        + "</package>"
    )
    return xml, tags


def _p13_format(tree: LxmlElementTree) -> str:
    """Format a tree the way ``write_changed`` does."""
    return format_tree(tree, path=Path("package.opf"), ns="build-manifest")


def _p13_run(tree: LxmlElementTree) -> None:
    """Splice a generated manifest the way ``build-manifest`` does."""
    manifest = generate_manifest([(ROOT / "a.png", None), (ROOT / "b.css", None)], ROOT)
    etree.indent(manifest, space="\t", level=1)
    replace_or_insert(
        tree.getroot(), "manifest", manifest, after="metadata", at_start=True
    )


# Feature: build-commands, Property 13: Manifest and spine splice touch only their own element  # noqa: E501
@settings(max_examples=200)
@given(case=_p13_package())
def test_property_manifest_splice_touches_only_manifest(
    case: tuple[str, list[str]],
) -> None:
    """One manifest at the expected place, other nodes intact, second run idempotent.

    **Validates: Requirements 7.1, 7.2, 7.3, 7.4**
    """
    xml, tags = case
    path = Path("package.opf")
    tree = parse_markup(xml, path=path, ns="build-manifest")
    root = tree.getroot()
    before = {
        i: etree.tostring(child, with_tail=False)
        for i, child in enumerate(root)
        if child.tag != f"{{{OPF_NAMESPACE}}}manifest"
    }
    others_before = [before[i] for i in sorted(before)]
    if "manifest" in tags:
        expected: list[str] = []
        for tag in tags:
            if tag != "manifest" or "manifest" not in expected:
                expected.append(tag)
    else:
        expected = list(tags)
        expected.insert(tags.index("metadata") + 1, "manifest")
    _p13_run(tree)
    got = [etree.QName(c).localname for c in root]
    assert got == expected
    assert got.count("manifest") == 1
    others_after = [
        etree.tostring(c, with_tail=False)
        for c in root
        if c.tag != f"{{{OPF_NAMESPACE}}}manifest"
    ]
    assert others_after == others_before
    first = _p13_format(tree)
    again = parse_markup(first, path=path, ns="build-manifest")
    _p13_run(again)
    assert _p13_format(again) == first
