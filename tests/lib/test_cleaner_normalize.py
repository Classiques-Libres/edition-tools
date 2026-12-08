# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the tree normalization of ``lib.cleaner``."""

from pathlib import Path

import pytest
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.lib.cleaner import _normalize, parse_markup  # pyright: ignore[reportPrivateUsage]
from edition_tools.lib.errors import CleanError

XHTML = Path("chapter-1.xhtml")
SVG = Path("cover.svg")
NS = "http://www.w3.org/1999/xhtml"
SVG_NS = "http://www.w3.org/2000/svg"
EPUB_NS = "http://www.idpf.org/2007/ops"
DECOMPOSED = "e\u0301"


def _tree(text: str, path: Path = XHTML) -> LxmlElementTree:
    """Parse and normalize ``text``."""
    tree = parse_markup(text, path=path)
    _normalize(tree, path=path)
    return tree


def test_nfc_on_text_tail_comment_pi_and_attributes() -> None:
    """Every node kind, including prolog and epilog siblings, ends up in NFC."""
    tree = _tree(
        f"<!--{DECOMPOSED}--><?pi {DECOMPOSED}?>"
        f'<html xmlns="{NS}"><p title="{DECOMPOSED}">{DECOMPOSED}<br/>{DECOMPOSED}'
        f"<!--{DECOMPOSED}--></p></html><!--{DECOMPOSED}-->"
    )
    root = tree.getroot()
    p = root[0]
    prolog = list(root.itersiblings(preceding=True))
    assert [node.text for node in prolog] == ["é", "é"]
    assert next(root.itersiblings()).text == "é"
    assert (p.text, p[0].tail, p[1].text, p.get("title")) == ("é", "é", "é", "é")


def test_attribute_values_stripped_and_href_encoded() -> None:
    """XML_Whitespace is stripped (not U+00A0) and ``href`` is percent-encoded."""
    root = _tree(
        f'<html xmlns="{NS}"><a href=" chap 1.xhtml#é " title="\u00a0x\t">a</a></html>'
    ).getroot()
    assert root[0].get("href") == "chap%201.xhtml#%C3%A9"
    assert root[0].get("title") == "\u00a0x"


def test_xhtml_names_lowered_other_namespaces_kept() -> None:
    """XHTML names are lower-cased; SVG ``viewBox`` and ``linearGradient`` are kept."""
    root = _tree(
        f'<HTML xmlns="{NS}" xmlns:svg="{SVG_NS}"><P ID="x" Lang="fr">'
        '<svg:svg viewBox="0 0 1 1"><svg:linearGradient/></svg:svg></P></HTML>'
    ).getroot()
    p = root[0]
    assert root.tag == f"{{{NS}}}html"
    assert p.tag == f"{{{NS}}}p"
    assert list(p.attrib) == ["id", "lang"]
    assert p[0].tag == f"{{{SVG_NS}}}svg"
    assert list(p[0].attrib) == ["viewBox"]
    assert p[0][0].tag == f"{{{SVG_NS}}}linearGradient"


def test_namespaced_attribute_local_name_lowered() -> None:
    """``epub:TYPE`` becomes ``epub:type`` in the same namespace, then sorted."""
    root = _tree(
        f'<html xmlns="{NS}" xmlns:epub="{EPUB_NS}">'
        '<section epub:TYPE="z3998:poem chapter  bodymatter"/></html>'
    ).getroot()
    assert dict(root[0].attrib) == {
        f"{{{EPUB_NS}}}type": "bodymatter chapter z3998:poem"
    }


def test_class_sorted_in_xhtml_only() -> None:
    """``class`` tokens are sorted for ``.xhtml`` and left alone for ``.svg``."""
    xhtml = _tree(f'<html xmlns="{NS}"><p class=" eoc b  A a"/></html>').getroot()
    assert xhtml[0].get("class") == "A a b eoc"
    svg = _tree(f'<svg xmlns="{SVG_NS}"><G class="b a"/></svg>', SVG).getroot()
    assert svg[0].get("class") == "b a"
    assert svg[0].tag == f"{{{SVG_NS}}}G"


def test_duplicate_attribute_after_lowering() -> None:
    """``ID`` and ``id`` on one element raise with the element's line."""
    with pytest.raises(CleanError) as info:
        _tree(f'<html xmlns="{NS}">\n<p ID="a" id="b"/></html>')
    assert "line 2:" in str(info.value)
    assert "attribute id " in str(info.value)


def test_non_xhtml_names_untouched() -> None:
    """Outside ``.xhtml`` files, element and attribute names keep their case."""
    root = _tree(f'<HTML xmlns="{NS}"><P ID="a" id="b"/></HTML>', SVG).getroot()
    assert root.tag == f"{{{NS}}}HTML"
    assert list(root[0].attrib) == ["ID", "id"]
