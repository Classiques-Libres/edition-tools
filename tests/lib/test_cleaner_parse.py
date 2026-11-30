# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the input preparation and safe parsing of ``lib.cleaner``."""

import socket
from pathlib import Path

import pytest
from lxml import etree

from classiques_libres_tools.lib.cleaner import _XHTML_DOCTYPE, parse_markup
from classiques_libres_tools.lib.errors import CleanError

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
    assert tree.docinfo.system_url.endswith("svg11.dtd")
    assert tree.getroot().getprevious().target == "xml-stylesheet"


def test_external_entity_is_never_read(tmp_path: Path) -> None:
    """A SYSTEM entity raises a Clean_Error without reading its target."""
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET", encoding="utf-8")
    text = f'<!DOCTYPE r [<!ENTITY e SYSTEM "{secret.as_uri()}">]>\n<r>&e;</r>\n'
    with pytest.raises(CleanError) as info:
        parse_markup(text, path=Path("data.xml"))
    assert "SECRET" not in str(info.value)
    assert "e" in str(info.value)


def test_parse_returns_an_element_tree() -> None:
    """The result is an lxml ElementTree."""
    assert isinstance(parse_markup("<r/>", path=Path("a.xml")), etree._ElementTree)
