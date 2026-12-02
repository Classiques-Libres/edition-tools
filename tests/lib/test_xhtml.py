# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for ``lib/xhtml.py``: shared namespaces and DOM helpers."""

import re

from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree

from classiques_libres_tools.lib.xhtml import (
    children,
    localname,
    split_tokens,
    strip_noterefs,
)

_DOC = (
    '<p xmlns="http://www.w3.org/1999/xhtml"'
    ' xmlns:epub="http://www.idpf.org/2007/ops">'
    'a<!--c--><?pi x?><i>b</i><a epub:type="noteref">1</a> tail'
    "</p>"
)


def test_localname_of_comment_and_pi_is_empty() -> None:
    """Comments and processing instructions have no local name."""
    root = etree.fromstring(_DOC)
    assert localname(root) == "p"
    assert [localname(node) for node in root] == ["", "", "i", "a"]


def test_children_skips_comments_and_pis() -> None:
    """Only element children are returned."""
    root = etree.fromstring(_DOC)
    assert [localname(c) for c in children(root)] == ["i", "a"]


def test_strip_noterefs_keeps_tails() -> None:
    """A removed noteref leaves its tail after the previous sibling."""
    root = etree.fromstring(_DOC)
    strip_noterefs(root)
    assert [localname(c) for c in children(root)] == ["i"]
    assert root[-1].tail == " tail"


_WORDS = st.sampled_from(["a", "chapter", "z3998:poem", "se:x", "b-c"])
_SPACES = st.sampled_from([" ", "\t", "\r", "\n", "\u00a0", "\u2009", "\u3000", "\x85"])


# Feature: code-quality-refactor, Property 4: epub:type split on XML whitespace
@settings(max_examples=200)
@given(st.lists(st.one_of(_WORDS, _SPACES), max_size=12).map("".join))
def test_split_tokens_property(value: str) -> None:
    """``split_tokens`` splits on XML whitespace only.

    **Validates: Requirements 2.8**
    """
    tokens = split_tokens(value)
    assert tokens == [t for t in re.split("[ \t\r\n]+", value) if t]
    if not any(c in value for c in "\u00a0\u2009\u3000\x85"):
        assert tokens == value.split()
