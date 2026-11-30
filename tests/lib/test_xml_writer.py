# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for classiques_libres_tools.lib.xml_writer."""

import re

from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree

from classiques_libres_tools.lib.xml_writer import escape_xml_text, parse_xml

# XML-safe text: markup characters mixed with printable letters/digits/space.
_xml_text = st.text(
    alphabet=st.one_of(
        st.sampled_from('&<>"'),
        st.characters(
            categories=("L", "N", "Zs"),
            exclude_characters="\u00a0",
        ),
    ),
    max_size=200,
)

_ENTITY_RE = re.compile(r"&(?!(?:amp|lt|gt|quot);)")


# Feature: create-draft-command, Property 12: XML escaping is exactly single-pass
@settings(max_examples=200)
@given(value=_xml_text)
def test_escape_is_single_pass(value: str) -> None:
    """Escaped text has no raw <, >, " and every & starts a known entity.

    **Validates: Requirements 3.5**
    """
    escaped = escape_xml_text(value)
    assert not any(c in escaped for c in '<>"')
    assert _ENTITY_RE.search(escaped) is None
    # Exactly one pass: each source '&' yields exactly one '&amp;'.
    assert escaped.count("&amp;") == value.count("&")


# Feature: create-draft-command, Property 12: XML escaping is exactly single-pass
@settings(max_examples=200)
@given(value=_xml_text)
def test_escape_matches_lxml_serialization(value: str) -> None:
    """Text set on a tree survives serialization without double-escaping.

    **Validates: Requirements 3.5**
    """
    root = etree.Element("r")
    root.text = value
    assert parse_xml(etree.tostring(root)).text == (value or None)
    # The escaped form wrapped in markup parses back to the original value.
    parsed = parse_xml(f"<r>{escape_xml_text(value)}</r>".encode())
    assert parsed.text == (value or None)
