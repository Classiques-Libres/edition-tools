# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for edition_tools.lib.typographer.

The module-level strategies build French XHTML documents as text; they are shared
by the Typographer properties of the typogrify-command spec.
"""

import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from xml.sax.saxutils import quoteattr

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _Comment as LxmlComment  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]
from lxml.etree import (
    _ProcessingInstruction as LxmlProcessingInstruction,  # pyright: ignore[reportPrivateUsage]
)

from edition_tools.lib.cleaner import format_tree, is_mixed, parse_markup
from edition_tools.lib.typographer import PROTECTED, typogrify_tree
from edition_tools.lib.typography.french import LIGATURES
from edition_tools.lib.typography.registry import rule_key

XHTML = Path("chapter.xhtml")

ALPHABET = (
    "abcdeéèêàçôuxyzAEÉMNOX0123456789 \t\n\u00a0\u202f\u2009"
    "\"'-\u2013\u2014\u2015.,;:!?…«»()[]°"
)
"""Characters drawn one by one into generated text."""

TOKENS = (
    "1er",
    "1ère",
    "2e",
    "XIXe",
    "Ier",
    "N° 5",
    "n°3",
    "Mr",
    "Mr.",
    "Mme. Dupont",
    "etc...",
    "etc.",
    "...",
    "http://a.b/c",
    "www.x.fr",
    "10:30",
    " -- ",
    " - ",
    "--",
    "l'eau",
    '"oui"',
    "« non »",
    " ; ",
    " : ",
    " !",
    " ?",
    "ex aequo",
    *sorted(LIGATURES),
)
"""Sampled tokens that trigger the French rules."""

text = st.lists(
    st.one_of(st.text(ALPHABET, max_size=4), st.sampled_from(TOKENS)), max_size=6
).map("".join)
"""Strategy for text content (never holds ``<`` or ``&``)."""

LANG_ATTRS = ("", ' xml:lang="en"', ' xml:lang="de"', ' xml:lang=""', ' lang="en"')
"""Optional language attributes of generated inline elements."""


@st.composite
def _img(draw: st.DrawFn) -> str:
    """Draw an ``img`` element with a generated ``alt``."""
    return f'<img src="i.png" alt={quoteattr(draw(text))}/>'


leaves = st.one_of(
    text,
    text.map(lambda s: f"<!--{s.replace('-', '')}-->"),
    st.just("<br/>"),
    text.map(lambda s: f"<code>{s}</code>"),
    _img(),
)
"""Strategy for one leaf node's markup."""


@st.composite
def _inline(
    draw: st.DrawFn,
    children: st.SearchStrategy[str],
    lang_attrs: tuple[str, ...] = LANG_ATTRS,
) -> str:
    """Draw an ``i``/``em``/``span`` element, maybe with a language, around children."""
    tag = draw(st.sampled_from(("i", "em", "span")))
    attrs = draw(st.sampled_from(lang_attrs))
    content = "".join(draw(st.lists(children, max_size=3)))
    return f"<{tag}{attrs}>{content}</{tag}>"


inline_content = st.recursive(leaves, _inline, max_leaves=10)
"""Strategy for one node's markup inside a Block_Text (text, inline, leaves)."""


@st.composite
def _block(draw: st.DrawFn, inline: st.SearchStrategy[str] = inline_content) -> str:
    """Draw a ``p``, ``blockquote`` or ``ul > li`` block with ``inline`` content."""
    content = "".join(draw(st.lists(inline, max_size=5)))
    kind = draw(st.sampled_from(("p", "blockquote", "li")))
    if kind == "li":
        return f"<ul><li>{content}</li></ul>"
    return f"<{kind}>{content}</{kind}>"


def french_document(body: str) -> str:
    """Wrap ``body`` markup in a French XHTML document.

    Line breaks separate ``head``, ``body`` and the blocks, so that ``html`` and
    ``body`` are not Mixed_Content_Elements.
    """
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="fr">\n'
        f"<head><title>t</title></head>\n<body>\n{body}\n</body>\n</html>\n"
    )


french_documents = st.lists(_block(), min_size=1, max_size=4).map(
    lambda blocks: french_document("\n".join(blocks))
)
"""Strategy for French XHTML documents as text."""


def typogrify_markup(markup: str, *, quotes: bool) -> str:
    """Parse, typogrify and format ``markup``; return the Formatted_Output."""
    tree = parse_markup(markup, path=XHTML, ns="typogrify")
    typogrify_tree(tree, path=XHTML, quotes=quotes)
    return format_tree(tree, path=XHTML, ns="typogrify")


# Feature: typogrify-command, Property 1: Idempotence
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(french_documents)
def test_idempotence_property(document: str) -> None:
    """Typogrifying the Formatted_Output of a first pass changes nothing.

    Checked for both ``quotes`` settings on every generated document.

    **Validates: Requirements 9.1, 6.4, 6.6, 7.7, 10.7**
    """
    for quotes in (True, False):
        first = typogrify_markup(document, quotes=quotes)
        assert typogrify_markup(first, quotes=quotes) == first


@pytest.mark.parametrize(
    "block",
    [
        '<p><i xml:lang="en">1er - etc...http://a.b/c</i></p>',
        '<p><i xml:lang="en">1er -  1er</i></p>',
        '<p><img src="i.png" alt=" - -:"/></p>',
        "<blockquote> - -:</blockquote>",
    ],
)
def test_idempotence_examples(block: str) -> None:
    """Shrunk Hypothesis failures stay fixed.

    A dash joined to a URL, a hyphen between two spaces, two incises sharing one
    space.
    """
    for quotes in (True, False):
        first = typogrify_markup(french_document(block), quotes=quotes)
        assert typogrify_markup(first, quotes=quotes) == first


@pytest.mark.parametrize(
    "block",
    [
        "<p>a<br/>:</p>",
        "<p>a<br/>; b</p>",
        "<blockquote>a<br/>- b</blockquote>",
    ],
)
def test_idempotence_after_br(block: str) -> None:
    """The line break written after ``br`` is not a Space_Run for a second pass.

    Regressions found by Property 1: an NBSP/NNBSP replaced it before ``:`` or
    ``;``, and a ``-`` after it became an incise dash.
    """
    first = typogrify_markup(french_document(block), quotes=True)
    assert typogrify_markup(first, quotes=True) == first


french_inline_content = st.recursive(
    leaves, lambda children: _inline(children, ("",)), max_leaves=10
)
"""Strategy like :data:`inline_content`, with no language attribute (French only)."""

french_paragraphs = st.lists(french_inline_content, max_size=5).map(
    # The leading "Il " makes the ``p`` a Mixed_Content_Element, so that the whole
    # paragraph is one Block_Text, as the model of Property 2 assumes.
    lambda parts: french_document(f"<p>Il {''.join(parts)}</p>")
)
"""Strategy for French documents holding one ``p`` element."""

SPACE_RUN_CHARS = " \t\r\n\u00a0\u202f\u2009"
"""Characters of a Space_Run."""
PROTECTED_MARK = "\x00"
"""Stand-in for a Protected_Element in a model Block_Text (Req 3.9)."""
BR_MARK = "\x01"
"""Stand-in for a ``br`` element in a model Block_Text."""
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")
_NON_WHITESPACE_RUN = re.compile(r"[^\s\x00\x01\u2013\u2014]+")


def _is_letter(char: str) -> bool:
    """Tell whether ``char`` is a Unicode letter (general category L)."""
    return unicodedata.category(char).startswith("L")


def _is_digit(char: str) -> bool:
    """Tell whether ``char`` is a decimal digit (general category Nd)."""
    return unicodedata.category(char) == "Nd"


def _is_letter_or_digit(char: str) -> bool:
    """Tell whether ``char`` is a letter or a decimal digit."""
    return _is_letter(char) or _is_digit(char)


def _letters(value: str) -> str:
    """Keep only the letters and decimal digits of ``value``, in order."""
    return "".join(c for c in value if _is_letter_or_digit(c))


def _block_text(element: LxmlElement) -> str:
    """Return the Block_Text of ``element``, marking Protected_Elements and ``br``.

    Comments contribute only their tails; ``sup`` elements are inline elements, so
    their text is included.
    """
    parts = [element.text or ""]
    for child in element:
        if isinstance(child.tag, str):
            name = child.tag.rsplit("}", 1)[-1]
            if name in PROTECTED:
                parts.append(PROTECTED_MARK)
            elif name == "br":
                parts.append(BR_MARK)
            else:
                parts.append(_block_text(child))
        parts.append(child.tail or "")
    return "".join(parts)


def _url_mask(block: str) -> list[bool]:
    """Flag the characters of ``block`` that belong to a URL_Token."""
    mask = [False] * len(block)
    for m in _NON_WHITESPACE_RUN.finditer(block):
        token = m.group()
        if (
            _SCHEME.match(token)
            or token.startswith("www.")
            or any(
                token[k] == "@"
                and _is_letter_or_digit(token[k - 1])
                and _is_letter_or_digit(token[k + 1])
                for k in range(1, len(token) - 1)
            )
        ):
            mask[m.start() : m.end()] = [True] * len(token)
    return mask


def _char(block: str, i: int) -> str:
    """Return ``block[i]``, or ``""`` outside the Block_Text (start or end)."""
    return block[i] if 0 <= i < len(block) else ""


def _not_letter(block: str, i: int) -> bool:
    """Tell whether position ``i`` holds no letter (or is outside the Block_Text)."""
    char = _char(block, i)
    return not char or not _is_letter(char)


def _not_letter_or_digit(block: str, i: int) -> bool:
    """Tell whether position ``i`` holds neither a letter nor a digit."""
    char = _char(block, i)
    return not char or not _is_letter_or_digit(char)


def _runs(block: str, predicate: Callable[[str], bool]) -> list[tuple[int, int]]:
    """Return the ``(start, end)`` spans of maximal runs of matching characters."""
    spans: list[tuple[int, int]] = []
    i = 0
    while i < len(block):
        if predicate(block[i]):
            j = i
            while j < len(block) and predicate(block[j]):
                j += 1
            spans.append((i, j))
            i = j
        else:
            i += 1
    return spans


def _follows_ex(block: str, start: int) -> bool:
    """Tell whether ``start`` directly follows the word ``ex`` and a Space_Run."""
    j = start
    while j > 0 and block[j - 1] in SPACE_RUN_CHARS:
        j -= 1
    k = j
    while k > 0 and _is_letter(block[k - 1]):
        k -= 1
    return j < start and block[k:j].casefold() == "ex"


def _ligature_rewrites(
    block: str, mask: list[bool]
) -> list[tuple[int, int, tuple[str, ...]]]:
    """Allowed ``oe``/``ae`` ligatures of listed words (Req 8.1, 8.2).

    A word with a character in a URL_Token (``mask``) gets none (Req 3.4).
    """
    rewrites: list[tuple[int, int, tuple[str, ...]]] = []
    for start, end in _runs(block, _is_letter):
        word = block[start:end]
        folded = word.casefold()
        if any(mask[start:end]) or not (
            folded in LIGATURES or (folded == "aequo" and _follows_ex(block, start))
        ):
            continue
        for k in range(len(word) - 1):
            pair = word[k : k + 2]
            if pair.lower() in ("oe", "ae"):
                ligature = "œ" if pair[0].lower() == "o" else "æ"
                ligature = ligature.upper() if pair[0].isupper() else ligature
                rewrites.append((start + k, start + k + 2, (pair, ligature)))
    return rewrites


def _ordinal_rewrites(block: str) -> list[tuple[int, int, tuple[str, ...]]]:
    """Allowed suffix rewrites of ordinals (Req 7.1, 7.2; 7.3 keeps the letters)."""
    rewrites: list[tuple[int, int, tuple[str, ...]]] = []
    numbers = [(s, e, True) for s, e in _runs(block, _is_digit)]
    numbers += [
        (s, e, False) for s, e in _runs(block, lambda c: c in "IVXLCDM") if e - s >= 2
    ]
    for start, end, is_digits in numbers:
        if not _not_letter_or_digit(block, start - 1):
            continue
        suffixes = [("ère", "re"), ("ere", "re"), ("re", "re")] if is_digits else []
        suffixes += [(s, "e") for s in ("ième", "ieme", "ème", "eme", "e")]
        for suffix, short in suffixes:
            if block.startswith(suffix, end) and _not_letter(block, end + len(suffix)):
                rewrites.append((end, end + len(suffix), (suffix, short)))
                break
    return rewrites


def _numero_rewrites(block: str) -> list[tuple[int, int, tuple[str, ...]]]:
    """Allowed ``°``/``º`` to ``o`` rewrites of ``N°`` before a digit (Req 7.4)."""
    rewrites: list[tuple[int, int, tuple[str, ...]]] = []
    for i in range(len(block) - 1):
        if block[i] in "Nn" and block[i + 1] in "\u00b0\u00ba":
            j = i + 2
            while j < len(block) and block[j] in SPACE_RUN_CHARS:
                j += 1
            if j < len(block) and _is_digit(block[j]):
                rewrites.append((i + 1, i + 2, (block[i + 1], "o")))
    return rewrites


def _mr_rewrites(block: str) -> list[tuple[int, int, tuple[str, ...]]]:
    """Allowed ``Mr`` to ``M`` rewrites (Req 7.5).

    Also allowed before ``; ! ? : »``: the French Rule_Set inserts a Space_Run
    there (Req 4.1 to 4.7), so a second pass would see ``Mr`` followed by one.
    """
    rewrites: list[tuple[int, int, tuple[str, ...]]] = []
    for i in range(len(block) - 1):
        if block.startswith("Mr", i) and _not_letter_or_digit(block, i - 1):
            after = i + 3 if _char(block, i + 2) == "." else i + 2
            follow = _char(block, after)
            if follow and follow in SPACE_RUN_CHARS + ";!?:»":
                rewrites.append((i, i + 2, ("Mr", "M")))
    return rewrites


def _allowed_letters(block: str) -> re.Pattern[str]:
    """Return a pattern matching the letters of ``block`` after allowed rewrites.

    Each rewrite of Requirement 9.2 is optional, so the pattern offers the original
    and the rewritten letters at each eligible span. Rewrites touching a URL_Token
    are not eligible (Req 3.4).
    """
    mask = _url_mask(block)
    rewrites = sorted(
        (start, end, alternatives)
        for start, end, alternatives in (
            _ligature_rewrites(block, mask)
            + _ordinal_rewrites(block)
            + _numero_rewrites(block)
            + _mr_rewrites(block)
        )
        if not any(mask[start:end])
    )
    by_start: dict[int, tuple[int, tuple[str, ...]]] = {}
    last_end = 0
    for start, end, alternatives in rewrites:
        assert start >= last_end, f"overlapping rewrites in {block!r}"
        by_start[start] = (end, alternatives)
        last_end = end
    pattern: list[str] = []
    i = 0
    while i < len(block):
        if i in by_start:
            end, alternatives = by_start[i]
            options = "|".join(re.escape(_letters(a)) for a in alternatives)
            pattern.append(f"(?:{options})")
            i = end
        else:
            pattern.append(re.escape(_letters(block[i])))
            i += 1
    return re.compile("".join(pattern))


def _paragraph(tree: LxmlElementTree) -> LxmlElement:
    """Return the only ``p`` element of a generated document."""
    return next(tree.getroot().iter("{http://www.w3.org/1999/xhtml}p"))


def check_letter_invariant(document: str, *, quotes: bool) -> tuple[str, str]:
    """Typogrify ``document``; return its input Block_Text and output letters.

    Raises AssertionError when the output letters break the letter invariant.
    """
    tree = parse_markup(document, path=XHTML, ns="typogrify")
    before = _block_text(_paragraph(tree))
    typogrify_tree(tree, path=XHTML, quotes=quotes)
    after = _letters(_block_text(_paragraph(tree)))
    assert _allowed_letters(before).fullmatch(after), (before, after)
    return before, after


# Feature: typogrify-command, Property 2: Letter invariant
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(french_paragraphs)
def test_letter_invariant_property(document: str) -> None:
    """Letters and digits of a French ``p`` keep their order and count.

    Only the rewrites allowed by Requirement 9.2 (ligatures, ordinal suffixes,
    ``°``/``º`` to ``o``, ``Mr`` to ``M``) may change them; ``sup`` text counts.

    **Validates: Requirements 9.2**
    """
    for quotes in (True, False):
        check_letter_invariant(document, quotes=quotes)


@pytest.mark.parametrize(
    ("block", "letters"),
    [
        ("<p>La 1ère et la XIXème, n° 5 : Mr Dupont.</p>", "La1reetlaXIXeno5MDupont"),
        ("<p>Un coeur, ex aequo, http://a.b/coeur</p>", "Uncœurexæquohttpabcoeur"),
    ],
)
def test_letter_invariant_examples(block: str, letters: str) -> None:
    """The rewrites happen and the model accepts them (and only them)."""
    _before, after = check_letter_invariant(french_document(block), quotes=True)
    assert after == letters


XML_WHITESPACE = " \t\r\n"
"""XML_Whitespace characters (the "ordinary" spaces of Property 3)."""


def _ordinary_space_errors(block: str) -> list[int]:
    """Return the positions of XML_Whitespace that Property 3 forbids in ``block``.

    Forbidden: XML_Whitespace directly before ``; ! ? : »`` or directly after
    ``«``. Allowed exceptions:

    - the punctuation mark belongs to a URL_Token (Req 3.4);
    - the whitespace is part of the leading (before ``; ! ? : »``) or trailing
      (after ``«``) XML_Whitespace of the Block_Text (Req 4.11);
    - before ``; ! ? : »``, the XML_Whitespace run directly follows a ``br``: the
      formatter writes a line break there, which acts like a Paragraph_Start and
      is kept for idempotence (see ``_SPACE_HIGH`` in ``french.py``).

    A ``:`` between two digits needs no exception (no whitespace before it), and
    Protected_Elements are a single :data:`PROTECTED_MARK` in ``block``.
    """
    mask = _url_mask(block)
    errors: list[int] = []
    for i, char in enumerate(block):
        if char not in XML_WHITESPACE:
            continue
        before, after = _char(block, i - 1), _char(block, i + 1)
        if after and after in ";!?:»" and not mask[i + 1]:
            start = len(block[:i].rstrip(XML_WHITESPACE))
            if start > 0 and block[start - 1] != BR_MARK:
                errors.append(i)
        if before == "«" and not mask[i - 1] and block[i:].strip(XML_WHITESPACE):
            errors.append(i)
    return errors


def check_no_ordinary_space(document: str, *, quotes: bool) -> str:
    """Typogrify ``document``; return the output Block_Text of its ``p``.

    Raises AssertionError when that Block_Text breaks Property 3.
    """
    tree = parse_markup(document, path=XHTML, ns="typogrify")
    typogrify_tree(tree, path=XHTML, quotes=quotes)
    block = _block_text(_paragraph(tree))
    assert not _ordinary_space_errors(block), block
    return block


# Feature: typogrify-command, Property 3: No ordinary space around French punctuation
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(french_paragraphs)
def test_no_ordinary_space_property(document: str) -> None:
    """No XML_Whitespace sits directly before ``; ! ? : »`` or after ``«``.

    Checked for both ``quotes`` settings, with the exceptions documented in
    :func:`_ordinary_space_errors`.

    **Validates: Requirements 9.5, 4.1, 4.4, 4.6, 4.7**
    """
    for quotes in (True, False):
        check_no_ordinary_space(document, quotes=quotes)


@pytest.mark.parametrize(
    ("block", "expected"),
    [
        (
            "<p>Il <i>dit</i> ; <code>x</code> : « oui » ?</p>",
            "Il dit\u202f; \x00\u00a0: «\u202foui\u202f»\u202f?",
        ),
        ("<p>Il <br/> ; 10:30 «  </p>", "Il \x01 ; 10:30 «  "),
        # Regression: the Space_Run after "«" ended the Block_Text with an NBSP.
        ("<p>Il « \u00a0</p>", "Il «\u202f"),
    ],
)
def test_no_ordinary_space_examples(block: str, expected: str) -> None:
    """The spaces are replaced, and the model's exceptions are left alone."""
    assert check_no_ordinary_space(french_document(block), quotes=True) == expected


URLS = ("https://x.y/a;b?c", "www.ex.fr:80", "jean@ex.fr", "ftp://h/«x»", "a@b !")
"""Sampled URL_Tokens (and one that ends before a French ``!``)."""

FOREIGN_LANG_ATTRS = (
    *LANG_ATTRS,
    ' lang="de"',
    ' xml:lang=" "',
    ' xml:lang="de" lang="fr"',
    ' xml:lang="fr"',
)
"""Language attributes of Property 4: unregistered, blank and registered."""

foreign_leaves = st.one_of(
    leaves, text.map(lambda s: f"<pre>{s}</pre>"), st.sampled_from(URLS)
)
"""Strategy like :data:`leaves`, with ``pre`` elements and URL_Tokens."""

foreign_documents = st.lists(
    _block(
        st.recursive(
            foreign_leaves,
            lambda children: _inline(children, FOREIGN_LANG_ATTRS),
            max_leaves=10,
        )
    ),
    min_size=1,
    max_size=4,
).map(lambda blocks: french_document("\n".join(blocks)))
"""Strategy for French documents with Protected_Elements, URLs and foreign text."""


def _nfc(value: str | None) -> str:
    """Return the NFC form of a text or tail value (empty for None)."""
    return unicodedata.normalize("NFC", value or "")


def _own_language(element: LxmlElement, inherited: str | None) -> str | None:
    """Return the Element_Language: ``xml:lang``, else ``lang``, else inherited."""
    value = element.get("{http://www.w3.org/XML/1998/namespace}lang")
    if value is None:
        value = element.get("lang")
    return inherited if value is None else value


def _fixed_nodes(
    element: LxmlElement,
    lang: str | None,
    out: list[tuple[LxmlElement, str, str]],
) -> None:
    """Record the nodes below ``element`` that Property 4 says must not change.

    Each record is ``(element, kind, value)``: ``kind`` ``"text"`` or ``"tail"``
    with its NFC value for text whose Element_Language is unregistered (a tail
    takes the parent's language), or ``"protected"`` with the text and tail
    values of the whole Protected_Element (its own tail excluded).
    """
    if rule_key(lang) is None:
        out.append((element, "text", _nfc(element.text)))
    for child in element:
        if isinstance(child.tag, str):
            if child.tag.rsplit("}", 1)[-1] in PROTECTED:
                out.append((child, "protected", _protected_text(child)))
            else:
                _fixed_nodes(child, _own_language(child, lang), out)
        if rule_key(lang) is None:
            out.append((child, "tail", _nfc(child.tail)))


def _protected_text(element: LxmlElement) -> str:
    """Return the raw text and tails inside a Protected_Element, as one ``repr``."""
    return repr([(e.text, None if e is element else e.tail) for e in element.iter()])


def _block_roots(element: LxmlElement) -> list[LxmlElement]:
    """Return the Block_Text roots below ``element`` (topmost mixed elements)."""
    if etree.QName(element).localname in PROTECTED:
        return []
    if is_mixed(element):
        return [element]
    return [
        root
        for child in element
        if isinstance(child.tag, str)
        for root in _block_roots(child)
    ]


def _url_tokens(block: str) -> list[str]:
    """Return the URL_Tokens of a Block_Text, in order (sentinels split tokens)."""
    flagged = "".join(
        c if url else PROTECTED_MARK
        for c, url in zip(block, _url_mask(block), strict=True)
    )
    return [token for token in flagged.split(PROTECTED_MARK) if token]


def check_fixed_text(document: str, *, quotes: bool) -> None:
    """Typogrify ``document`` and check Property 4 on it.

    Raises AssertionError when a Protected_Element, a URL_Token or a node whose
    Element_Language is unregistered changed.
    """
    tree = parse_markup(document, path=XHTML, ns="typogrify")
    root = tree.getroot()
    fixed: list[tuple[LxmlElement, str, str]] = []
    _fixed_nodes(root, _own_language(root, None), fixed)
    blocks = _block_roots(root)
    tokens = [_url_tokens(_nfc(_block_text(b))) for b in blocks]
    typogrify_tree(tree, path=XHTML, quotes=quotes)
    for element, kind, value in fixed:
        if kind == "protected":
            assert _protected_text(element) == value, (kind, value)
        else:
            assert _nfc(getattr(element, kind)) == value, (kind, value)
    for block, before in zip(blocks, tokens, strict=True):
        after = _block_text(block)
        position = 0
        for token in before:
            found = after.find(token, position)
            assert found >= 0, (token, after)
            position = found + len(token)


# Feature: typogrify-command, Property 4: Protected, URL and foreign text unchanged
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(foreign_documents)
def test_fixed_text_property(document: str) -> None:
    """Protected_Elements, URL_Tokens and unregistered text keep every character.

    Unregistered text is compared node by node (text and tails in that language,
    registered descendants skipped); URL_Tokens are found on the input Block_Text
    and must appear, in order, in the output Block_Text. Both ``quotes`` settings.

    **Validates: Requirements 9.3, 3.2, 3.3, 3.4, 3.9**
    """
    for quotes in (True, False):
        check_fixed_text(document, quotes=quotes)


def test_fixed_text_example() -> None:
    """A ``code``, a URL_Token and a ``de`` passage inside French text stay as is."""
    document = french_document(
        "<p>Il dit : <code>a : b</code> ; voir http://a.b/c?d ; "
        '<span xml:lang="de">Er sagt: "ja" -- <i xml:lang="fr">oui !</i> nein!</span>'
        " fin.</p>"
    )
    check_fixed_text(document, quotes=True)
    out = typogrify_markup(document, quotes=True)
    assert "<code>a : b</code>" in out
    assert "http://a.b/c?d" in out
    assert 'Er sagt: "ja" -- <i xml:lang="fr">oui\u202f!</i> nein!' in out


DECOMPOSED = ("e\u0301", "Me\u0301moire", "1e\u0300re", "a\u0300 :", "c\u0327a ?")
"""Sampled tokens with combining characters (not in NFC)."""

structure_leaves = st.one_of(
    leaves,
    st.sampled_from(DECOMPOSED),
    text.map(lambda s: f"<?pi {s.replace('?', '')}?>"),
    text.map(lambda s: f"<sup>{s}</sup>"),
    st.just('1<sup class="x">er</sup>'),
    st.sampled_from(DECOMPOSED).map(lambda s: f'<img src="i.png" alt="{s} !"/>'),
)
"""Strategy like :data:`leaves`, with PIs, existing ``sup`` and decomposed text."""

structure_documents = st.lists(
    _block(st.recursive(structure_leaves, _inline, max_leaves=10)),
    min_size=1,
    max_size=4,
).map(lambda blocks: french_document("\n".join(blocks)))
"""Strategy for documents exercising Property 5."""


def _shape(node: LxmlElement) -> tuple[object, ...]:
    """Return the structure of ``node``, without text, tails or ``img`` ``alt``.

    Elements, attributes, comments and processing instructions, in order.
    """
    if isinstance(node, LxmlComment):
        return ("comment", node.text)
    if isinstance(node, LxmlProcessingInstruction):
        return ("pi", node.target, node.text)
    is_img = etree.QName(node).localname == "img"
    attrs = sorted(
        (k, v) for k, v in node.attrib.items() if not (is_img and k == "alt")
    )
    return (node.tag, attrs, [_shape(child) for child in node])


def _remove_sup(sup: LxmlElement) -> None:
    """Remove an inserted ``sup``, merging its text and tail into the neighbour."""
    content = (sup.text or "") + (sup.tail or "")
    previous, parent = sup.getprevious(), sup.getparent()
    assert parent is not None
    if previous is not None:
        previous.tail = (previous.tail or "") + content
    else:
        parent.text = (parent.text or "") + content
    parent.remove(sup)


def _assert_nfc(value: str | None) -> None:
    """Assert that ``value`` is in NFC."""
    assert unicodedata.is_normalized("NFC", value or ""), repr(value)


def check_structure(document: str, *, quotes: bool) -> LxmlElementTree:
    """Typogrify ``document`` and check Property 5 on it; return the output tree.

    Inserted ``sup`` elements are told from existing ones by identity (the
    Typographer edits the tree in place). Raises AssertionError on a violation.
    """
    tree = parse_markup(document, path=XHTML, ns="typogrify")
    root = tree.getroot()
    existing = list(root.iter("{*}sup"))
    values = [(node, node.text, node.tail) for node in root.iter()]
    alts = [(img, img.get("alt")) for img in root.iter("{*}img")]
    shape = _shape(root)
    typogrify_tree(tree, path=XHTML, quotes=quotes)
    inserted = [s for s in root.iter("{*}sup") if not any(s is e for e in existing)]
    for sup in inserted:
        assert not sup.attrib and len(sup) == 0, etree.tostring(sup)
        _assert_nfc(sup.text)
    for sup in inserted:
        _remove_sup(sup)
    assert _shape(root) == shape
    for node, before_text, before_tail in values:
        if node.text != before_text:
            _assert_nfc(node.text)
        if node.tail != before_tail:
            _assert_nfc(node.tail)
    for img, alt in alts:
        if img.get("alt") != alt:
            _assert_nfc(img.get("alt"))
    return tree


# Feature: typogrify-command, Property 5: Structure invariant and NFC
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(structure_documents)
def test_structure_property(document: str) -> None:
    """Only attribute-free ``sup`` elements are added; changed values are NFC.

    Elements, nesting, order, attributes other than ``img`` ``alt``, comments and
    processing instructions are kept. Both ``quotes`` settings.

    **Validates: Requirements 3.6, 3.5, 9.4**
    """
    for quotes in (True, False):
        check_structure(document, quotes=quotes)


def test_structure_example() -> None:
    """Decomposed text becomes NFC; NBSP and NNBSP are kept; PI and ``sup`` stay."""
    document = french_document(
        '<p>Me\u0301moire : « 1<sup class="x">er</sup> » <?pi d?>XIXe '
        '<img src="i.png" alt="c\u0327a ?"/></p>'
    )
    tree = check_structure(document, quotes=True)
    p = _paragraph(tree)
    assert p.text == "Mémoire\u00a0: «\u202f1"
    # check_structure removed the inserted sup: existing sup, PI, img remain.
    assert isinstance(p[1], LxmlProcessingInstruction)
    assert p[0].get("class") == "x"
    assert p[2].get("alt") == "ça\u202f?"
    assert "XIX<sup>e</sup>" in typogrify_markup(document, quotes=True)
