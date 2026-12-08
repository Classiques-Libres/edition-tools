# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for ``edition_tools.lib.cleaner``."""

import copy
import re
import unicodedata
from itertools import pairwise
from pathlib import Path
from urllib.parse import unquote_to_bytes

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _Comment as LxmlComment  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import (
    _ProcessingInstruction as LxmlProcessingInstruction,  # pyright: ignore[reportPrivateUsage]
)

from edition_tools.i18n import LOCALES
from edition_tools.lib import cleaner
from edition_tools.lib.cleaner import (
    _encode_href,  # pyright: ignore[reportPrivateUsage]
    _sort_class,  # pyright: ignore[reportPrivateUsage]
    _sort_epub_type,  # pyright: ignore[reportPrivateUsage]
    format_markup,
    parse_markup,
)
from edition_tools.lib.errors import CleanError
from edition_tools.lib.files import discover, read_text
from edition_tools.lib.xhtml import split_tokens as _tokens

XHTML = Path("chapter.xhtml")


def test_discover_suffixes_keeps_only_given(tmp_path: Path) -> None:
    """With ``suffixes={".xhtml"}``, ``.css`` files are skipped or ignored."""
    (tmp_path / "a.xhtml").write_text("x")
    (tmp_path / "b.css").write_text("x")
    css = tmp_path / "c.css"
    css.write_text("x")
    result = discover([tmp_path, css], suffixes=frozenset({".xhtml"}))
    assert result.files == [(tmp_path / "a.xhtml").resolve()]
    assert result.skipped == [css]
    assert discover([tmp_path]).files == sorted(p.resolve() for p in tmp_path.iterdir())


@pytest.fixture
def typogrify_marked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prefix the ``typogrify`` error texts so their namespace is observable."""
    lang = cleaner.t.gettranslationslocale()
    data = copy.deepcopy(cleaner.t.geti18n(lang))
    for key in ("error.invalid-utf8", "error.parse"):
        data["typogrify"][key] = "TYPOGRIFY " + data["typogrify"][key]
    monkeypatch.setitem(LOCALES, lang, data)


@pytest.mark.usefixtures("typogrify_marked")
def test_read_text_uses_given_namespace(tmp_path: Path) -> None:
    """``read_text(..., ns="typogrify")`` takes its message from ``typogrify``."""
    path = tmp_path / "bad.xhtml"
    path.write_bytes(b"ab\xff")
    with pytest.raises(CleanError, match=r"^TYPOGRIFY .* 2\b") as info:
        read_text(path, ns="typogrify")
    assert str(path) in str(info.value)
    with pytest.raises(CleanError) as info:
        read_text(path)
    assert not str(info.value).startswith("TYPOGRIFY")


@pytest.mark.usefixtures("typogrify_marked")
def test_parse_markup_uses_given_namespace() -> None:
    """``parse_markup(..., ns="typogrify")`` takes its message from ``typogrify``."""
    with pytest.raises(CleanError, match=r"^TYPOGRIFY "):
        parse_markup("<html><p></html>", path=XHTML, ns="typogrify")
    with pytest.raises(CleanError) as info:
        parse_markup("<html><p></html>", path=XHTML)
    assert not str(info.value).startswith("TYPOGRIFY")


def test_tokens_split_on_xml_whitespace_only() -> None:
    """U+00A0 is not XML_Whitespace, so it stays inside a token."""
    assert _tokens(" a\u00a0b\t\nc\r ") == ["a\u00a0b", "c"]


def test_sort_class_order_duplicates_and_eoc() -> None:
    """Case-insensitive order, code point tie-break, duplicates kept, eoc last."""
    assert _sort_class("eoc b B a b") == "a B b b eoc"
    assert _sort_class(" \t") == ""


def test_sort_epub_type_puts_unprefixed_first() -> None:
    """Tokens without ':' come before prefixed ones."""
    assert (
        _sort_epub_type("z3998:poem chapter Bodymatter")
        == "Bodymatter chapter z3998:poem"
    )


def test_encode_href() -> None:
    """Stray % and non-ASCII are encoded uppercase; existing escapes are kept."""
    assert _encode_href("a b%2fé%zz.xhtml#x") == "a%20b%2f%C3%A9%25zz.xhtml#x"


_HREF_OUTPUT = re.compile(r"(?:[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=]|%[0-9A-Fa-f]{2})*")
_ESCAPE = re.compile(r"%[0-9A-Fa-f]{2}")
# Surrogates cannot occur in parsed XML (nor be UTF-8 encoded), so codec="utf-8".
# Extra "%" and hex digits make existing and stray escapes frequent.
_href_text = st.text(
    st.one_of(st.sampled_from("%%0aF9z"), st.characters(codec="utf-8"))
)


# Feature: clean-command, Property 7: href percent-encoding
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(_href_text)
def test_encode_href_property(value: str) -> None:
    """Output alphabet, kept escapes, same bytes and idempotence.

    **Validates: Requirements 3.13, 9.9**
    """
    out = _encode_href(value)
    assert _HREF_OUTPUT.fullmatch(out)
    # Input escapes appear in the output, in order.
    out_escapes = iter(_ESCAPE.findall(out))
    assert all(e in out_escapes for e in _ESCAPE.findall(value))
    # Same decoded bytes, a stray % being read as %25.
    stray_fixed = re.sub(r"%(?![0-9A-Fa-f]{2})", "%25", value)
    assert unquote_to_bytes(out) == unquote_to_bytes(stray_fixed)
    assert _encode_href(out) == out


_WS = " \t\r\n"
# Tokens never hold XML_Whitespace; samples make eoc, prefixes and U+00A0 frequent.
_token = st.one_of(
    st.sampled_from(["eoc", "EOC", "z3998:poem", "se:name", "a\u00a0b", "B", "b"]),
    st.text(
        st.characters(codec="utf-8", exclude_characters=_WS)
        | st.sampled_from(":\u00a0"),
        min_size=1,
    ),
)


@st.composite
def _token_value(draw: st.DrawFn) -> tuple[list[str], str]:
    """Draw tokens and their value joined by random XML_Whitespace runs.

    Args:
        draw: The Hypothesis draw function.

    Returns:
        The tokens and the attribute value built from them.
    """
    tokens = draw(st.lists(_token, max_size=10))
    value = draw(st.text(_WS))
    for i, token in enumerate(tokens):
        value += (draw(st.text(_WS, min_size=1)) if i else "") + token
    return tokens, value + draw(st.text(_WS))


def _key(token: str) -> tuple[str, str]:
    """Return the case-insensitive key with its code point tie-break.

    Args:
        token: A token.

    Returns:
        The sort key.
    """
    return token.casefold(), token


# Feature: clean-command, Property 8: Token sorting
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(_token_value())
def test_sort_tokens_property(case: tuple[list[str], str]) -> None:
    """Sorted permutation joined by single spaces, in spec order, idempotent.

    **Validates: Requirements 4.8, 4.9, 9.9**
    """
    tokens, value = case
    assert _tokens(value) == tokens
    for sort in (_sort_class, _sort_epub_type):
        out = sort(value)
        parts = out.split(" ") if out else []
        # Single U+0020 separators only: no empty part, no other XML_Whitespace.
        assert all(p and not set(p) & set(_WS) for p in parts)
        assert sorted(parts) == sorted(tokens)
        assert sort(out) == out

    out = _sort_class(value).split(" ") if tokens else []
    n_eoc = tokens.count("eoc")
    assert out[len(out) - n_eoc :] == ["eoc"] * n_eoc
    rest = out[: len(out) - n_eoc]
    assert all(_key(a) <= _key(b) for a, b in pairwise(rest))

    out = _sort_epub_type(value).split(" ") if tokens else []
    assert all((":" in a, *_key(a)) <= (":" in b, *_key(b)) for a, b in pairwise(out))


# --- XHTML document strategy, shared by Properties 1, 3, 4 and 5 ---

PROTECTED_SPACES = "\u00a0\u202f\u2009"
_XML_WS_TEXT = st.text(_WS, max_size=3)
# Letters, XML_Whitespace, Protected_Spaces, characters to escape, guillemets and a
# combining acute accent (NFC composes it with a preceding letter).
_TEXT_CHARS = st.sampled_from(f'aeEz{_WS}{PROTECTED_SPACES}&<>"«»\u0301')
_BLOCKS = ("section", "div", "p")
_INLINES = ("i", "em", "span")


def _escape_text(value: str) -> str:
    """Escape character data for the naive writer.

    Args:
        value: Raw text.

    Returns:
        The text with ``&`` and ``<`` escaped.
    """
    return value.replace("&", "&amp;").replace("<", "&lt;")


def _escape_attribute(value: str) -> str:
    """Escape an attribute value written between double quotes.

    Args:
        value: Raw attribute value.

    Returns:
        The value with ``&``, ``<`` and ``"`` escaped.
    """
    return _escape_text(value).replace('"', "&quot;")


_text = st.text(_TEXT_CHARS, max_size=8).map(_escape_text)
# Comment text: no "--" and no trailing "-" by construction (no "-" at all).
_comment = st.text(st.sampled_from("ab \t\n«\u00a0"), max_size=6).map(
    lambda s: f"<!--{s}-->"
)
_attr_token = st.sampled_from(["eoc", "B", "a", "z3998:poem", "chapter", "x\u00a0y"])
_attr_list = st.lists(_attr_token, min_size=1, max_size=3)


@st.composite
def _attributes(draw: st.DrawFn) -> str:
    """Draw a random subset of ``class``, ``epub:type``, ``href`` and ``id``.

    Args:
        draw: The Hypothesis draw function.

    Returns:
        The attributes, each preceded by XML_Whitespace (possibly empty string).
    """
    candidates = {
        "class": _attr_list.map(" ".join),
        "epub:type": _attr_list.map(" ".join),
        "href": st.text(_TEXT_CHARS | st.sampled_from("%#/"), max_size=6),
        "id": st.text(st.sampled_from("abc12"), min_size=1, max_size=4),
    }
    parts: list[str] = []
    for name, values in candidates.items():
        if draw(st.booleans()):
            value = draw(_XML_WS_TEXT) + draw(values) + draw(_XML_WS_TEXT)
            parts.append(f' {name}="{_escape_attribute(value)}"')
    return "".join(parts)


def _element(names: tuple[str, ...], children: st.SearchStrategy[str]):
    """Build a strategy for an element whose content is drawn from ``children``.

    Args:
        names: The element names to choose from.
        children: The strategy for child node markup.

    Returns:
        A strategy for the element's markup, children separated by random
        XML_Whitespace.
    """

    @st.composite
    def element(draw: st.DrawFn) -> str:
        """Draw one element.

        Args:
            draw: The Hypothesis draw function.

        Returns:
            The element's markup.
        """
        name = draw(st.sampled_from(names))
        content = draw(_XML_WS_TEXT)
        for child in draw(st.lists(children, max_size=4)):
            content += child + draw(_XML_WS_TEXT)
        return f"<{name}{draw(_attributes())}>{content}</{name}>"

    return element()


def _nodes(*, include_pre: bool) -> st.SearchStrategy[str]:
    """Return a recursive strategy for one node's markup.

    Args:
        include_pre: Whether ``pre`` elements may be generated.

    Returns:
        A strategy for text, comments, processing instructions, ``br`` and nested
        block or inline elements.
    """
    leaves = st.one_of(
        _text, _comment, st.just("<br/>"), st.sampled_from(["<?pi?>", "<?pi x y?>"])
    )

    def extend(children: st.SearchStrategy[str]) -> st.SearchStrategy[str]:
        """Wrap child nodes in block, inline and optionally ``pre`` elements.

        Args:
            children: The strategy for nested nodes.

        Returns:
            The strategy for one wrapping element.
        """
        options = [_element(_BLOCKS, children), _element(_INLINES, children)]
        if include_pre:
            options.append(_element(("pre",), children))
        return st.one_of(options)

    return st.recursive(leaves, extend, max_leaves=12)


@st.composite
def _protected_at_tag(draw: st.DrawFn) -> str:
    """Draw a paragraph with a Protected_Space directly next to a tag.

    Args:
        draw: The Hypothesis draw function.

    Returns:
        ``<p>`` markup holding an ``i`` element; the space is just after or before
        one of its tags.
    """
    space = draw(st.sampled_from(PROTECTED_SPACES))
    before, inside, after = (draw(_text) for _ in range(3))
    template = draw(
        st.sampled_from(
            [
                "<p>{s}{b}<i>{i}</i>{a}</p>",
                "<p>{b}<i>{s}{i}</i>{a}</p>",
                "<p>{b}<i>{i}{s}</i>{a}</p>",
                "<p>{b}<i>{i}</i>{s}{a}</p>",
                "<p>{b}{s}<i>{i}</i>{a}</p>",
            ]
        )
    )
    return template.format(s=space, b=before, i=inside, a=after)


@st.composite
def xhtml_documents(
    draw: st.DrawFn, *, include_pre: bool = True, protected_at_tag: bool = False
) -> str:
    """Draw an XHTML document as text, written by a naive serializer.

    Args:
        draw: The Hypothesis draw function.
        include_pre: Whether ``pre`` elements may be generated.
        protected_at_tag: Whether to add a paragraph with a Protected_Space
            directly adjacent to a start or end tag.

    Returns:
        The document, with random XML_Whitespace between nodes.
    """
    nodes = draw(st.lists(_nodes(include_pre=include_pre), max_size=5))
    if protected_at_tag:
        nodes.insert(
            draw(st.integers(0, len(nodes))),
            draw(_protected_at_tag()),
        )
    body = draw(_XML_WS_TEXT)
    for node in nodes:
        body += node + draw(_XML_WS_TEXT)
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="fr">'
        f"{draw(_XML_WS_TEXT)}<head><title>t</title></head>{draw(_XML_WS_TEXT)}"
        f"<body>{body}</body>{draw(_XML_WS_TEXT)}</html>\n"
    )


# Feature: clean-command, Property 1: Markup idempotence
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(xhtml_documents())
def test_markup_idempotence_property(document: str) -> None:
    """Formatting the Formatted_Output again raises nothing and changes nothing.

    **Validates: Requirements 6.5, 3.5, 3.6, 3.7, 3.8, 4.7, 4.8, 4.9, 9.3, 9.9**
    """
    out = format_markup(document, path=XHTML)
    assert format_markup(out, path=XHTML) == out


def text_content(markup: str) -> str:
    """Return a document's text content as Property 3 compares it.

    Text and tails in document order (comment and processing instruction text
    excluded, their tails kept), NFC, XML_Whitespace directly before and after
    each ``br`` removed (the Requirement 3.8 line break), XML_Whitespace runs
    collapsed to one space, stripped.

    Args:
        markup: The XML document.

    Returns:
        The normalized text content.
    """
    root = etree.fromstring(markup.encode())
    for br in root.iter("{http://www.w3.org/1999/xhtml}br"):
        br.tail = _BR_MARK + (br.tail or "")
    text = re.sub(f"[{_WS}]*{_BR_MARK}[{_WS}]*", "", raw_text(root))
    return re.sub(f"[{_WS}]+", " ", text).strip(" ")


_BR_MARK = "\ue000"  # Private-use marker for a br position; not in the generators.


def raw_text(element: LxmlElement) -> str:
    """Return an element's full text content, whitespace kept, NFC.

    Text and tails of descendants in document order (comment and processing
    instruction text excluded, their tails kept); the element's own tail excluded.

    Args:
        element: The element.

    Returns:
        The NFC text content.
    """
    parts: list[str] = []

    def walk(node: LxmlElement) -> None:
        """Append the text of ``node`` and its descendants, then its tail.

        Args:
            node: The node to walk.
        """
        if isinstance(node.tag, str):
            parts.append(node.text or "")
            for child in node:
                walk(child)
        parts.append(node.tail or "")

    walk(element)
    parts.pop()  # The element's own tail.
    return unicodedata.normalize("NFC", "".join(parts))


# Feature: clean-command, Property 3: Content invariant with protected spaces next to tags  # noqa: E501
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(xhtml_documents(include_pre=False, protected_at_tag=True))
def test_content_invariant_property(document: str) -> None:
    """The text content of the Formatted_Output equals the input's.

    **Validates: Requirements 6.1, 3.7, 3.10, 3.14, 4.1, 9.4, 9.9**
    """
    assert text_content(format_markup(document, path=XHTML)) == text_content(document)


_pre_text = st.text(
    st.sampled_from(f"a{_WS * 3}{PROTECTED_SPACES * 2}«»&<"), max_size=10
)


@st.composite
def _pre_block(draw: st.DrawFn) -> str:
    """Draw a ``pre`` element dense in XML_Whitespace and Protected_Spaces.

    Args:
        draw: The Hypothesis draw function.

    Returns:
        ``<pre>`` markup with text, a comment and an ``i`` child.
    """
    a, b, c, d = (_escape_text(draw(_pre_text)) for _ in range(4))
    return f"<pre>{a}<!--x-->{b}<i>{c}</i>{d}</pre>"


def _pre_texts(markup: str) -> list[str]:
    """Return the raw text content of every ``pre`` element, in document order.

    Args:
        markup: The XHTML document.

    Returns:
        The NFC text content of each ``pre``.
    """
    root = etree.fromstring(markup.encode())
    return [raw_text(e) for e in root.iter("{http://www.w3.org/1999/xhtml}pre")]


# Feature: clean-command, Property 4: Preserved text and Protected_Space sequence
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(xhtml_documents(include_pre=True), st.lists(_pre_block(), max_size=2))
def test_preserved_text_property(document: str, pres: list[str]) -> None:
    """Non-XML_Whitespace sequence kept; each ``pre`` text content identical.

    **Validates: Requirements 6.2, 6.3, 3.9, 3.10, 9.9**
    """
    document = document.replace("<body>", "<body>" + "".join(pres), 1)
    out = format_markup(document, path=XHTML)
    no_ws = re.compile(f"[{_WS}]+")
    before = raw_text(etree.fromstring(document.encode()))
    after = raw_text(etree.fromstring(out.encode()))
    assert no_ws.sub("", after) == no_ws.sub("", before)
    assert _pre_texts(out) == _pre_texts(document)


_EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"


def _expected_attribute(name: str, value: str) -> str:
    """Apply Req 3.12, 3.13, 3.14, 4.8 and 4.9 to one input attribute value.

    Args:
        name: The attribute's Clark-notation name.
        value: The input value.

    Returns:
        The value the Formatted_Output should hold.
    """
    value = unicodedata.normalize("NFC", value).strip(_WS)
    if etree.QName(name).localname == "href":
        value = _encode_href(value)
    if name == "class":
        value = _sort_class(value)
    elif name == _EPUB_TYPE:
        value = _sort_epub_type(value)
    return value


def signature(node: LxmlElement, *, expected: bool) -> tuple[object, ...]:
    """Return the structural signature of a node and its descendants.

    Args:
        node: An element, comment or processing instruction.
        expected: Whether to apply the expected attribute and comment changes
            (input side) rather than take the values as they are (output side).

    Returns:
        ``("comment", text)``, ``("pi", target, text)`` or, for an element,
        ``(namespace URI, local name, sorted attributes, child signatures)``.
    """
    if isinstance(node, LxmlComment):
        text = node.text or ""
        return "comment", unicodedata.normalize("NFC", text) if expected else text
    if isinstance(node, LxmlProcessingInstruction):
        return "pi", node.target, node.text or ""
    qname = etree.QName(node)
    attributes = {
        name: _expected_attribute(name, value) if expected else value
        for name, value in node.attrib.items()
    }
    return (
        qname.namespace,
        qname.localname.lower() if expected else qname.localname,
        tuple(sorted(attributes.items())),
        tuple(signature(child, expected=expected) for child in node),
    )


# Feature: clean-command, Property 5: Structure invariant and output format
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(xhtml_documents())
def test_structure_invariant_property(document: str) -> None:
    """Same tree shape, names and values (after expected changes); clean format.

    **Validates: Requirements 6.4, 6.7, 6.8, 3.4, 3.11, 9.6, 9.9**
    """
    out = format_markup(document, path=XHTML)
    assert out.startswith('<?xml version="1.0" encoding="utf-8"?>\n')
    assert out.endswith("\n")
    assert not out.endswith("\n\n")
    assert "\r" not in out
    assert not out.startswith("\ufeff")
    before = etree.fromstring(document.encode())
    after = etree.fromstring(out.encode())
    assert signature(after, expected=False) == signature(before, expected=True)
