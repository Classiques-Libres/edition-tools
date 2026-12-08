# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Example tests for lib/title_generator (Requirements 4, 15.2, 15.4, 15.6)."""

from typing import Required, TypedDict

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree

from edition_tools.lib.errors import BuildError
from edition_tools.lib.template_strings import load_strings
from edition_tools.lib.title_generator import deduce_title

NBSP = "\u00a0"


def title(body: str, lang: str = "en") -> str:
    """Deduce the title of a body fragment for a Book_Language."""
    root = etree.fromstring(
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops"><head/>'
        f"<body>{body}</body></html>"
    )
    return deduce_title(root, load_strings(lang), lang)


def test_titlepage_both_languages() -> None:
    """Req 4.1: a titlepage section gives the title-titlepage string."""
    body = '<section epub:type="titlepage"><h1>X</h1></section>'
    assert title(body, "en") == "Titlepage"
    assert title(body, "fr") == "Page de titre"


@pytest.mark.parametrize(
    ("epub_type", "children", "fr_sep"),
    [
        ("part", '<h2 epub:type="title">A</h2><p epub:type="subtitle">B</p>', True),
        ("halftitlepage", '<p epub:type="title">A</p>', True),
        ("chapter", '<p>A</p><p epub:type="subtitle">B</p>', True),
    ],
)
def test_hgroup_separator(epub_type: str, children: str, fr_sep: bool) -> None:
    """Req 4.7: the Subtitle_Separator depends on the language."""
    body = f'<section epub:type="{epub_type}"><hgroup>{children}</hgroup></section>'
    expected = {
        "part": ("A: B", f"A{NBSP}: B"),
        "halftitlepage": ("A", "A"),
        "chapter": ("A: B", f"A{NBSP}: B"),
    }[epub_type]
    assert title(body, "en") == expected[0]
    assert title(body, "fr") == expected[1]


def test_hgroup_subtitle_dropped_in_halftitlepage() -> None:
    """Req 4.5: halftitlepage drops subtitle children."""
    body = (
        '<section epub:type="halftitlepage"><hgroup><p>A</p>'
        '<p epub:type="subtitle">B</p></hgroup></section>'
    )
    assert title(body) == "A"


def test_hgroup_subtitle_dropped_when_first_is_title() -> None:
    """Req 4.6: plain ancestor with a title first child drops subtitles."""
    body = (
        '<section epub:type="chapter"><hgroup><h2 epub:type="title">A</h2>'
        '<p epub:type="subtitle">B</p></hgroup></section>'
    )
    assert title(body) == "A"


def test_hgroup_subtitle_kept_under_part() -> None:
    """Req 4.5/4.6: part keeps the subtitle even with a title first child."""
    body = (
        '<section epub:type="part"><hgroup><h2 epub:type="title">A</h2>'
        '<p epub:type="subtitle">B</p></hgroup></section>'
    )
    assert title(body, "fr") == f"A{NBSP}: B"


def test_hgroup_noteref_removed() -> None:
    """Req 4.3: noteref descendants are removed, their tail kept."""
    body = (
        '<section epub:type="chapter"><hgroup><h2>A<a epub:type="noteref" '
        'href="#n">1</a>b</h2></hgroup></section>'
    )
    assert title(body) == "Ab"


def test_hgroup_without_section_raises() -> None:
    """Req 4.4: a Title_Hgroup without ancestor section raises."""
    root = etree.fromstring(
        '<html xmlns="http://www.w3.org/1999/xhtml"><body><nav><hgroup><h2>A</h2>'
        "</hgroup></nav></body></html>"
    )
    with pytest.raises(BuildError):
        deduce_title(root, load_strings("en"), "en")


def test_hgroup_without_child_raises() -> None:
    """Req 4.8: an empty hgroup raises."""
    with pytest.raises(BuildError):
        title('<section epub:type="chapter"><hgroup/></section>')


def test_bare_heading_with_noteref() -> None:
    """Req 4.9: first heading of the Root_Section, noterefs removed."""
    body = (
        '<section epub:type="chapter"><h2>Un <i>titre</i>'
        '<a epub:type="noteref" href="#n">1</a></h2><h3>Autre</h3></section>'
    )
    assert title(body, "fr") == "Un titre"


def test_frontispiece() -> None:
    """Req 4.10: frontispiece token gives title-frontispiece."""
    body = '<section epub:type="z3998:frontispiece"><img/></section>'
    assert title(body, "en") == "Frontispiece"
    assert title(body, "fr") == "Frontispice"


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_every_title_type_token(lang: str) -> None:
    """Req 4.11: every title-type-<token> string is returned."""
    strings = load_strings(lang)
    tokens = [k[len("title-type-") :] for k in strings if k.startswith("title-type-")]
    assert tokens
    for token in tokens:
        body = f'<section epub:type="{token}"><p>x</p></section>'
        assert title(body, lang) == strings[f"title-type-{token}"]


def test_type_token_skips_namespaced_tokens() -> None:
    """Req 4.10: the first token without a colon is used."""
    body = '<section epub:type="z3998:fiction preface"><p>x</p></section>'
    assert title(body, "en") == "Preface"


def test_fallback_capitalization() -> None:
    """Req 4.11: unknown tokens are capitalized per language."""
    body = '<section epub:type="my-odd-type"><p>x</p></section>'
    assert title(body, "en") == "My Odd Type"
    assert title(body, "fr") == "My odd type"


def test_empty_result() -> None:
    """Req 4.12: no rule applies gives the empty string."""
    assert title("<p>x</p>") == ""
    assert title("<section><p>x</p></section>") == ""


def test_whitespace_normalization() -> None:
    """Req 4.13: whitespace runs, U+2060 and NBSP handling per language."""
    h2 = f"  A\n\t b\u2060{NBSP}c\u202f; "
    body = f'<section epub:type="chapter"><h2>{h2}</h2></section>'
    assert title(body, "en") == "A b c\u202f;"
    assert title(body, "fr") == f"A b{NBSP}c\u202f;"


def test_same_output_under_either_cli_locale(monkeypatch: pytest.MonkeyPatch) -> None:
    """Req 15.6: the CLI locale does not change the book text."""
    body = '<section epub:type="preface"><p>x</p></section>'
    results: list[tuple[str, str]] = []
    for loc in ("en_US", "fr_FR"):
        monkeypatch.setattr(
            "edition_tools.i18n.locale.getlocale",
            lambda loc=loc: (loc, "UTF-8"),
        )
        results.append((title(body, "fr"), title(body, "en")))
    assert results[0] == results[1] == ("Préface", "Preface")


# --- Property 1: model-based check against a reference decision tree -----------

_WORD = st.text(alphabet="abcdéxyz", min_size=1, max_size=5)
_TEXT = st.lists(_WORD, min_size=1, max_size=3).map(" ".join)
_DIVISIONS = ["part", "division", "volume"]
_ANCESTOR_TOKENS = [*_DIVISIONS, "halftitlepage", "chapter"]
_LONE_TOKENS = [
    "preface",
    "epigraph",
    "odd-type",
    "a",
    "z3998:fiction",
    "z3998:frontispiece",
]


class HeadingChild(TypedDict):
    """A generated heading child."""

    tag: str
    type: str
    text: str
    noteref: bool
    tail: str


class Shape(TypedDict, total=False):
    """A generated title-page structure."""

    kind: Required[str]
    tag: str
    tokens: list[str]
    kids: list[HeadingChild]
    level: int
    text: str
    noteref: bool
    strings: Required[dict[str, str]]


@st.composite
def _shapes(draw: st.DrawFn) -> Shape:
    """Draw a body shape of the Title_Generator's documented kinds."""
    kind = draw(st.sampled_from(["titlepage", "hgroup", "heading", "lone", "none"]))
    shape: Shape = {"kind": kind, "strings": {}}
    if kind == "hgroup":
        shape["tag"] = draw(st.sampled_from(["section", "article"]))
        shape["tokens"] = draw(st.lists(st.sampled_from(_ANCESTOR_TOKENS), max_size=3))
        shape["kids"] = draw(
            st.lists(
                st.builds(
                    HeadingChild,
                    tag=st.sampled_from(["p", "h2"]),
                    type=st.sampled_from(["", "title", "subtitle"]),
                    text=_TEXT,
                    noteref=st.booleans(),
                    tail=st.sampled_from(["", "z"]),
                ),
                min_size=1,
                max_size=3,
            )
        )
    elif kind == "heading":
        shape["level"] = draw(st.integers(1, 6))
        shape["text"] = draw(_TEXT)
        shape["noteref"] = draw(st.booleans())
    elif kind == "lone":
        shape["tokens"] = draw(st.lists(st.sampled_from(_LONE_TOKENS), max_size=3))
    keys = ["title-titlepage", "title-frontispiece"]
    keys += [f"title-type-{t}" for t in _LONE_TOKENS if ":" not in t]
    shape["strings"] = draw(
        st.dictionaries(st.sampled_from(keys), _TEXT, min_size=len(keys))
    )
    return shape


def _epub_type(tokens: list[str]) -> str:
    """Render an ``epub:type`` attribute (nothing for an empty list)."""
    return f' epub:type="{" ".join(tokens)}"' if tokens else ""


def _inline(text: str, noteref: bool, tail: str = "") -> str:
    """Render text with an optional noteref followed by a tail."""
    note = '<a epub:type="noteref" href="#n">1</a>' if noteref else ""
    return f"{text}{note}{tail}"


def _render(shape: Shape) -> str:
    """Render a shape as a body fragment."""
    kind = shape["kind"]
    if kind == "titlepage":
        return '<section epub:type="titlepage"><h1>X</h1></section>'
    if kind == "hgroup":
        assert "kids" in shape and "tag" in shape and "tokens" in shape
        kids = "".join(
            f"<{k['tag']}{_epub_type([k['type']] if k['type'] else [])}>"
            f"{_inline(k['text'], k['noteref'], k['tail'])}</{k['tag']}>"
            for k in shape["kids"]
        )
        tag = shape["tag"]
        return f"<{tag}{_epub_type(shape['tokens'])}><hgroup>{kids}</hgroup></{tag}>"
    if kind == "heading":
        assert "level" in shape and "text" in shape and "noteref" in shape
        h = f"h{shape['level']}"
        inner = _inline(shape["text"], shape["noteref"])
        return f"<section><{h}>{inner}</{h}><h6>other</h6></section>"
    if kind == "lone":
        assert "tokens" in shape
        return f"<section{_epub_type(shape['tokens'])}><p>x</p></section>"
    return "<p>x</p>"


def _reference(shape: Shape, lang: str) -> str:
    """Apply Requirement 4's criteria directly to a shape (the oracle)."""
    strings = shape["strings"]
    kind = shape["kind"]
    if kind == "titlepage":
        return strings["title-titlepage"]
    if kind == "hgroup":
        assert "kids" in shape and "tokens" in shape
        kids = shape["kids"]
        if not (set(shape["tokens"]) & set(_DIVISIONS)) and (
            "halftitlepage" in shape["tokens"] or kids[0]["type"] == "title"
        ):
            kids = [k for k in kids if k["type"] != "subtitle"]
        texts = [k["text"] + k["tail"] for k in kids]
        if not texts:
            return ""
        if len(texts) == 1:
            return texts[0]
        return texts[0] + ("\u00a0: " if lang == "fr" else ": ") + texts[1]
    if kind == "heading":
        assert "text" in shape
        return shape["text"]
    if kind == "lone":
        assert "tokens" in shape
        tokens = shape["tokens"]
        if "z3998:frontispiece" in tokens:
            return strings["title-frontispiece"]
        plain = [t for t in tokens if ":" not in t]
        if not plain:
            return ""
        key = f"title-type-{plain[0]}"
        if key in strings:
            return strings[key]
        words = plain[0].split("-")
        if lang == "en":
            return " ".join(w[0].upper() + w[1:] for w in words)
        return (" ".join(words))[0].upper() + " ".join(words)[1:]
    return ""


# Feature: build-commands, Property 1: Title deduction matches the reference decision tree  # noqa: E501
@settings(max_examples=100)
@given(shape=_shapes(), lang=st.sampled_from(["en", "fr"]))
def test_property_title_matches_reference(shape: Shape, lang: str) -> None:
    """Validates: Requirements 4.1-4.3, 4.5-4.7, 4.9-4.12, 15.6."""
    root = etree.fromstring(
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops"><head/>'
        f"<body>{_render(shape)}</body></html>"
    )
    strings = {**load_strings(lang), **shape["strings"]}
    expected = _reference(shape, lang)
    for loc in ("en_US", "fr_FR"):
        with pytest.MonkeyPatch.context() as mp:
            mp.setattr(
                "edition_tools.i18n.locale.getlocale",
                lambda loc=loc: (loc, "UTF-8"),
            )
            assert deduce_title(root, strings, lang) == expected


# --- Property 2: normalization against an independent character-level oracle --

_XML_WS = " \t\r\n"
_CHUNK = st.one_of(
    st.text(alphabet="abcdéxyz0129", min_size=1, max_size=4),
    st.text(alphabet=_XML_WS, min_size=1, max_size=4),
    st.sampled_from(["\u2060", NBSP, "\u202f"]),
)


def _oracle_normalize(raw: str, lang: str) -> str:
    """Normalize a title one character at a time (independent of the code)."""
    out: list[str] = []
    pending_space = False
    for ch in raw:
        if ch == "\u2060":
            continue
        if ch == NBSP and lang != "fr":
            ch = " "
        if ch in _XML_WS:
            pending_space = bool(out)
            continue
        if pending_space:
            out.append(" ")
            pending_space = False
        out.append(ch)
    return "".join(out)


# Feature: build-commands, Property 2: Title normalization
@settings(max_examples=200)
@given(
    chunks=st.lists(_CHUNK, max_size=12),
    lang=st.sampled_from(["fr", "en", "de", ""]),
)
def test_property_title_normalization(chunks: list[str], lang: str) -> None:
    """Validates: Requirements 4.13, 15.4."""
    raw = "".join(chunks)
    expected = _oracle_normalize(raw, lang)
    root = etree.fromstring(
        '<html xmlns="http://www.w3.org/1999/xhtml"><head/><body>'
        f"<section><h2>{raw}</h2></section></body></html>"
    )
    got = deduce_title(root, load_strings(lang or "en"), lang)
    assert got == expected
    # Idempotent: normalizing the output again changes nothing.
    assert _oracle_normalize(got, lang) == got
    assert "\u2060" not in got
    assert "  " not in got
    assert got == got.strip(" ")


# --- Property 3: Title_Hgroup structural guards ---------------------------------


# Feature: build-commands, Property 3: Title_Hgroup structural guards
@settings(max_examples=150)
@given(
    outer=st.sampled_from(["nav", "section", "article"]),
    inner=st.sampled_from(["", "section", "article"]),
    depth=st.integers(0, 3),
    kids=st.lists(_TEXT, max_size=3),
)
def test_property_title_hgroup_guards(
    outer: str, inner: str, depth: int, kids: list[str]
) -> None:
    """Validates: Requirements 4.4, 4.8."""
    inner_tag = inner if outer == "nav" else ""
    has_section = outer != "nav" or bool(inner_tag)
    body = "<hgroup>" + "".join(f"<p>{k}</p>" for k in kids) + "</hgroup>"
    body = "<div>" * depth + body + "</div>" * depth
    if inner_tag:
        body = f"<{inner_tag}>{body}</{inner_tag}>"
    body = f"<{outer}>{body}</{outer}>"
    if not has_section:
        with pytest.raises(BuildError, match="no ancestor section"):
            title(body)
    elif not kids:
        with pytest.raises(BuildError, match="no title found"):
            title(body)
    else:
        assert title(body) == ": ".join(kids[:2])
