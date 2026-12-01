# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""French semanticate Rule_Set (name titles, abbreviations, measurements, numerals).

Each rule regex consumes only its Match; the context it needs is read in
lookaheads (so a rejected candidate never hides a later one) and checked in
Python where ``re`` lacks a class (uppercase letter, Word_Boundary_Before).

Adapted from ``se.formatting.semanticate`` (Standard Ebooks tools,
https://github.com/standardebooks/tools).
"""

import re
from collections.abc import Callable

from classiques_libres_tools.lib.semantics import (
    ROMAN,
    SR,
    Edit,
    L,
    Piece,
    blocked_after,
    boundary_after,
    boundary_before,
    is_upper,
    metric_measurements,
    ordinal_sup_follows,
)
from classiques_libres_tools.lib.typography.tracked import TrackedText

_NAME_TITLE = ("z3998:name-title",)
_SPACES = frozenset(" \t\r\n\u00a0\u202f\u2009")
"""The characters of :data:`SR` (Space_Run)."""

_Check = Callable[[str, re.Match[str]], bool] | None
_Rule = tuple[re.Pattern[str], tuple[str, ...], _Check]

_M_FOLLOW = re.compile(rf"(des?|du|le|la)|d['\u2019]{L}")
"""Lowercase words allowed after ``M.`` and its Space_Run (Req 5.1)."""


def _m_context(text: str, m: re.Match[str]) -> bool:
    """Return True if ``M.`` has the following and preceding context of Req 5.1."""
    i = m.start(1)
    follow = _M_FOLLOW.match(text, i)
    if not (
        (i < len(text) and is_upper(text[i]))
        or (follow and (follow.group(1) is None or boundary_after(text, follow.end())))
    ):
        return False
    j = m.start()
    while j and text[j - 1] in _SPACES:
        j -= 1
    if j == m.start():
        return True
    if j >= 2 and text[j - 1] == "." and is_upper(text[j - 2]):
        return False  # "J. M. Dupont"
    k = j
    while k and text[k - 1].isalpha():
        k -= 1
    return not (k < j and is_upper(text[k]))  # "Jean M. Dupont"


def _upper_next(text: str, m: re.Match[str]) -> bool:
    """Return True if the letter captured in the lookahead is uppercase."""
    return is_upper(m.group(1))


def _number_next(text: str, m: re.Match[str]) -> bool:
    """Return True if a digit, or a Roman_Numeral then a boundary, follows (Req 5.5)."""
    number = m.group(1)
    return number.isdecimal() or (number in ROMAN and boundary_after(text, m.end(1)))


_NAME_TITLES: tuple[_Rule, ...] = (
    (re.compile(rf"M\.(?={SR}())"), _NAME_TITLE, _m_context),
    (
        re.compile(rf"(?:MM\.|(?:Mmes?|Mlles?|Mgrs?|Dr|Pr)\.?)(?={SR}({L}))"),
        _NAME_TITLE,
        _upper_next,
    ),
    (re.compile(rf"Ste?s?\.?(?=(?:[-\u2011]|{SR})({L}))"), (), _upper_next),
    (re.compile(r"N\.B\.|P\.-?S\."), ("z3998:initialism",), None),
)
_ABBREVIATIONS: tuple[_Rule, ...] = (
    (re.compile(r"(?:etc|cf|c\.-à-d|ibid|éd)\."), (), None),
    (re.compile(rf"(?:pp?|t|vol|chap)\.(?={SR}(\d|[IVXLCDM]+))"), (), _number_next),
    (re.compile(rf"(?:av|apr)\.{SR}J\.[-\u2011]C\."), ("se:era",), None),
)


def _apply(rules: tuple[_Rule, ...], text: TrackedText) -> list[Edit]:
    """Return the Abbr_Wrap edits of ``rules`` on ``text.text``, sorted by start."""
    s = text.text
    edits = [
        Edit(m.start(), m.end(), (Piece(m.group(), "abbr", types, None),))
        for pattern, types, check in rules
        for m in pattern.finditer(s)
        if boundary_before(s, m.start()) and (check is None or check(s, m))
    ]
    return sorted(edits, key=lambda e: (e.start, -e.end))


def name_titles(text: TrackedText) -> list[Edit]:
    """Wrap ``M.``, ``Mme``..., ``St``... and ``N.B.``/``P.-S.`` (Req 5.1-5.3, 5.7)."""
    return _apply(_NAME_TITLES, text)


def abbreviations(text: TrackedText) -> list[Edit]:
    """Wrap ``etc.``..., ``p.``/``t.``... + number, ``av. J.-C.`` (Req 5.4-5.6)."""
    return _apply(_ABBREVIATIONS, text)


measurements = metric_measurements
"""Metric units (Req 7.1), shared with the English Rule_Set."""

EXCLUSIONS = frozenset({"MI", "DI", "MIX", "DIX", "CC", "CD", "CV"})
"""Words never wrapped as Roman numerals, even before an Ordinal_Sup (Req 6.5)."""

_ROMAN_RUN = re.compile(r"[IVXLCDM]+")
_ROMAN_STOP = frozenset("\u2060\u2e3a")
"""Word joiner and ``⸺`` after a candidate reject it (Req 6.6)."""


def _roman_ok(s: str, text: TrackedText, m: re.Match[str]) -> bool:
    """Return True if the run ``m`` is a French Roman numeral to wrap (Req 6)."""
    numeral, start, end = m.group(), m.start(), m.end()
    if numeral not in ROMAN or numeral in EXCLUSIONS or not boundary_before(s, start):
        return False
    if end < len(s) and (
        s[end] in _ROMAN_STOP
        or (s[end] == "." and end + 1 < len(s) and is_upper(s[end + 1]))
    ):
        return False  # Initials "X.Y.", obscured names "X⸺" (Req 6.6).
    ordinal = ordinal_sup_follows(text, end)
    if numeral == "I":
        return ordinal  # Req 6.3, 6.4.
    if len(numeral) == 1 and numeral not in "VX":
        return False  # Single C, D, L, M (Req 6.4).
    return ordinal or not blocked_after(s, end)  # Req 6.1 (a)/(b), 6.7.


def roman_numerals(text: TrackedText) -> list[Edit]:
    """Roman_Wrap uppercase Roman numerals, ordinals included (Req 6).

    The Match is the numeral alone; a following ``.``, punctuation or Ordinal_Sup
    stays outside the ``span`` (Req 6.8).
    """
    s = text.text
    return [
        Edit(m.start(), m.end(), (Piece(m.group(), "span", ("z3998:roman",), None),))
        for m in _ROMAN_RUN.finditer(s)
        if _roman_ok(s, text, m)
    ]


RULES: tuple[Callable[[TrackedText], list[Edit]], ...] = (
    name_titles,
    abbreviations,
    measurements,
    roman_numerals,
)
"""Ordered rule steps (Req 3.8)."""
