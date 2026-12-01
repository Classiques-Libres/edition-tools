# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
r"""Edit model and matching helpers shared by the semanticate Rule_Sets.

A rule reads the Block_Text string of a :class:`TrackedText` and returns
:class:`Edit`\ s; the Semanticator accepts, orders and splices them. Context is
read on the whole string, where the ``\x00``/``\x01`` sentinels (Protected_Element,
``br``) are neither letters nor digits and so count as word boundaries, like the
start and end of the string (Req 3.5, 4.5).

Rule contract (both Rule_Sets, and the Semanticator that drives them):

- A rule is ``rule(text: TrackedText) -> list[Edit]``; the Semanticator calls
  every rule the same way and owns acceptance (single eligible node), overlap
  resolution and splicing.
- Rules that need the tree nodes (the Ordinal_Sup lookahead of the Roman numeral
  rules, Req 6.1-6.3 and 8.7) read them through :func:`ordinal_sup_follows`,
  which uses a ``nodes`` attribute on the ``TrackedText``: the Semanticator MUST
  set ``tracked.nodes = block.nodes`` (the ``(element, "text" | "tail")`` list
  of :class:`~classiques_libres_tools.lib.typographer.Block`, indexed by
  ``Meta.owner``) on the working text before running the rules, and keep owners
  unchanged between steps (it only sets ``lang = None``). Without that
  attribute no Ordinal_Sup is ever seen, so a plain ``TrackedText`` still works.

Adapted from ``se.formatting.semanticate`` (Standard Ebooks tools,
https://github.com/standardebooks/tools).
"""

import re
import unicodedata
from typing import NamedTuple

from classiques_libres_tools.lib.chapter_splitter import to_roman
from classiques_libres_tools.lib.typographer import localname
from classiques_libres_tools.lib.typography.french import LD, SR, L
from classiques_libres_tools.lib.typography.tracked import TrackedText

__all__ = [
    "BLOCKING_FOLLOW",
    "LD",
    "ROMAN",
    "SR",
    "Edit",
    "L",
    "Piece",
    "blocked_after",
    "boundary_after",
    "boundary_before",
    "is_upper",
    "is_word_char",
    "metric_measurements",
    "ordinal_sup_follows",
]

BLOCKING_FOLLOW = frozenset("'\u2019-\u2011")
"""Characters after a Match not ending with ``.`` that reject it (Req 4.4)."""

ROMAN = frozenset(to_roman(n) for n in range(1, 5000))
"""Canonical subtractive Roman_Numerals of 1..4999 (Req Roman_Numeral glossary)."""


class Piece(NamedTuple):
    """One output fragment of an :class:`Edit`.

    Attributes:
        text: Characters of this piece.
        tag: None for plain text kept in the node, else the local name
            (``"abbr"`` or ``"span"``) of an element to insert containing ``text``.
        epub_type: Epub_Type tokens of the inserted element (empty: none).
        xml_lang: ``xml:lang`` of the inserted element, or None.
    """

    text: str
    tag: str | None
    epub_type: tuple[str, ...]
    xml_lang: str | None


class Edit(NamedTuple):
    """Replacement of ``[start, end)`` of the Block_Text by ``pieces``.

    Invariant: the range lies in one eligible node; joining the pieces' ``text``
    gives the replacement characters (Req 3.6, 3.7).

    Attributes:
        start: Index in the Block_Text, inclusive.
        end: Index in the Block_Text, exclusive.
        pieces: Plain runs and elements to insert, in order.
    """

    start: int
    end: int
    pieces: tuple[Piece, ...]


def is_word_char(char: str) -> bool:
    """Return True for a letter (category L) or a decimal digit (Nd)."""
    category = unicodedata.category(char)
    return category[0] == "L" or category == "Nd"


def is_upper(char: str) -> bool:
    """Return True for an uppercase letter (category Lu)."""
    return unicodedata.category(char) == "Lu"


def boundary_before(text: str, start: int) -> bool:
    """Return True if a Word_Boundary_Before lies before ``text[start]``."""
    return start == 0 or not is_word_char(text[start - 1])


def boundary_after(text: str, end: int) -> bool:
    """Return True if a Word_Boundary_After follows ``text[:end]``."""
    return end == len(text) or not is_word_char(text[end])


_METRIC = re.compile(rf"(?<!\d)(\d+)(?:{SR})?(mm|cm|km|mg|cg|kg|ml|cl)")
"""Digit run, optional Space_Run, metric unit (Req 7.1); ``\\d`` is Unicode Nd."""


def metric_measurements(text: TrackedText) -> list[Edit]:
    """Return the metric unit edits of Req 7.1 (French and English), sorted by start.

    ``5 km`` and ``5km`` become ``5`` NBSP ``<abbr>km</abbr>``. Each Edit starts at
    the *last digit* of the run and carries it back as a leading plain Piece, then
    one NBSP Piece and the ``abbr`` Piece of the unit. So the Semanticator's
    single-node test on ``[start, end)`` also requires the digit-run end to share
    the node of the Space_Run and unit (Req 7.7), with no special case.
    """
    s = text.text
    return [
        Edit(
            m.end(1) - 1,
            m.end(),
            (
                Piece(s[m.end(1) - 1], None, (), None),
                Piece("\u00a0", None, (), None),
                Piece(m.group(2), "abbr", (), None),
            ),
        )
        for m in _METRIC.finditer(s)
        if not blocked_after(s, m.end())
    ]


def blocked_after(text: str, end: int) -> bool:
    """Return True if the character after a Match not ending with ``.`` rejects it.

    That is the case when it is not a Word_Boundary_After or is one of
    :data:`BLOCKING_FOLLOW` (Req 4.4).
    """
    if end == len(text):
        return False
    return is_word_char(text[end]) or text[end] in BLOCKING_FOLLOW


_ORDINAL_SUFFIXES = frozenset({"e", "er", "re"})
_DROP_XML_WHITESPACE = str.maketrans("", "", " \t\r\n")


def ordinal_sup_follows(text: TrackedText, end: int) -> bool:
    """Return True if ``text.text[:end]`` ends its node and an Ordinal_Sup follows.

    That is: the character at ``end - 1`` is the last one of its text or tail
    node, and the next node in document order is the text of a ``sup`` element
    whose text, ignoring XML_Whitespace, is ``e``, ``er`` or ``re`` (Req 6.1 (b)).
    Reads ``text.nodes`` as set by the Semanticator (see the module docstring);
    returns False when it is absent.
    """
    nodes = getattr(text, "nodes", ())
    if end <= 0:
        return False
    owner = text.meta[end - 1].owner
    if owner < 0 or owner + 1 >= len(nodes):
        return False
    if end < len(text.text) and text.meta[end].owner == owner:
        return False  # Not the end of its node.
    element, kind = nodes[owner + 1]
    return (
        kind == "text"
        and localname(element) == "sup"
        and "".join(element.itertext()).translate(_DROP_XML_WHITESPACE)
        in _ORDINAL_SUFFIXES
    )
