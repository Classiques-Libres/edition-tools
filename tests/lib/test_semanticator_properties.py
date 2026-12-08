# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for edition_tools.lib.semanticator.

The module-level strategies build French and English XHTML documents as text;
they are shared by the Semanticator properties of the semanticate-command spec.
"""

import copy
import re
import unicodedata
from pathlib import Path

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.lib.cleaner import format_tree, parse_markup
from edition_tools.lib.semanticator import NS, semanticate_tree
from edition_tools.lib.semantics.registry import rule_key
from edition_tools.lib.typographer import (
    Block,
    collect_block,
    is_protected,
    language,
)
from edition_tools.lib.xhtml import XHTML_NAMESPACE, localname

XHTML = Path("chapter.xhtml")
OPS = "http://www.idpf.org/2007/ops"

ALPHABET = "abcdeéèàçAEÉMNOIVXL0123456789 \u00a0\u202f.,;:!?'-«»()"
"""Characters drawn one by one into generated text."""

TOKENS = (
    "M.",
    "M. Dupont",
    "Mme",
    "Mme. Bovary",
    "Mlle",
    "St-Jean",
    "Ste",
    "XIX",
    "XIX<sup>e</sup>",
    "François I<sup>er</sup>",
    "Louis XIV",
    "t. II",
    "chap. IV",
    "5 km",
    "5km",
    "12\u00a0kg",
    "3 ft.",
    "10 mph",
    "etc.",
    "etc",
    "N.B.",
    "A.D.",
    "AD",
    "a.m.",
    "Ph.D.",
    "U.S.A.",
    "http://a.b/c",
    "www.x.fr",
    "Mr.",
    "Mr",
    "Mrs. Smith",
    "Dr.",
    "iv",
    "I",
    "le",
    "the",
    "dit",
    " ",
    "\u00a0",
    "\u202f",
    ".",
    ", ",
    " ; ",
    " !",
)
"""Sampled tokens that trigger the French and English rules."""

ENGLISH_ALPHABET = ALPHABET.replace("E", "").replace("M", "").replace("N", "")
"""ALPHABET without the letters that form Req 8.3 rewrites (`NE`, `EE`, `MA`)."""

ENGLISH_TOKENS = (
    "M. Dupont",
    "Mr.",
    "Mr",
    "Mrs. Smith",
    "Dr.",
    "Messrs.",
    "Jr.",
    "St. Paul",
    "St.\u00a0Paul",
    "St",
    "etc.",
    "etc",
    "Vol.",
    "No. 5",
    "p. 3",
    "inst.",
    "i.e.",
    "e.g.",
    "Thos.",
    "1D",
    "5s.",
    "4to",
    "Louis XIV",
    "XIXth",
    "iv",
    "i",
    "I",
    "list",
    "Mix",
    "the",
    " ",
    "\u00a0",
    "\u202f",
    ".",
    ", ",
    " ; ",
    " !",
)
"""English tokens that trigger rules without any Req 10.3 character rewrite."""


def _texts(alphabet: str, tokens: tuple[str, ...]) -> st.SearchStrategy[str]:
    """Return a strategy joining characters of ``alphabet`` and sampled ``tokens``."""
    return st.lists(
        st.one_of(st.text(alphabet, max_size=4), st.sampled_from(tokens)), max_size=6
    ).map("".join)


text = _texts(ALPHABET, TOKENS)
"""Strategy for text content (may hold ``sup`` markup, never ``&`` or ``<``)."""

plain_text = st.text(ALPHABET.replace("-", ""), max_size=8)
"""Strategy for text without markup (for comments and attributes)."""

LANG_ATTRS = (
    "",
    "",
    ' xml:lang="en"',
    ' xml:lang="fr"',
    ' xml:lang="de"',
    ' xml:lang=""',
)
"""Optional language attributes of generated inline elements."""

ABBR_WORDS = ("M.", "Mme", "etc.", "N.B.", "Mr.", "Dr.", "A.D.", "St")
"""Candidate abbreviations wrapped in existing ``abbr`` elements."""

ROMAN_WORDS = ("XIX", "IV", "I", "XIV", "iv")
"""Candidate Roman_Numerals wrapped in existing ``span`` elements."""

leaves = st.one_of(
    text,
    plain_text.map(lambda s: f"<!--{s}-->"),
    st.just("<br/>"),
    text.map(lambda s: f"<code>{s}</code>"),
    st.sampled_from(ABBR_WORDS).map(lambda s: f"<abbr>{s}</abbr>"),
    st.sampled_from(ABBR_WORDS).map(
        lambda s: f'<abbr epub:type="z3998:name-title">{s}</abbr>'
    ),
    st.sampled_from(ROMAN_WORDS).map(
        lambda s: f'<span epub:type="z3998:roman">{s}</span>'
    ),
)
"""Strategy for one leaf node's markup."""


@st.composite
def _inline(
    draw: st.DrawFn,
    children: st.SearchStrategy[str],
    lang_attrs: tuple[str, ...] = LANG_ATTRS,
    tags: tuple[str, ...] = ("i", "em", "span"),
) -> str:
    """Draw an element of ``tags``, maybe with a language, around children.

    A tag may carry attributes (``span epub:type="z3998:roman"``).
    """
    tag = draw(st.sampled_from(tags))
    attrs = draw(st.sampled_from(lang_attrs))
    content = "".join(draw(st.lists(children, max_size=3)))
    return f"<{tag}{attrs}>{content}</{tag.split()[0]}>"


inline_content = st.recursive(leaves, _inline, max_leaves=10)
"""Strategy for one node's markup inside a Block_Text (text, inline, leaves)."""


@st.composite
def blocks(draw: st.DrawFn, inline: st.SearchStrategy[str] = inline_content) -> str:
    """Draw a ``p``, ``blockquote`` or ``ul > li`` block with ``inline`` content."""
    content = "".join(draw(st.lists(inline, max_size=5)))
    kind = draw(st.sampled_from(("p", "blockquote", "li")))
    if kind == "li":
        return f"<ul><li>{content}</li></ul>"
    return f"<{kind}>{content}</{kind}>"


def document(body: str, lang: str, *, epub: bool = True) -> str:
    """Wrap ``body`` markup in an XHTML document whose root language is ``lang``.

    Line breaks separate ``head``, ``body`` and the blocks, so that ``html`` and
    ``body`` are not Mixed_Content_Elements. ``epub`` declares the OPS prefix on
    the root; without it, ``body`` must not use ``epub:type``.
    """
    binding = f' xmlns:epub="{OPS}"' if epub else ""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<html xmlns="http://www.w3.org/1999/xhtml"{binding} xml:lang="{lang}">\n'
        f"<head><title>t</title></head>\n<body>\n{body}\n</body>\n</html>\n"
    )


@st.composite
def documents(
    draw: st.DrawFn,
    langs: tuple[str, ...] = ("fr", "en"),
    block: st.SearchStrategy[str] | None = None,
) -> str:
    """Draw a French or English XHTML document of one to four blocks.

    The OPS ``epub`` prefix is declared on the root when the body uses it, and
    sometimes otherwise, so that the first pass may have to add it.
    """
    lang = draw(st.sampled_from(langs))
    body = "\n".join(
        draw(st.lists(blocks() if block is None else block, min_size=1, max_size=4))
    )
    epub = "epub:" in body or draw(st.booleans())
    return document(body, lang, epub=epub)


def paragraphs(
    lang: str, chars: st.SearchStrategy[str] = text
) -> st.SearchStrategy[str]:
    """Return a strategy for ``lang`` documents holding one ``p`` element.

    Inline elements carry no language attribute, so the whole paragraph is
    ``lang`` text drawn from ``chars``; the leading word makes the ``p`` a
    Mixed_Content_Element.
    """
    inline = st.recursive(
        st.one_of(chars, st.just("<br/>")),
        lambda children: _inline(children, ("",)),
        max_leaves=10,
    )
    return st.lists(inline, max_size=5).map(
        lambda parts: document(f"<p>Le {''.join(parts)}</p>", lang, epub=False)
    )


def semanticate_markup(markup: str) -> str:
    """Parse, semanticate and format ``markup``; return the Formatted_Output."""
    tree = parse_markup(markup, path=XHTML, ns=NS)
    semanticate_tree(tree, path=XHTML)
    return format_tree(tree, path=XHTML, ns=NS)


# Feature: semanticate-command, Property 1: Idempotence
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(documents())
def test_idempotence_property(markup: str) -> None:
    """Semanticating the Formatted_Output of a first pass changes nothing.

    **Validates: Requirements 10.1, 5.9, 6.4, 9.7, 11.8**
    """
    first = semanticate_markup(markup)
    assert semanticate_markup(first) == first


MEASUREMENT = re.compile(
    "(?<![0-9])([0-9]+)[ \t\r\n\u00a0\u202f\u2009]*(mm|cm|km|mg|cg|kg|ml|cl)"
    "(?![^\\W_]|['\u2019\\-\u2011])"
)
"""A digit run, an optional Space_Run and a metric unit of Requirement 7.1."""


def _paragraph_text(tree: LxmlElementTree) -> str:
    """Return the text and tail characters of the first ``p`` (tags ignored).

    Each ``br`` counts as one U+0000, as it is a separator of the Block_Text.
    """
    p = copy.deepcopy(tree.find(".//{http://www.w3.org/1999/xhtml}p"))
    assert p is not None
    for br in p.iter("{*}br"):
        br.text = "\ue000"  # lxml rejects U+0000 in text: swap it in afterwards
    return "".join(p.itertext()).replace("\ue000", "\x00")


def _measurements_normalized(chars: str) -> str:
    """Replace the Space_Run (or nothing) before each Req 7.1 unit with one NBSP.

    Digits inside a URL_Token are not Eligible_Text (Req 3.2), so they are skipped.
    """
    urls = [
        range(m.start(), m.end())
        for m in URL_TOKEN.finditer(chars)
        if URL_SHAPE.search(m.group())
    ]

    def normalize(m: re.Match[str]) -> str:
        """Return the normalized measurement, or ``m`` itself inside a URL_Token."""
        if any(m.start() in url for url in urls):
            return m.group()
        return f"{m.group(1)}\u00a0{m.group(2)}"

    return MEASUREMENT.sub(normalize, chars)


# Feature: semanticate-command, Property 2: French text invariant
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(paragraphs("fr"))
def test_french_text_invariant_property(markup: str) -> None:
    """French ``p`` characters are unchanged, except the NBSP before metric units.

    **Validates: Requirements 10.2**
    """
    tree = parse_markup(markup, path=XHTML, ns=NS)
    before = _paragraph_text(tree)
    semanticate_tree(tree, path=XHTML)
    after = _paragraph_text(tree)
    assert after == _measurements_normalized(before)


# Feature: semanticate-command, Property 3: English text invariant
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(paragraphs("en", _texts(ENGLISH_ALPHABET, ENGLISH_TOKENS)))
def test_english_text_invariant_property(markup: str) -> None:
    """English ``p`` characters without Req 10.3 rewrites are unchanged.

    **Validates: Requirements 10.3**
    """
    tree = parse_markup(markup, path=XHTML, ns=NS)
    before = _paragraph_text(tree)
    semanticate_tree(tree, path=XHTML)
    assert _paragraph_text(tree) == before


P4_ID = "data-p4"
"""Test-only attribute naming each input element, so inserted ones have none."""

URL_TOKEN = re.compile(r"[^\s\x00\x01\u2013\u2014]+")
URL_SHAPE = re.compile(r"\A[A-Za-z][A-Za-z0-9+.-]*://|\Awww\.|[^\W_]@[^\W_]")
"""URL_Token split and shape, as defined in the typogrify-command spec."""

protected_leaves = st.one_of(
    leaves,
    text.map(lambda s: f"<pre>{s}</pre>"),
    st.sampled_from(("http://a.b/M.", "https://x.fr/XIV", "www.Mme.fr", "a@b.etc")),
)
"""Leaves plus ``pre`` elements and URL_Tokens holding rule triggers."""


def _nfc(value: str | None) -> str:
    """Return the NFC form of a text or tail value (empty for None)."""
    return unicodedata.normalize("NFC", value or "")


def _flatten(element: LxmlElement, out: list[str], inserted: list[range]) -> None:
    r"""Append the Block_Text characters below ``element`` to ``out``.

    Protected_Elements become ``\x00`` and ``br`` ``\x01``; comments contribute
    only their tails. The span of each element without :data:`P4_ID` (inserted
    by the Semanticator) is appended to ``inserted``.
    """
    out.append(element.text or "")
    for child in element:
        if not isinstance(child.tag, str):
            pass
        elif is_protected(child):
            out.append("\x00")
        elif localname(child) == "br":
            out.append("\x01")
        else:
            start = len("".join(out))
            _flatten(child, out, inserted)
            if child.get(P4_ID) is None:
                inserted.append(range(start, len("".join(out))))
        out.append(child.tail or "")


def _url_tokens(body: LxmlElement) -> list[str]:
    """Return the URL_Tokens of ``body``; assert no inserted element touches one."""
    out: list[str] = []
    inserted: list[range] = []
    _flatten(body, out, inserted)
    tokens = [
        m for m in URL_TOKEN.finditer("".join(out)) if URL_SHAPE.search(m.group())
    ]
    for m in tokens:
        assert not any(
            span.start < m.end() and m.start() < span.stop for span in inserted
        ), m.group()
    return [m.group() for m in tokens]


def _check_unchanged(
    before: LxmlElement, after: dict[str, LxmlElement], inherited: str | None
) -> None:
    """Assert the Property 4 regions at or below ``before`` are unchanged in ``after``.

    Protected_Elements must serialize identically; Semantic_Elements keep their
    characters and gain no descendant; unregistered elements keep their own text,
    their children and the tails of those children.
    """
    ident = before.get(P4_ID)
    assert ident is not None
    out = after[ident]
    if is_protected(before):
        # lxml prints in-scope declarations of ancestors: drop the root xmlns:epub
        # that semanticate may add (Req 8), which is not a change of the element.
        epub = f' xmlns:epub="{OPS}"'
        expected = _nfc(etree.tostring(before, encoding="unicode", with_tail=False))
        actual = etree.tostring(out, encoding="unicode", with_tail=False)
        assert actual.replace(epub, "") == expected.replace(epub, "")
        return
    if localname(before) == "abbr" or "z3998:roman" in before.get(f"{{{OPS}}}type", ""):
        assert "".join(out.itertext()) == _nfc("".join(before.itertext()))
        assert len(list(out.iter())) == len(list(before.iter()))
        return
    lang = language(before, inherited)
    if rule_key(lang) is None:
        assert _nfc(out.text) == _nfc(before.text)
        assert [c.get(P4_ID) for c in out] == [c.get(P4_ID) for c in before]
        assert [_nfc(c.tail) for c in out] == [_nfc(c.tail) for c in before]
    for child in before.iterchildren(etree.Element):
        _check_unchanged(child, after, lang)


# Feature: semanticate-command, Property 4: Protected, URL and foreign text unchanged
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(documents(block=blocks(st.recursive(protected_leaves, _inline, max_leaves=10))))
def test_protected_url_foreign_unchanged_property(markup: str) -> None:
    """Protected, URL_Token, Semantic_Element and unregistered text is unchanged.

    **Validates: Requirements 3.2, 3.3, 10.4**
    """
    tree = parse_markup(markup, path=XHTML, ns=NS)
    for i, element in enumerate(tree.getroot().iter(etree.Element)):
        element.set(P4_ID, str(i))
    before = copy.deepcopy(tree)
    semanticate_tree(tree, path=XHTML)
    after: dict[str, LxmlElement] = {}
    for element in tree.getroot().iter(etree.Element):
        ident = element.get(P4_ID)
        if ident is not None:
            after[ident] = element
    body_before = before.find(f"{{{XHTML_NAMESPACE}}}body")
    body_after = tree.find(f"{{{XHTML_NAMESPACE}}}body")
    assert body_before is not None and body_after is not None
    assert _url_tokens(body_after) == [_nfc(u) for u in _url_tokens(body_before)]
    _check_unchanged(body_before, after, language(before.getroot(), None))


def test_rewrite_does_not_create_url_token() -> None:
    """``Ph.D.`` glued to a URL is not split into ``Ph. D.http://`` (shrunk failure)."""
    markup = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="fr">\n'
        "<head><title>t</title></head>\n<body>\n"
        '<p><i xml:lang="en">:Ph.D.</i>http://a.b/M.</p>\n</body>\n</html>\n'
    )
    tree = parse_markup(markup, path=XHTML, ns=NS)
    semanticate_tree(tree, path=XHTML)
    assert "Ph. D." not in etree.tostring(tree, encoding="unicode")


EPUB_TYPE = f"{{{OPS}}}type"
"""Clark name of the Epub_Type attribute."""

NESTING_TAGS = ("i", "em", "span", "abbr", 'span epub:type="z3998:roman"')
"""Inline tags of Property 5: existing Semantic_Elements may wrap candidates."""


def _is_semantic(element: LxmlElement) -> bool:
    """Return True if ``element`` is an ``abbr`` or carries ``z3998:roman``."""
    return (
        localname(element) == "abbr"
        or "z3998:roman" in (element.get(EPUB_TYPE) or "").split()
    )


def _strip(element: LxmlElement) -> None:
    """Remove ``element``, merging its text and tail into the preceding text."""
    parent = element.getparent()
    assert parent is not None
    joined = (element.text or "") + (element.tail or "")
    previous = element.getprevious()
    if previous is None:
        parent.text = (parent.text or "") + joined
    else:
        previous.tail = (previous.tail or "") + joined
    parent.remove(element)


def _assert_same_structure(before: LxmlElement, after: LxmlElement) -> None:
    """Assert ``after`` has the elements, attributes and comments of ``before``.

    Only an ``abbr`` may gain Epub_Type or ``class`` tokens, appended after the
    existing ones (Requirement 9).
    """
    assert after.tag == before.tag
    if isinstance(before.tag, str):
        for key in set(before.attrib) | set(after.attrib):
            old, new = before.get(key), after.get(key)
            if old == new:
                continue
            assert key in (EPUB_TYPE, "class"), key
            assert localname(before) == "abbr", key
            tokens = (old or "").split()
            assert new is not None
            assert new.split()[: len(tokens)] == tokens
    else:
        assert after.text == before.text
    assert len(after) == len(before)
    for old_child, new_child in zip(before, after, strict=True):
        _assert_same_structure(old_child, new_child)


# Feature: semanticate-command, Property 5: Structure and nesting invariant
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    documents(
        block=blocks(
            st.recursive(
                protected_leaves,
                lambda children: _inline(children, tags=NESTING_TAGS),
                max_leaves=10,
            )
        )
    )
)
def test_structure_and_nesting_property(markup: str) -> None:
    """Only text-only ``abbr``/``span`` are inserted, outside head and protections.

    **Validates: Requirements 3.4, 3.11, 10.5**
    """
    tree = parse_markup(markup, path=XHTML, ns=NS)
    for i, element in enumerate(tree.getroot().iter(etree.Element)):
        element.set(P4_ID, str(i))
    before = copy.deepcopy(tree)
    semanticate_tree(tree, path=XHTML)
    inserted = [e for e in tree.getroot().iter(etree.Element) if e.get(P4_ID) is None]
    for element in inserted:
        assert localname(element) in ("abbr", "span")
        assert len(element) == 0
        for ancestor in element.iterancestors():
            assert localname(ancestor) != "head"
            assert not is_protected(ancestor)
            assert not _is_semantic(ancestor)
    for element in inserted:
        _strip(element)
    _assert_same_structure(before.getroot(), tree.getroot())


EPUB_TYPE_VALUE = re.compile('epub:type="([^"]*)"')
"""An Epub_Type attribute in serialized markup (the test documents use ``"``)."""


# Feature: semanticate-command, Property 6: Well-formed output with one OPS epub binding
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(documents(block=blocks(st.recursive(protected_leaves, _inline, max_leaves=10))))
def test_well_formed_output_property(markup: str) -> None:
    """Output with an Epub_Type insertion re-parses and binds ``epub`` once to OPS.

    **Validates: Requirements 3.9, 10.6**
    """
    output = semanticate_markup(markup)
    if EPUB_TYPE_VALUE.findall(output) == EPUB_TYPE_VALUE.findall(markup):
        return  # no epub:type insertion: outside the property
    root = parse_markup(output, path=XHTML, ns=NS).getroot()
    assert output.count("xmlns:epub=") == 1
    assert root.nsmap.get("epub") == OPS
    for element in root.iter(etree.Element):
        assert element.nsmap.get("epub") == OPS


# --- code-quality-refactor: preservation oracle (task 2) ---------------------
# Copies of F's offset logic, taken before code-quality-refactor task 4.13
# replaces it with ``Block.spans``: ``_old_after_offset`` is the offset formula of
# ``semanticator._after`` (generalized to any owner) and ``_old_owner_value`` the
# value rebuilt by ``semanticator._splice``. ``localname``/``is_protected`` are
# inlined, so task 4.2 (``typographer.localname`` -> ``xhtml.localname``) does
# not touch them. Task 4.13 deleted ``_after``; the property compares the copies
# with ``Block.spans``.
_OLD_PROTECTED = frozenset(
    {"pre", "code", "kbd", "samp", "var", "script", "style", "math", "svg"}
)


def _old_localname(element: LxmlElement) -> str:
    """Return the local name of an element (F's ``typographer.localname``)."""
    return etree.QName(element).localname


def _old_after_offset(block: Block, k: int) -> int:
    """Return the Block_Text offset of owner ``k`` as F's ``_after`` computed it.

    The NFC length of every earlier node plus one sentinel before the tail of each
    Protected_Element or ``br`` up to and including node ``k``.
    """
    return (
        sum(
            len(unicodedata.normalize("NFC", value or ""))
            for value in block.originals[:k]
        )
        + sum(
            kind == "tail"
            and isinstance(element.tag, str)  # comments and PIs have no sentinel
            and (
                _old_localname(element) in _OLD_PROTECTED
                or _old_localname(element) == "br"
            )
            for element, kind in block.nodes[: k + 1]
        )
    )


def _old_owner_value(block: Block, k: int) -> str:
    """Return the characters owned by ``k``, as F's ``_splice`` rebuilt them."""
    text = block.text
    return "".join(c for c, m in zip(text.text, text.meta, strict=True) if m.owner == k)


offset_leaves = st.one_of(
    text,
    plain_text.map(lambda s: f"<!--{s}-->"),
    plain_text.map(lambda s: f"<?pi {s}?>"),
    st.just("<br/>"),
    text.map(lambda s: f"<code>{s}</code>"),
    text.map(lambda s: f"<pre>{s}</pre>"),
    st.sampled_from(ABBR_WORDS).map(lambda s: f"<abbr>{s}</abbr>"),
    st.sampled_from(("e\u0301", "A\u030a", "\u212b")),  # NFC changes them
)
"""Leaves of a paragraph: text, comments, PIs, ``br``, protected, ``abbr``."""

offset_paragraphs = st.lists(
    st.recursive(
        offset_leaves,
        lambda children: _inline(children, ("",), ("i", "em", "abbr")),
        max_leaves=12,
    ),
    max_size=6,
).map(lambda parts: document(f"<p>Le {''.join(parts)}</p>", "fr", epub=False))
"""French documents holding one ``p`` with nested inline content."""


# Feature: code-quality-refactor, Property 6: Per-owner spans equal the old offsets
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(offset_paragraphs)
def test_old_offsets_agree_with_semanticator_property(markup: str) -> None:
    """``Block.spans`` equal F's ``_after`` offsets and ``_splice`` values.

    For every owner ``k``, ``spans[k][0]`` is F's offset and the span slice is
    the value F's ``_splice`` rebuilt (the NFC original); for a non-empty owner
    the start is also F's ``first`` index.

    **Validates: Requirements 2.22, 3.8**
    """
    tree = parse_markup(markup, path=XHTML, ns=NS)
    p = tree.find(f".//{{{XHTML_NAMESPACE}}}p")
    assert p is not None
    block = collect_block(p, "fr")
    text = block.text.text
    for k, original in enumerate(block.originals):
        start, end = block.spans[k]
        value = _old_owner_value(block, k)
        assert start == _old_after_offset(block, k)
        assert text[start:end] == value
        assert value == _nfc(original)
        if value:
            first = next(i for i, m in enumerate(block.text.meta) if m.owner == k)
            assert start == first
