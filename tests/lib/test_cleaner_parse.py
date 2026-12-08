# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the input preparation and safe parsing of ``lib.cleaner``."""

import contextlib
import re
import socket
from collections.abc import Callable
from html.entities import html5
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]
from lxml.etree import (
    _ProcessingInstruction as LxmlProcessingInstruction,  # pyright: ignore[reportPrivateUsage]
)

from edition_tools.i18n import I18n
from edition_tools.lib import cleaner
from edition_tools.lib.cleaner import (
    _XHTML_DOCTYPE,  # pyright: ignore[reportPrivateUsage]
    format_tree,
    parse_markup,
)
from edition_tools.lib.errors import CleanError

XHTML = Path("chapter-1.xhtml")
NS = "http://www.w3.org/1999/xhtml"


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any socket creation fail, so a network access breaks the test."""

    def refuse(*args: object, **kwargs: object) -> None:
        """Refuse to open a socket."""
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", refuse)


def _xhtml(body: str, prolog: str = "") -> str:
    """Wrap ``body`` in an XHTML document."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'{prolog}<html xmlns="{NS}">\n<body>{body}</body>\n</html>\n'
    )


def test_doctype_is_one_line_without_xml_predefined_entities() -> None:
    """The generated doctype has no line break and skips the five XML names."""
    assert "\n" not in _XHTML_DOCTYPE
    assert "<!ENTITY nbsp " in _XHTML_DOCTYPE
    assert "<!ENTITY AMP " in _XHTML_DOCTYPE
    for name in ("amp", "lt", "gt", "quot", "apos"):
        assert f"<!ENTITY {name} " not in _XHTML_DOCTYPE


def test_html5_references_resolve_in_text_and_attributes_not_comments() -> None:
    """Named and numeric references become characters; comments stay literal."""
    tree = parse_markup(
        _xhtml(
            '<p title="a&nbsp;b">&NotNestedGreaterGreater;&AMP;&#38;&amp;'
            "&percnt;&#xA0;<!-- &nbsp; --></p>"
        ),
        path=XHTML,
    )
    p = tree.getroot()[0][0]
    assert p.get("title") == "a\u00a0b"
    assert p.text == "\u2aa2\u0338&&&%\u00a0"
    assert p[0].text == " &nbsp; "


def test_line_numbers_survive_removed_declaration_and_doctype() -> None:
    """Blanked prolog text keeps each element on its source line."""
    prolog = '<!DOCTYPE html\n  PUBLIC "-//W3C//DTD XHTML 1.1//EN"\n  "x.dtd">\n'
    tree = parse_markup(_xhtml("<p>x</p>", prolog), path=XHTML)
    root = tree.getroot()
    assert root.sourceline == 5
    assert root[0].sourceline == 6


@pytest.mark.parametrize(
    ("body", "line", "name"),
    [("\n<p>&NBSP;</p>", 4, "NBSP"), ("<p>&#0;</p>", 3, "0")],
)
def test_unknown_or_invalid_reference_is_a_parse_error(
    body: str, line: int, name: str
) -> None:
    """``&NBSP;`` and ``&#0;`` raise a Clean_Error with the line and reference."""
    with pytest.raises(CleanError) as info:
        parse_markup(_xhtml(body), path=XHTML)
    message = str(info.value)
    assert str(XHTML) in message
    assert f"line {line}" in message
    assert name in message


def test_malformed_markup_is_a_parse_error() -> None:
    """A mismatched tag raises a Clean_Error naming the file and line."""
    with pytest.raises(CleanError, match=r"book\.opf, line 2:"):
        parse_markup("<package>\n<a></b>\n</package>\n", path=Path("book.opf"))


def test_external_dtd_is_not_loaded() -> None:
    """An external DTD is ignored and its internal entities still resolve."""
    text = (
        '<?xml version="1.0" encoding="iso-8859-1"?>\n'
        '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
        '"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd" [<!ENTITY e "v">]>\n'
        '<?xml-stylesheet href="s.css"?>\n<svg>&e;</svg>\n'
    )
    tree = parse_markup(text, path=Path("cover.svg"))
    assert tree.getroot().text == "v"
    assert tree.docinfo.system_url is not None
    assert tree.docinfo.system_url.endswith("svg11.dtd")
    previous = tree.getroot().getprevious()
    assert isinstance(previous, LxmlProcessingInstruction)
    assert previous.target == "xml-stylesheet"


def test_external_entity_is_never_read(tmp_path: Path) -> None:
    """A SYSTEM entity raises a Clean_Error without reading its target."""
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET", encoding="utf-8")
    text = f'<!DOCTYPE r [<!ENTITY e SYSTEM "{secret.as_uri()}">]>\n<r>&e;</r>\n'
    with pytest.raises(CleanError) as info:
        parse_markup(text, path=Path("data.xml"))
    assert "SECRET" not in str(info.value)
    assert "e" in str(info.value)


@pytest.mark.parametrize(
    ("body", "doctypes"),
    [
        ("<p>a&amp;b&#160;c&#x26;</p>", [""]),
        ("<p>a&nbsp;b</p>", [_XHTML_DOCTYPE]),
        ("<p>&foo;</p>", [_XHTML_DOCTYPE]),
        ("<p>a</b>", ["", _XHTML_DOCTYPE]),
    ],
)
def test_entity_doctype_only_for_named_references(
    monkeypatch: pytest.MonkeyPatch, body: str, doctypes: list[str]
) -> None:
    """The doctype is prepended first only for a Named_Ref; fast failures retry."""
    seen: list[str] = []
    real = cleaner._prepare  # pyright: ignore[reportPrivateUsage]

    def spy(text: str, *, xhtml: bool, doctype: str) -> str:
        """Record the doctype of each parse attempt."""
        seen.append(doctype)
        return real(text, xhtml=xhtml, doctype=doctype)

    monkeypatch.setattr(cleaner, "_prepare", spy)
    with contextlib.suppress(CleanError):
        parse_markup(_xhtml(body), path=XHTML)
    assert seen == doctypes


def test_parse_returns_an_element_tree() -> None:
    """The result is an lxml ElementTree."""
    assert isinstance(parse_markup("<r/>", path=Path("a.xml")), LxmlElementTree)


# --- code-quality-refactor: preservation oracle (task 2) ---------------------
# Verbatim copy of F's parsing path (``_entity_value``, ``_XHTML_DOCTYPE``,
# ``_blank``, ``_prepare`` and ``parse_markup``, which always prepends the entity
# doctype for ``.xhtml``), taken before code-quality-refactor task 4.14 adds the
# Named_Ref pre-check. Self-contained: it only needs ``html5``, lxml, ``I18n``
# and ``CleanError``, so tasks 4.1/4.2 (file and namespace moves) do not touch it.
_OLD_XML_PREDEFINED = frozenset({"amp", "lt", "gt", "quot", "apos"})


def _old_entity_value(value: str) -> str:
    """Write an entity replacement text as character references (F's copy)."""
    return "".join(
        {"&": "&#38;#38;", "<": "&#38;#60;"}.get(char, f"&#x{ord(char):X};")
        for char in value
    )


_OLD_XHTML_DOCTYPE = (
    "<!DOCTYPE html ["
    + "".join(
        f'<!ENTITY {name[:-1]} "{_old_entity_value(value)}">'
        for name, value in html5.items()
        if name.endswith(";") and name[:-1] not in _OLD_XML_PREDEFINED
    )
    + "]>"
)
_OLD_XML_DECLARATION = re.compile(r"\A<\?xml(?=[ \t\r\n?]).*?\?>", re.DOTALL)
_OLD_PROLOG_END = re.compile(r"<(?![!?])")
_OLD_DOCTYPE = re.compile(r"<!DOCTYPE\b(?:[^\[>]|\[[^\]]*\])*>")
_old_translate = I18n(None, "en").gettranslation


def _old_blank(match: re.Match[str]) -> str:
    """Return only the line-break characters of a match (F's copy)."""
    return re.sub(r"[^\r\n]", "", match.group())


def _old_prepare(text: str, *, xhtml: bool) -> str:
    """Remove the XML declaration and, for XHTML, swap the doctype (F's copy)."""
    text = _OLD_XML_DECLARATION.sub(_old_blank, text, count=1)
    if not xhtml:
        return text
    end = _OLD_PROLOG_END.search(text)
    cut = end.start() if end else len(text)
    return (
        _OLD_XHTML_DOCTYPE
        + _OLD_DOCTYPE.sub(_old_blank, text[:cut], count=1)
        + text[cut:]
    )


def _old_parse_markup(text: str, *, path: Path, ns: str = "clean") -> LxmlElementTree:
    """Parse a Markup_File as F's ``parse_markup`` did (unconditional doctype)."""
    parser = etree.XMLParser(
        encoding="utf-8",
        recover=False,
        resolve_entities="internal",
        load_dtd=False,
        no_network=True,
        remove_blank_text=False,
    )
    source = _old_prepare(text, xhtml=path.suffix.lower() == ".xhtml")
    try:
        root = etree.fromstring(source.encode("utf-8"), parser)
    except etree.XMLSyntaxError as error:
        raise CleanError(
            _old_translate("error.parse", ns).format(
                path=path, line=error.lineno, reason=error.msg
            )
        ) from error
    tree = root.getroottree()
    entity = next(tree.iter(etree.Entity), None)
    if entity is not None:
        raise CleanError(
            _old_translate("error.entity", ns).format(path=path, entity=entity.text)
        )
    return tree


_FRAGMENTS = (
    "a",
    " b ",
    "&amp;",
    "&lt;",
    "&gt;",
    "&quot;",
    "&apos;",
    "&#160;",
    "&#x26;",
    "&nbsp;",
    "&eacute;",
    "&foo;",
    "& ",
    "&amp",
    "&#xZZ;",
    "\r\n",
    "\n",
    "<br/>",
    "<!-- &nbsp; c -->",
    "<!-- &amp; -->",
    "<![CDATA[&nbsp; & x]]>",
    "<?pi data?>",
    '<span title="a&amp;b">s</span>',
    '<span title="a&nbsp;b">s</span>',
    '<span title="x">t</span>',
    "<i>",
    "</i>",
    "<p>",
)
"""Body fragments: text, references (valid, named, undefined, malformed), markup."""

_PROLOGS = (
    "",
    '<?xml version="1.0" encoding="utf-8"?>\n',
    '<?xml version="1.0" encoding="utf-8"?>\r\n<!DOCTYPE html>\r\n',
    "<!DOCTYPE html>\n",
    '<!DOCTYPE html\n  PUBLIC "-//W3C//DTD XHTML 1.1//EN"\n  "x.dtd">\n',
    '<!DOCTYPE html [<!ENTITY own "v">]>\n',
    "<!-- prolog &nbsp; -->\n",
)
"""Optional XML declarations, own doctypes and prolog comments."""


@st.composite
def _xhtml_texts(draw: st.DrawFn) -> str:
    """Draw an ``.xhtml`` text built from the fragments above."""
    prolog = draw(st.sampled_from(_PROLOGS))
    newline = draw(st.sampled_from(("\n", "\r\n")))
    body = "".join(draw(st.lists(st.sampled_from(_FRAGMENTS), max_size=8)))
    tail = draw(st.sampled_from(("", "<!-- end -->", "<?pi end?>", "&nbsp;")))
    return (
        f'{prolog}<html xmlns="{NS}">{newline}<head><title>t</title></head>'
        f"{newline}<body><p>{body}</p></body>{newline}</html>{tail}{newline}"
    )


def _outcome(parse: Callable[..., LxmlElementTree], text: str) -> tuple[object, ...]:
    """Return a comparable summary of parsing ``text`` with ``parse``.

    Either ``("error", message)``, or the Formatted_Output (or its error), the
    serialization of the root and its siblings, and every element's line.
    """
    try:
        tree = parse(text, path=XHTML)
    except CleanError as error:
        return ("error", str(error))
    try:
        formatted = format_tree(tree, path=XHTML)
    except CleanError as error:
        formatted = ("format-error", str(error))
    root = tree.getroot()
    siblings = [
        *reversed(list(root.itersiblings(preceding=True))),
        root,
        *root.itersiblings(),
    ]
    return (
        "tree",
        formatted,
        [etree.tostring(node, encoding="unicode") for node in siblings],
        [element.sourceline for element in root.iter()],
    )


# Feature: code-quality-refactor, Property 5: Entity doctype only when needed, same result  # noqa: E501
@settings(max_examples=200, deadline=None)
@given(_xhtml_texts())
def test_parse_markup_matches_old_property(text: str) -> None:
    """``parse_markup`` gives F's error, or F's tree, output and line numbers.

    **Validates: Requirements 3.7**
    """
    assert _outcome(parse_markup, text) == _outcome(_old_parse_markup, text)
