# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for ``lib/toc_generator.py`` (Requirements 10 to 13)."""

import re
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, TypedDict, Unpack, cast
from urllib.parse import quote

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]

from edition_tools.lib import toc_generator as tg
from edition_tools.lib.errors import BuildError
from edition_tools.lib.opf_project import Project, load_project
from edition_tools.lib.spine_generator import SpineFile
from edition_tools.lib.toc_generator import _OL, _toc_list  # pyright: ignore[reportPrivateUsage]


class ProjectOptions(TypedDict, total=False):
    """Optional arguments for the project-building helper."""

    spine: list[str] | None
    language: str | None
    toc: str | None
    nav: bool
    has_spine: bool


type TestFile = tuple[Path, LxmlElement, LxmlElement, SpineFile | None]
type BlockSpec = tuple[int, bool, int | None]
type FileSpec = tuple[str, bool, list[BlockSpec]]
type Parts = list[tuple[str, str]]
type Kid = tuple[str, Parts | tuple[Parts, Parts], str | None]
type Heading = tuple[str, list[str], Parts, list[Kid]]

_NSDECL = (
    'xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
)
_TOC = (
    f"<html {_NSDECL}><head><title>Toc</title></head><body>"
    '<nav epub:type="toc"><ol/></nav><nav epub:type="landmarks"><ol/></nav>'
    "</body></html>"
)
_STRINGS = {
    "title-titlepage": "Page de titre",
    "toc-halftitlepage": "Faux-titre",
    "toc-epigraph": "Épigraphe",
}
_SEP = "\u00a0: "


def _page(inner: str, body: str = "", title: str | None = "T") -> str:
    """Return an XHTML page."""
    head = "" if title is None else f"<title>{title}</title>"
    return f"<html {_NSDECL}><head>{head}</head><body {body}>{inner}</body></html>"


def _make(
    tmp_path: Path,
    files: Mapping[str, str | bytes | None],
    *,
    spine: list[str] | None = None,
    language: str | None = "fr",
    toc: str | None = _TOC,
    nav: bool = True,
    has_spine: bool = True,
) -> Project:
    """Write a small project and return ``(project, spine)`` as the command does.

    A ``None`` file is listed in the manifest but not written.
    """
    src = tmp_path / "src"
    (src / "META-INF").mkdir(parents=True)
    (src / "META-INF" / "container.xml").write_text(
        '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"'
        ' version="1.0"><rootfiles><rootfile full-path="epub/content.opf"'
        ' media-type="application/oebps-package+xml"/></rootfiles></container>',
        encoding="utf-8",
    )
    (src / "epub" / "text").mkdir(parents=True)
    items = "".join(
        f'<item id="{n}" href="text/{quote(n)}" media-type="application/xhtml+xml"/>'
        for n in files
    )
    if nav:
        items += '<item id="toc" href="toc.xhtml" properties="nav"/>'
    refs = "".join(f'<itemref idref="{n}"/>' for n in (spine or list(files)))
    lang = "" if language is None else f"<dc:language>{language}</dc:language>"
    (src / "epub" / "content.opf").write_text(
        '<package xmlns="http://www.idpf.org/2007/opf"'
        ' xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0"><metadata>'
        f"<dc:title>Le Livre</dc:title>{lang}</metadata><manifest>{items}</manifest>"
        + (f"<spine>{refs}</spine>" if has_spine else "")
        + "</package>",
        encoding="utf-8",
    )
    for name, content in files.items():
        if isinstance(content, str):
            (src / "epub" / "text" / name).write_text(content, encoding="utf-8")
        elif content is not None:
            (src / "epub" / "text" / name).write_bytes(content)
    if toc is not None:
        (src / "epub" / "toc.xhtml").write_text(toc, encoding="utf-8")
    project = load_project(tmp_path, ns="build-toc")
    return project


def _gen(
    tmp_path: Path,
    files: Mapping[str, str | bytes | None],
    **kwargs: Unpack[ProjectOptions],
) -> tuple[list[tg.TocItem], list[tg.Landmark]]:
    """Run ``load_spine`` then ``generate_toc`` on a small project."""
    project = _make(tmp_path, files, **kwargs)
    return tg.generate_toc(project, tg.load_spine(project), _STRINGS)


def _xml(item: tg.TocItem) -> str:
    """Serialize an entry without namespace declarations."""
    text = etree.tostring(item.entry, encoding="unicode")
    return re.sub(r' xmlns(:\w+)?="[^"]*"', "", text)


def _chapter(inner: str, ident: str = "c", kind: str = "chapter") -> str:
    """Wrap ``inner`` in a section."""
    return f'<section id="{ident}" epub:type="{kind}">{inner}</section>'


# --- Guards (one fixture each) ---


def test_guard_no_spine(tmp_path: Path) -> None:
    """Req 10.1: no spine."""
    project = _make(tmp_path, {"a.xhtml": _page("")}, has_spine=False)
    with pytest.raises(BuildError, match="spine"):
        tg.load_spine(project)


def test_guard_unknown_idref(tmp_path: Path) -> None:
    """Req 10.1: an itemref without manifest item."""
    project = _make(tmp_path, {"a.xhtml": _page("")}, spine=["a.xhtml", "ghost"])
    with pytest.raises(BuildError, match="ghost"):
        tg.load_spine(project)


def test_guard_spine_file_missing(tmp_path: Path) -> None:
    """Req 10.1: a Spine_File that does not exist."""
    project = _make(tmp_path, {"gone.xhtml": None})
    with pytest.raises(BuildError, match=r"gone\.xhtml"):
        tg.load_spine(project)


def test_guard_no_nav_item(tmp_path: Path) -> None:
    """Req 10.1: no manifest item with the property nav."""
    project = _make(tmp_path, {"a.xhtml": _page("")}, nav=False)
    with pytest.raises(BuildError, match="nav"):
        tg.load_spine(project)


def test_guard_toc_missing(tmp_path: Path) -> None:
    """Req 10.2: the Toc_File is missing."""
    files = {"a.xhtml": _page("<p>x</p>")}
    with pytest.raises(BuildError, match=r"toc\.xhtml"):
        _gen(tmp_path, files, toc=None)


def test_guard_toc_not_well_formed(tmp_path: Path) -> None:
    """Req 10.2: the Toc_File is not well-formed."""
    with pytest.raises(BuildError, match=r"toc\.xhtml"):
        _gen(tmp_path, {"a.xhtml": _page("<p>x</p>")}, toc="<html><body>")


def test_guard_toc_one_nav(tmp_path: Path) -> None:
    """Req 10.2: fewer than two nav in the body."""
    toc = f'<html {_NSDECL}><head/><body><nav epub:type="toc"/></body></html>'
    with pytest.raises(BuildError, match=r"toc\.xhtml"):
        _gen(tmp_path, {"a.xhtml": _page("<p>x</p>")}, toc=toc)


@pytest.mark.parametrize("language", [None, "  "])
def test_guard_no_language(tmp_path: Path, language: str | None) -> None:
    """Req 10.3: no dc:language with text."""
    with pytest.raises(BuildError, match="language"):
        _gen(tmp_path, {"a.xhtml": _page("<p>x</p>")}, language=language)


def test_guard_no_heading_source(tmp_path: Path) -> None:
    """Req 10.6: no heading and none of p, header, img."""
    with pytest.raises(BuildError, match=r"a\.xhtml"):
        _gen(tmp_path, {"a.xhtml": _page("<section><div/></section>")})


@pytest.mark.parametrize("title", [None, ""])
def test_guard_empty_title_element(tmp_path: Path, title: str | None) -> None:
    """Req 10.7: no heading and a missing or empty title element."""
    with pytest.raises(BuildError, match=r"a\.xhtml"):
        _gen(tmp_path, {"a.xhtml": _page("<p>x</p>", title=title)})


def test_guard_no_body(tmp_path: Path) -> None:
    """Req 10.9: an XHTML_File without body."""
    page = f"<html {_NSDECL}><head><title>T</title></head></html>"
    with pytest.raises(BuildError, match=r"a\.xhtml"):
        _gen(tmp_path, {"a.xhtml": page})


@pytest.mark.parametrize("content", [b"\xff\xfe<html/>", b"<html><body>"])
def test_guard_bad_file(tmp_path: Path, content: bytes) -> None:
    """Req 10.10: not UTF-8 or not well-formed."""
    project = _make(tmp_path, {"bad.xhtml": content})
    with pytest.raises(BuildError, match=r"bad\.xhtml"):
        tg.load_spine(project)


def test_guard_invalid_roman(tmp_path: Path) -> None:
    """Req 11.2: an invalid Roman numeral."""
    page = _page(_chapter('<h2 epub:type="z3998:roman">ABC</h2>'))
    with pytest.raises(BuildError, match="ABC"):
        _gen(tmp_path, {"a.xhtml": page})


def test_guard_empty_entry(tmp_path: Path) -> None:
    """Req 11.10: an empty title."""
    with pytest.raises(BuildError, match=r"a\.xhtml"):
        _gen(tmp_path, {"a.xhtml": _page(_chapter("<h2/>"))})


def test_guard_no_landmark_source(tmp_path: Path) -> None:
    """Req 13.1: no section, article or nav child of the body."""
    with pytest.raises(BuildError, match=r"a\.xhtml"):
        _gen(tmp_path, {"a.xhtml": _page("<p>x</p>")})


# --- Entry forms and heading analysis (Req 11) ---


def test_entry_forms(tmp_path: Path) -> None:
    """Req 11.1, 11.3 to 11.9, 11.11: the entry forms of the headings."""
    roman = '<h2 epub:type="z3998:roman">IV</h2>'
    roman_sub = f'<hgroup>{roman}<p epub:type="subtitle">La mer</p></hgroup>'
    plain = "<h2>Chapitre</h2>"
    ordinal = '<h2 epub:type="z3998:ordinal">Premier</h2>'
    label = (
        '<p><span epub:type="se:label">Chapitre</span> '
        '<span epub:type="z3998:ordinal">premier</span></p>'
    )
    ordinal_sub = f'<hgroup>{label}<p epub:type="subtitle">Sous</p></hgroup>'
    group = '<h2 epub:type="title">Titre</h2><p epub:type="subtitle">Sous</p>'
    hidden = f'<hgroup hidden="hidden">{group}</hgroup>'
    shown = f"<hgroup>{group}</hgroup>"
    part = _chapter(
        _chapter(
            '<hgroup><h2 epub:type="title">Quoi ?</h2>'
            '<p epub:type="subtitle">Sous</p></hgroup>',
            "q",
        )
        + _chapter(f"<hgroup>{group}</hgroup>".replace("Titre", "Livre"), "l"),
        "p",
        "part",
    )
    body = "".join(
        _chapter(x, f"s{i}")
        for i, x in enumerate([roman, roman_sub, plain, ordinal, ordinal_sub])
    )
    body += _chapter(hidden, "h") + _chapter(shown, "n") + part
    items, _landmarks = _gen(tmp_path, {"a.xhtml": _page(body)})
    assert [_xml(i) for i in items] == [
        '<a epub:type="z3998:roman">IV</a>',
        f'<a><span epub:type="z3998:roman">IV</span>{_SEP}La mer</a>',
        "<a>Chapitre</a>",
        "<a>Premier</a>",
        f"<a>Chapitre premier{_SEP}Sous</a>",
        f"<a>Titre{_SEP}Sous</a>",
        "<a>Titre</a>",
        "<a>Quoi ? Sous</a>",
        f"<a>Livre{_SEP}Sous</a>",
    ]


def test_title_class_heading_and_fulltitle(tmp_path: Path) -> None:
    """Req 11.4, 11.5: ``title`` takes the text; ``fulltitle`` is examined."""
    full = (
        '<hgroup epub:type="fulltitle"><h2 epub:type="title">Un</h2>'
        '<p epub:type="subtitle">Deux</p></hgroup>'
    )
    body = _chapter('<h2 epub:type="title">Seul</h2>', "a") + _chapter(full, "b")
    items, _ = _gen(tmp_path, {"a.xhtml": _page(body)})
    assert [_xml(i) for i in items] == ["<a>Seul</a>", "<a>Un</a>"]


def test_language_spans(tmp_path: Path) -> None:
    """Req 11.7, 11.9, 11.12: a language span on the subtitle, or on the ``a``."""
    roman = (
        '<hgroup><h2 epub:type="z3998:roman">IV</h2>'
        '<p epub:type="subtitle" xml:lang="en">Sea</p></hgroup>'
    )
    alone = '<hgroup><h2 epub:type="title" xml:lang="en">Sea</h2></hgroup>'
    body = _chapter(roman, "a") + _chapter(alone, "b")
    items, _ = _gen(tmp_path, {"a.xhtml": _page(body)})
    assert [_xml(i) for i in items] == [
        (
            '<a><span epub:type="z3998:roman">IV</span>'
            f'{_SEP}<span xml:lang="en">Sea</span></a>'
        ),
        '<a xml:lang="en">Sea</a>',
    ]


def test_br_and_noteref(tmp_path: Path) -> None:
    """Req 11.13: ``br`` becomes a space; ``noteref`` links are dropped."""
    h2 = '<h2>Un<br/>deux<a epub:type="noteref" href="#n1">1</a></h2>'
    items, _ = _gen(tmp_path, {"a.xhtml": _page(_chapter(h2))})
    assert [_xml(i) for i in items] == ["<a>Un deux</a>"]


def test_epigraph_entry(tmp_path: Path) -> None:
    """Req 11.16: the epigraph word followed by a Roman numeral."""
    items, _ = _gen(tmp_path, {"a.xhtml": _page(_chapter("<h2>Épigraphe XII</h2>"))})
    assert [_xml(i) for i in items] == [
        '<a>Épigraphe <span epub:type="z3998:roman">XII</span></a>'
    ]


def test_english_separator(tmp_path: Path) -> None:
    """Req 11.11: the separator follows the book language."""
    group = (
        '<hgroup hidden=""><h2 epub:type="title">A</h2>'
        '<p epub:type="subtitle">B</p></hgroup>'
    )
    items, _ = _gen(tmp_path, {"a.xhtml": _page(_chapter(group))}, language="en-GB")
    assert [_xml(i) for i in items] == ["<a>A: B</a>"]


def test_titlepage_override(tmp_path: Path) -> None:
    """Req 11.14: a title page gets the Book_Strings title and loses its language."""
    group = '<hgroup><h1 epub:type="title" xml:lang="en">Book</h1></hgroup>'
    page = _page(_chapter(group, "t", "titlepage"), 'epub:type="frontmatter"')
    items, _ = _gen(tmp_path, {"tp.xhtml": page})
    assert [_xml(i) for i in items] == ["<a>Page de titre</a>"]


def test_halftitlepage_override_and_level_boost(tmp_path: Path) -> None:
    """Req 11.15, 12.3: the half title entry, then +1 for the following files."""
    files = {
        "half.xhtml": _page(
            _chapter("<p>x</p>", "h", "halftitlepage"), 'epub:type="frontmatter"'
        ),
        "ded.xhtml": _page(
            _chapter("<p>x</p>", "d", "dedication"),
            'epub:type="frontmatter"',
            "Dédicace",
        ),
        "ch.xhtml": _page(_chapter("<p>x</p>"), title="Chapitre"),
        "back.xhtml": _page(
            _chapter("<p>x</p>", "b", "appendix"), 'epub:type="backmatter"', "Annexe"
        ),
    }
    items, _ = _gen(tmp_path, files)
    assert [(i.level, _xml(i)) for i in items] == [
        (1, "<a>Faux-titre</a>"),
        (2, "<a>Dédicace</a>"),
        (2, "<a>Chapitre</a>"),
        (1, "<a>Annexe</a>"),
    ]


# --- Sources, levels and hrefs (Req 10, 12) ---


def test_file_without_heading_uses_title_element(tmp_path: Path) -> None:
    """Req 10.5: one item per headless file, titled by the title element."""
    items, _ = _gen(tmp_path, {"a.xhtml": _page(_chapter("<p>x</p>"), title="Titre")})
    assert [(i.level, _xml(i)) for i in items] == [(1, "<a>Titre</a>")]


def test_headless_file_with_data_parent(tmp_path: Path) -> None:
    """Req 10.5, 12.2: the level of a headless file follows its data-parent."""
    files = {
        "a.xhtml": _page(_chapter("<h2>Un</h2>", "c1")),
        "b.xhtml": _page(
            '<section id="c2" data-parent="c1" epub:type="chapter"><p>x</p></section>',
            title="Deux",
        ),
    }
    items, _ = _gen(tmp_path, files)
    assert [i.level for i in items] == [1, 2]


def test_nesting_levels(tmp_path: Path) -> None:
    """Req 12.1, 12.2: section depth, data-parent chain, unknown parent."""
    files = {
        "a.xhtml": _page(
            _chapter(_chapter("<h2>B</h2>", "b"), "a")
            + _chapter("<h2>C</h2>", "c")
            + "<h2>D</h2>"
        ),
        "b.xhtml": _page(
            '<section id="e" data-parent="c" epub:type="chapter"><h2>E</h2></section>'
        ),
        "c.xhtml": _page(
            '<section id="f" data-parent="zzz" epub:type="chapter"><h2>F</h2></section>'
        ),
    }
    items, _ = _gen(tmp_path, files)
    assert [i.level for i in items] == [2, 1, 1, 2, 1]


def test_href_with_and_without_id(tmp_path: Path) -> None:
    """Req 10.8: ``#id`` on later items of a file, and on all with one body file."""
    a = _page(
        _chapter("<h2>A</h2>", "s1") + _chapter("<h2>B</h2>", "s2") + "<h2>C</h2>"
    )
    files = {"a b.xhtml": a, "b.xhtml": _page(_chapter("<h2>D</h2>", "s3"))}
    items, _ = _gen(tmp_path, files)
    assert [i.href for i in items] == [
        "text/a%20b.xhtml",
        "text/a%20b.xhtml#s2",
        "text/a%20b.xhtml",
        "text/b.xhtml",
    ]
    single, _ = _gen(tmp_path / "one", {"a.xhtml": a})
    assert [i.href for i in single] == [
        "text/a.xhtml#s1",
        "text/a.xhtml#s2",
        "text/a.xhtml",
    ]


# --- Landmarks (Req 13) ---


def _file(name: str, body_attrs: str, inner: str, title: str = "T") -> TestFile:
    """Return a ``(path, root, body, None)`` tuple for a small XHTML file."""
    root = etree.fromstring(
        '<html xmlns="http://www.w3.org/1999/xhtml"'
        ' xmlns:epub="http://www.idpf.org/2007/ops">'
        f"<head><title>{title}</title></head><body {body_attrs}>{inner}</body></html>"
    )
    return Path("/p/src/epub/text") / name, root, root[1], None


def _run(files: list[TestFile]) -> list[tg.Landmark]:
    """Run the landmarks pass on ``files``."""
    opf = (
        '<package xmlns="http://www.idpf.org/2007/opf"'
        ' xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata>'
        "<dc:title>Le Livre</dc:title></metadata></package>"
    )
    project = Project(
        Path("/p"),
        Path("/p/src/epub/content.opf"),
        etree.ElementTree(etree.fromstring(opf)),
        Path("/p/src/epub"),
    )
    toc = Path("/p/src/epub/toc.xhtml")
    return tg._landmarks(project, files, toc, {"title-titlepage": "Page de titre"})  # pyright: ignore[reportPrivateUsage]


def test_landmarks_selection_and_order() -> None:
    """Pick title page, first body matter and qualifying back matter only."""
    files = [
        _file("a.xhtml", "", '<section epub:type="frontmatter titlepage"/>'),
        _file("b.xhtml", "", '<section epub:type="dedication"/>'),
        _file("c.xhtml", 'epub:type="bodymatter"', '<section epub:type="chapter"/>'),
        _file("d.xhtml", 'epub:type="bodymatter"', '<section epub:type="chapter"/>'),
        _file("e.xhtml", "", '<section epub:type="backmatter glossary"/>', "Glossaire"),
        _file("f.xhtml", "", '<section epub:type="backmatter"/>'),
    ]
    got = [(m.epub_type, m.href, m.title) for m in _run(files)]
    assert got == [
        ("titlepage", "text/a.xhtml", "Page de titre"),
        ("bodymatter", "text/c.xhtml", "Le Livre"),
        ("backmatter glossary", "text/e.xhtml", "Glossaire"),
    ]


def test_landmark_title_falls_back_to_epub_type() -> None:
    """Req 13.5: no title text gives the Epub_Type with an upper-case first letter."""
    files = [_file("e.xhtml", "", '<section epub:type="backmatter index"/>', "")]
    assert [m.title for m in _run(files)] == ["Index"]


def test_landmarks_no_candidate_raises() -> None:
    """A file without section, article or nav gives a BuildError."""
    with pytest.raises(BuildError):
        _run([_file("a.xhtml", "", "<p/>")])


def test_landmarks_from_generate_toc(tmp_path: Path) -> None:
    """Req 13.7: landmarks come out of ``generate_toc`` in spine order."""
    files = {
        "tp.xhtml": _page(_chapter("<p>x</p>", "t", "titlepage")),
        "ch.xhtml": _page(_chapter("<p>x</p>"), 'epub:type="bodymatter"'),
        "gl.xhtml": _page(
            _chapter("<p>x</p>", "g", "glossary"), 'epub:type="backmatter"', "Lexique"
        ),
    }
    _, landmarks = _gen(tmp_path, files)
    assert [(m.epub_type, m.href, m.title) for m in landmarks] == [
        ("titlepage", "text/tp.xhtml", "Page de titre"),
        ("bodymatter", "text/ch.xhtml", "Le Livre"),
        ("backmatter glossary", "text/gl.xhtml", "Lexique"),
    ]


# --- Property 14: ToC item extraction and nesting ---

_BLOCK = st.tuples(
    st.integers(1, 3),  # Section_Element depth
    st.booleans(),  # heading wrapped in an hgroup (one item for the whole group)
    st.one_of(st.none(), st.integers(0, 9), st.just(-1)),  # data-parent pick
)
_FILE = st.tuples(
    st.sampled_from(["front", "body", "back"]),
    st.booleans(),  # headless: one section and a paragraph, no heading
    st.lists(_BLOCK, min_size=1, max_size=4),
)
_MATTER_ATTR = {
    "front": 'epub:type="frontmatter"',
    "body": 'epub:type="bodymatter"',
    "back": 'epub:type="backmatter"',
}


def _section(inner: str, ident: str, parent: str | None, kind: str = "chapter") -> str:
    """Return a ``section`` with an id and an optional ``data-parent``."""
    dp = f' data-parent="{parent}"' if parent else ""
    return f'<section id="{ident}"{dp} epub:type="{kind}">{inner}</section>'


def _build_property_case(
    half: bool, spec: list[FileSpec]
) -> tuple[dict[str, str], list[tuple[str, str | None, int, bool]], bool]:
    """Build files and the expected ``(file, id, level)`` list, by the spec's rules."""
    files: dict[str, str] = {}
    expected: list[tuple[str, str | None, int, bool]] = []
    levels: dict[str, int] = {}  # own id -> level before the half title boost
    boost = 0
    entries: list[
        tuple[str, bool | None, list[tuple[int, bool, int | None]] | Literal["half"]]
    ] = [("front", None, "half")] if half else []
    entries += [(m, h, b) for m, h, b in spec]
    for n, (matter, headless, blocks) in enumerate(entries):
        name = f"f{n}.xhtml"
        if blocks == "half":
            files[name] = _page(
                _section("<p>x</p>", f"h{n}", None, "halftitlepage"),
                _MATTER_ATTR[matter],
            )
            expected.append((name, f"h{n}", 1, False))
            boost = 1
            levels[f"h{n}"] = 1
            continue
        if headless:
            blocks = [(1, False, blocks[0][2])]
        inner = ""
        file_items: list[tuple[str, int]] = []
        for b, (depth, hgroup, pick) in enumerate(blocks):
            ident = f"i{n}x{b}"
            hgroup = hgroup and not headless
            if pick is None:
                parent = None
            elif pick == -1 or not levels:
                parent = "ghost"
            else:
                parent = list(levels)[pick % len(levels)]
            if headless:
                core = "<p>x</p>"
            elif hgroup:
                core = (
                    '<hgroup><h2 epub:type="title">G</h2>'
                    '<p epub:type="subtitle">s</p></hgroup>'
                )
            else:
                core = f"<h2>H{n}{b}</h2>"
            # id and data-parent go on the innermost section (wrapped first)
            core = _section(core, ident, parent)
            for d in range(depth - 1):
                core = _section(core, f"{ident}o{d}", None)
            inner += core
            lvl = depth + (levels.get(parent, 0) if parent is not None else 0)
            levels.setdefault(ident, lvl)
            file_items.append((ident, lvl))
        files[name] = _page(inner, _MATTER_ATTR[matter])
        for index, (ident, lvl) in enumerate(file_items):
            level = lvl + (0 if matter == "back" else boost)
            expected.append((name, ident, level, index > 0))
    return files, expected, sum(1 for m, _h, _b in entries if m == "body") == 1


@settings(max_examples=100, deadline=None)
@given(half=st.booleans(), spec=st.lists(_FILE, min_size=1, max_size=4))
def test_property_toc_items_and_nesting(half: bool, spec: list[FileSpec]) -> None:
    """Property 14: item order, levels, hrefs and ol/li nesting depth."""
    # Feature: build-commands, Property 14: ToC item extraction and nesting
    # Validates: Requirements 10.4, 10.5, 10.8, 12.1, 12.2, 12.3, 12.4
    files, expected, single_body = _build_property_case(half, spec)
    with tempfile.TemporaryDirectory() as tmp:
        items, _landmarks = _gen(Path(tmp), files)
    assert [(i.href, i.level) for i in items] == [
        (
            f"text/{name}" + (f"#{ident}" if ident and (later or single_body) else ""),
            level,
        )
        for name, ident, level, later in expected
    ]
    ol = _toc_list(items)
    anchors = list(ol.iter("{http://www.w3.org/1999/xhtml}a"))
    assert [a.get("href") for a in anchors] == [i.href for i in items]
    for a, item in zip(anchors, items, strict=True):
        assert sum(1 for p in a.iterancestors() if p.tag == _OL) == item.level


# --- Property 15: ToC entry text extraction ---

_ROMAN_OK = ["I", "IV", "XII", "MCM", "XLIX"]
_ROMAN_BAD = ["ABC", "IIII", "VX"]
_WORDS = ["abc", "é", "Un", "1", " ", "\n", "  ", "« »"]
_TEXT_PART: st.SearchStrategy[tuple[str, str]] = st.one_of(
    st.sampled_from(_WORDS).map(lambda w: ("t", w)),
    st.just(("br", "")),
    st.just(("note", "")),
)
_PARTS = cast(st.SearchStrategy[Parts], st.lists(_TEXT_PART, min_size=1, max_size=4))
_EXTRAS: st.SearchStrategy[Parts] = st.lists(
    st.one_of(
        st.just(("br", "")),
        st.just(("note", "")),
        st.just(("t", " ")),
        st.just(("t", "\n")),
    ),
    max_size=3,
)


def _roman_parts(lead: Parts, numeral: str, tail: Parts) -> Parts:
    return [*lead, ("t", numeral), *tail]


_ROMAN_PARTS = st.builds(
    _roman_parts,
    _EXTRAS,
    st.sampled_from(_ROMAN_OK + _ROMAN_BAD),
    _EXTRAS,
)
_LANG = st.sampled_from([None, "en", "la"])
_KID: st.SearchStrategy[Kid] = st.one_of(
    st.tuples(
        st.sampled_from(["plain", "subtitle", "title", "ordinal", "other"]),
        _PARTS,
        _LANG,
    ),
    st.tuples(st.just("roman"), _ROMAN_PARTS, _LANG),
    st.tuples(st.just("label"), st.tuples(_PARTS, _PARTS), _LANG),
    st.tuples(st.just("skip"), _PARTS, _LANG),
)
_HEADING_TOKENS: st.SearchStrategy[list[str]] = st.sampled_from(
    [
        [],
        ["other"],
        ["fulltitle"],
        ["title"],
        ["title", "fulltitle"],
        ["z3998:roman"],
        ["z3998:ordinal"],
        ["z3998:ordinal", "title"],
        ["z3998:roman", "title"],
    ]
)
_HEADING = st.tuples(
    st.sampled_from(["h2", "hgroup"]),
    _HEADING_TOKENS,
    st.one_of(_PARTS, _ROMAN_PARTS),
    st.lists(_KID, max_size=4),
)
_KID_TYPE = {
    "subtitle": "subtitle",
    "title": "title",
    "roman": "z3998:roman",
    "ordinal": "z3998:ordinal",
    "other": "bridgehead",
}


def _p15_render(parts: Parts) -> str:
    """Serialize text parts as markup (text, ``br``, ``noteref`` link)."""
    out: list[str] = []
    for kind, value in parts:
        if kind == "t":
            out.append(value)
        elif kind == "br":
            out.append("<br/>")
        else:
            out.append('<a epub:type="noteref" href="#n1">9</a>')
    return "".join(out)


def _p15_ref_text(parts: Parts) -> str:
    """Oracle: text without noteref, ``br`` as a space, spaces collapsed."""
    raw = "".join(v if k == "t" else " " if k == "br" else "" for k, v in parts)
    return re.sub(r"[ \t\r\n]+", " ", raw).strip(" ")


def _p15_ref_roman(parts: Parts) -> str:
    """Oracle: the numeral text, which must belong to the canonical set."""
    text = _p15_ref_text(parts)
    if text not in tg.ROMAN:
        raise ValueError(text)
    return text


def _p15_xml(name: str, tokens: list[str], parts: Parts, kids: list[Kid]) -> str:
    """Serialize one heading with its children."""
    attr = f' epub:type="{" ".join(tokens)}"' if tokens else ""
    inner = [_p15_render(parts)]
    for index, (kind, kparts, klang) in enumerate(kids):
        tag = ("p", "h1", "h3", "h6")[index % 4]
        lang = f' xml:lang="{klang}"' if klang else ""
        if kind == "skip":
            inner.append(f'<div epub:type="title"{lang}/>')
        elif kind == "label":
            assert isinstance(kparts, tuple)
            label, number = kparts
            inner.append(
                f'<{tag}{lang}><span epub:type="se:label">{_p15_render(label)}</span> '
                f'<span epub:type="z3998:ordinal">{_p15_render(number)}</span></{tag}>'
            )
        else:
            assert isinstance(kparts, list)
            kattr = f' epub:type="{_KID_TYPE[kind]}"' if kind in _KID_TYPE else ""
            inner.append(f"<{tag}{kattr}{lang}>{_p15_render(kparts)}</{tag}>")
    return f"<{name}{attr}>{''.join(inner)}</{name}>"


def _p15_reference(
    name: str, tokens: list[str], parts: Parts, kids: list[Kid]
) -> tuple[str, str | None, str | None, bool, str | None] | None:
    """Oracle: Requirement 11.1 to 11.10 as a tuple, or None for a Build_Error."""
    try:
        if "z3998:roman" in tokens:
            roman = _p15_ref_roman(parts)
            return (roman, None, roman, False, None) if roman else None
        if "z3998:ordinal" in tokens:
            text = _p15_ref_text(parts)
            return (text, None, None, True, None) if text else None
        if "title" in tokens and "fulltitle" not in tokens:
            text = _p15_ref_text(parts)
            return (text, None, None, False, None) if text else None
        title = subtitle = roman = lang = None
        ordinal = False
        seen = 0
        for kind, kparts, klang in kids:
            if kind == "skip":
                continue
            if title and subtitle:
                break
            seen += 1
            if kind == "label":
                assert isinstance(kparts, tuple)
                if not title:
                    title = _p15_ref_text([*kparts[0], ("t", " "), *kparts[1]])
                    ordinal = True
            elif kind == "subtitle" or (
                kind == "title" and (title or roman or ordinal)
            ):
                assert isinstance(kparts, list)
                subtitle = _p15_ref_text(kparts)
                if roman or ordinal:
                    lang = klang or lang
            elif kind == "roman":
                assert isinstance(kparts, list)
                roman = _p15_ref_roman(kparts)
                title = title or roman
            elif kind == "ordinal":
                assert isinstance(kparts, list)
                if not title:
                    title, ordinal = _p15_ref_text(kparts), True
            elif kind == "title":
                assert isinstance(kparts, list)
                title = _p15_ref_text(kparts)
                lang = lang or klang
        if not seen and name != "hgroup":
            title = _p15_ref_text(parts)
        if not title:
            return None
        return title, subtitle or None, roman, ordinal, lang
    except ValueError:
        return None


@settings(max_examples=200, deadline=None)
@given(heading=_HEADING)
def test_property_entry_text_extraction(heading: Heading) -> None:
    """Property 15: ``_entry_text`` matches a reference implementation."""
    # Feature: build-commands, Property 15: ToC entry text extraction
    # Validates: Requirements 11.1-11.10
    name, tokens, parts, kids = heading
    if {"z3998:roman", "z3998:ordinal", "title"} & set(tokens) and (
        "fulltitle" not in tokens
    ):
        kids = []  # These headings take their whole text; children are not examined.
    heading = (name, tokens, parts, kids)
    markup = f"<div {_NSDECL}>{_p15_xml(*heading)}</div>"
    element = etree.fromstring(markup)[0]
    path = Path("chap-1.xhtml")
    expected = _p15_reference(*heading)
    if expected is None:
        with pytest.raises(BuildError, match=r"chap-1\.xhtml"):
            tg._entry_text(element, path)  # pyright: ignore[reportPrivateUsage]
        return
    entry = tg._entry_text(element, path)  # pyright: ignore[reportPrivateUsage]
    assert (
        entry.title,
        entry.subtitle,
        entry.roman,
        entry.ordinal,
        entry.lang,
    ) == expected
    assert entry.roman is None or entry.roman in tg.ROMAN


# --- Property 16: Landmark selection ---

_BACK_QUALIFYING = ["loi", "endnotes", "bibliography", "glossary", "index"]
_LM_TITLES = ["", "Lexique", "Notes"]
_LM_KIND = st.one_of(
    st.just(("title", "", False)),
    st.tuples(st.just("body"), st.sampled_from(["onbody", "onsection"]), st.booleans()),
    st.tuples(st.sampled_from(_BACK_QUALIFYING), st.just("backmatter"), st.booleans()),
    st.tuples(
        st.sampled_from(["dedication", "backmatter", "frontmatter", "colophon", ""]),
        st.just(""),
        st.booleans(),
    ),
)
_LM_FILE = st.tuples(_LM_KIND, st.sampled_from(_LM_TITLES), st.booleans())


@settings(max_examples=100, deadline=None)
@given(
    spec=st.lists(_LM_FILE, min_size=1, max_size=7).filter(
        lambda s: sum(1 for (k, _e, _f), _t, _l in s if k == "title") <= 1
    )
)
def test_property_landmark_selection(
    spec: list[tuple[tuple[str, str, bool], str, bool]],
) -> None:
    """Property 16: title page, first body matter, qualifying back matter only."""
    # Feature: build-commands, Property 16: Landmark selection
    # Validates: Requirements 13.1, 13.2, 13.3, 13.4, 13.5, 13.6
    files: list[TestFile] = []
    titlepages: list[tuple[str, str, str]] = []
    bodies: list[tuple[str, str, str]] = []
    backs: list[tuple[str, str, str]] = []
    for index, ((kind, extra, flip), title, lead) in enumerate(spec):
        name = f"f{index}.xhtml"
        body_attrs, section_type = "", kind
        if kind == "title":
            section_type = "frontmatter titlepage"
        elif kind == "body":
            if extra == "onbody":
                body_attrs, section_type = 'epub:type="bodymatter"', "chapter"
            else:
                section_type = "bodymatter chapter"
        elif kind in _BACK_QUALIFYING:
            section_type = f"{extra} {kind}" if not flip else f"{kind} {extra}"
        type_attr = f' epub:type="{section_type}"' if section_type else ""
        inner = ("<p/>" if lead else "") + f"<section{type_attr}/>"
        files.append(_file(name, body_attrs, inner, title))
        href = f"text/{name}"
        if kind == "title":
            titlepages.append(("titlepage", href, "Page de titre"))
        elif kind == "body":
            bodies.append(("bodymatter", href, "Le Livre"))
        elif kind in _BACK_QUALIFYING:
            backs.append(
                (f"backmatter {kind}", href, title or (kind[0].upper() + kind[1:]))
            )
    expected = titlepages + bodies[:1] + backs
    # The Landmark order is title page, body matter, back matter (Req 13.7).
    assert [(m.epub_type, m.href, m.title) for m in _run(files)] == expected
