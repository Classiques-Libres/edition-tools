# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""English semanticate Rule_Set (name titles, abbreviations, measurements, numerals).

Adapted from ``se.formatting.semanticate`` (Standard Ebooks tools,
https://github.com/standardebooks/tools).
"""

import re
from collections.abc import Callable

from edition_tools.lib.semantics import (
    LD,
    ROMAN,
    SR,
    Edit,
    Piece,
    blocked_after,
    boundary_before,
    is_upper,
    metric_measurements,
)
from edition_tools.lib.typography.tracked import TrackedText, starts_url_token

_NAME_TITLE = ("z3998:name-title",)
_INITIALISM = ("z3998:initialism",)
_SPACES = frozenset(" \t\r\n\u00a0\u202f\u2009")
"""Characters of a Space_Run (same set as ``SR``)."""
_SR = re.compile(SR)

_TITLES = re.compile(
    r"(?:Capt|Col|Drs|Dr|Esq|Fr|Hon|Lieut|Lt|MM|Mdlle|Messers|Messrs|Mlles|Mlle"
    r"|Mmes|Mme|Mon|Mrs|Mr|Ms|Prof|Pvt|Rev)\."
)
_ST = re.compile(r"St\.")
_M = re.compile(r"M\.")
_M_WORDS = re.compile(rf"(?:le|la|des|de|von|van)(?!{LD})")
_M_PRE_WORDS = frozenset({"an", "letter", "the"})

_NAMED_INITIALISMS = {
    **dict.fromkeys(("MP", "HMS", "SS", "NB", "WC", "IOU"), _INITIALISM),
    **dict.fromkeys(("RA", "MA", "MD", "KC", "QC"), (*_INITIALISM, *_NAME_TITLE)),
    "USA": (*_INITIALISM, "z3998:place"),
}
_COMPASS = frozenset("NESW")
_LETTER_START = re.compile(r"[A-Z]")

_PLAIN = re.compile(
    r"(?:Bros|Mt|Jr|etc|ed|Vols|vols|Vol|vol|Co|Inc|Ltd|Gov|gov|MSS|MS|Viz|viz|Cf|cf"
    r"|Vs|vs|Ff|ff|Lib|lib|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)\."
)
_NUMBERED = re.compile(rf"(?:Chap|chap|Nos|No|pp|p)\.(?={SR}\d)")
_INST = re.compile(r"inst\.")
_LATIN_INITIALISMS = re.compile(r"(?:i\.e|I\.e|e\.g|E\.g|P\.P\.S|P\.S)\.")
_PHD = re.compile(rf"Ph\.?(?:{SR})?D\.?")
_GIVEN_NAMES = re.compile(r"(?:Thos|Jas|Chas|Wm)\.")
_DIMENSIONS = re.compile(r"[1-4]D")


def _accepted(text: str, start: int, end: int) -> bool:
    """Return True if ``text[start:end]`` meets the Req 4.1, 4.3 and 4.4 boundaries."""
    return boundary_before(text, start) and (
        text[end - 1] == "." or not blocked_after(text, end)
    )


def _wrap(
    pattern: re.Pattern[str],
    text: str,
    epub_type: tuple[str, ...] = (),
    *,
    rewrite: str | None = None,
    xml_lang: str | None = None,
) -> list[Edit]:
    """Abbr_Wrap (or rewrite) every accepted match of ``pattern`` in ``text``.

    A ``rewrite`` with a space is skipped when its last word, glued to what follows
    the match, would start a new URL_Token (``Ph.D.http://`` -> ``D.http://``).
    """
    tail = rewrite.rsplit(" ", 1)[1] if rewrite and " " in rewrite else None
    return [
        Edit(m.start(), m.end(), (Piece(rewrite or m[0], "abbr", epub_type, xml_lang),))
        for m in pattern.finditer(text)
        if _accepted(text, m.start(), m.end())
        and not (tail and starts_url_token(tail + text[m.end() :]))
    ]


def _m_excluded(text: str, start: int) -> bool:
    """Return True if the context before ``M.`` at ``start`` excludes it (Req 8.1).

    Excluded: a Space_Run preceded by a capitalized word (``Jean M.``), by ``an``,
    ``letter`` or ``the``, or by an initial (``J. M.``, ``J M.``).
    """
    i = start
    while i > 0 and text[i - 1] in _SPACES:
        i -= 1
    if i == start:
        return False
    dot = text[i - 1] == "." if i > 0 else False
    k = j = i - dot
    while k > 0 and text[k - 1].isalpha():
        k -= 1
    word = text[k:j]
    if not word or not boundary_before(text, k):
        return False
    if len(word) == 1 and is_upper(word):
        return True
    return not dot and (
        word in _M_PRE_WORDS or (is_upper(word[0]) and word[1:].islower())
    )


def name_titles(text: TrackedText) -> list[Edit]:
    """Name titles with ``.``, ``M.`` in context and ``St.`` (Req 8.1, 8.2)."""
    s = text.text
    edits = _wrap(_TITLES, s, _NAME_TITLE)
    for m in _ST.finditer(s):
        if boundary_before(s, m.start()):
            nbsp = m.end() < len(s) and s[m.end()] == "\u00a0"
            edits.append(
                Edit(
                    m.start(),
                    m.end(),
                    (Piece("St.", "abbr", _NAME_TITLE if nbsp else (), None),),
                )
            )
    for m in _M.finditer(s):
        space = _SR.match(s, m.end())
        if not space or not boundary_before(s, m.start()) or _m_excluded(s, m.start()):
            continue
        p = space.end()
        capitalized = p + 1 < len(s) and is_upper(s[p]) and s[p + 1].islower()
        if capitalized or _M_WORDS.match(s, p):
            edits.append(
                Edit(m.start(), m.end(), (Piece("M.", "abbr", _NAME_TITLE, None),))
            )
    return edits


def initialisms(text: TrackedText) -> list[Edit]:
    """Fixed initialisms and compass points, rewritten to dotted form (Req 8.3).

    At each start, the longest accepted Match wins; for one Match, a named
    initialism wins over the compass reading (``SS``).
    """
    s = text.text
    edits: list[Edit] = []
    for m in _LETTER_START.finditer(s):
        start = m.start()
        if not boundary_before(s, start):
            continue
        letters, i = "", start
        ends: list[tuple[str, int]] = []
        while len(letters) < 3 and i < len(s) and "A" <= s[i] <= "Z":
            letters += s[i]
            i += 1 + (i + 1 < len(s) and s[i + 1] == ".")
            ends.append((letters, i))
        for found, end in reversed(ends):
            epub_type = _NAMED_INITIALISMS.get(found)
            if epub_type is None and len(found) > 1 and _COMPASS.issuperset(found):
                epub_type = ("se:compass",)
            if epub_type and (s[end - 1] == "." or not blocked_after(s, end)):
                dotted = "".join(f"{c}." for c in found)
                edits.append(
                    Edit(start, end, (Piece(dotted, "abbr", epub_type, None),))
                )
                break
    return edits


def abbreviations(text: TrackedText) -> list[Edit]:
    """Abbreviations, months, ``inst.``, ``i.e.``, ``Ph. D.``, ``1D`` (Req 8.4, 8.5)."""
    s = text.text
    return [
        *_wrap(_PLAIN, s),
        *_wrap(_NUMBERED, s),
        *_wrap(_INST, s, xml_lang="la"),
        *_wrap(_LATIN_INITIALISMS, s, _INITIALISM),
        *_wrap(_PHD, s, _NAME_TITLE, rewrite="Ph. D."),
        *_wrap(_GIVEN_NAMES, s, ("z3998:given-name",)),
        *_wrap(_DIMENSIONS, s, _INITIALISM),
    ]


_RUN = "0-9½¼¾⅙⅚⅛⅜⅝⅞"
"""Characters of an imperial number run (Req 7.2); ``\\d`` below is Unicode Nd."""
_IMPERIAL = re.compile(
    rf"(?<![$£,\d{_RUN}])([\d{_RUN}]+)(?:{SR})?"
    r"(?:(ft|yds|yd|mi|pt|qt|gal|oz|lbs|lb)(\.?)|(in)\.)"
)
_NUMBER_WORD = re.compile(rf"(?:No\.|no\.|Number|number)(?:{SR})\Z")
_SPEED = re.compile(rf"(?<!\d)(\d+)(?:{SR})?(?i:(m\.?p\.?h|h\.?p))(\.?)")


def _unit(s: str, m: re.Match[str], group: int, unit: str, end: int) -> Edit:
    """Return a measurement Edit from the last character of ``m[group]`` to ``end``.

    The number's last character is carried back as a leading plain Piece, so the
    Semanticator's single-node test covers the run end, the Space_Run and the unit
    (Req 7.7), as in :func:`metric_measurements`.
    """
    last = m.end(group) - 1
    return Edit(
        last,
        end,
        (
            Piece(s[last], None, (), None),
            Piece("\u00a0", None, (), None),
            Piece(unit, "abbr", (), None),
        ),
    )


def measurements(text: TrackedText) -> list[Edit]:
    """Metric, imperial, ``in.``, ``mph`` and ``hp`` units (Req 7.1 to 7.4)."""
    s = text.text
    edits = metric_measurements(text)
    for m in _IMPERIAL.finditer(s):
        if m[4]:  # ``in.``: not a number after No./Number (Req 7.3)
            if not _NUMBER_WORD.search(s, 0, m.start()):
                edits.append(_unit(s, m, 1, "in.", m.end()))
        elif m[3] or not blocked_after(s, m.end()):
            edits.append(_unit(s, m, 1, f"{m[2]}.", m.end()))
    for m in _SPEED.finditer(s):
        unit = m[2].lower().replace(".", "")
        # A bare ``mph.``/``hp.`` keeps its ``.`` (a sentence end); ``m.p.h.`` owns it.
        end = m.end() if "." in m[2] else m.end(2)
        if s[end - 1] == "." or not blocked_after(s, end):
            edits.append(_unit(s, m, 1, unit, end))
    return sorted(edits, key=lambda e: (e.start, -e.end))


_AM_PM = re.compile(rf"([ap])\.(?:{SR})?m\.")
_CLOCK = re.compile(rf"(?<!\d)(\d{{1,2}})(?:{SR})?([aApP])\.?[mM]\.?")
_TV = re.compile(r"T\.V\.|TV")
_ERA = re.compile(r"(?:A\.D\.|AD|B\.C\.|BC)")
_CLOSING_END = re.compile(r"[\u201d\u2019]?\Z")
_ERA_TYPE = ("se:era", "z3998:initialism")
_MONEY = re.compile(r"(?<=\d)[sd]\.")
_FORMATS = re.compile(r"(?:4to|8vo|12mo|16mo|18mo|32mo|48mo|64mo)")


def _clock_prefixed(s: str, start: int) -> bool:
    """Return True if ``a.m.``/``p.m.`` at ``start`` follows a number (Req 8.6)."""
    i = start
    while i > 0 and s[i - 1] in _SPACES:
        i -= 1
    return i > 0 and s[i - 1].isdecimal()


def _sentence_end(s: str, i: int) -> bool:
    """Return True if an era's ``.`` ending at ``i`` ends a sentence (Req 8.6).

    That is: the end of the Block_Text, optionally after U+201D or U+2019, or a
    Space_Run followed by an uppercase letter.
    """
    if _CLOSING_END.match(s, i):
        return True
    space = _SR.match(s, i)
    return bool(space) and space.end() < len(s) and is_upper(s[space.end()])


def time_era(text: TrackedText) -> list[Edit]:
    """``a.m.``/``p.m.``, ``TV``, ``AD``/``BC``, ``s.``/``d.``, ``8vo`` (Req 8.6)."""
    s = text.text
    edits = [
        Edit(m.start(), m.end(), (Piece(f"{m[1]}.m.", "abbr", (), None),))
        for m in _AM_PM.finditer(s)
        if boundary_before(s, m.start()) and not _clock_prefixed(s, m.start())
    ]
    for m in _CLOCK.finditer(s):
        if _accepted(s, m.start(), m.end()):
            last = m.end(1) - 1
            pieces = (
                Piece(s[last], None, (), None),
                Piece(" ", None, (), None),
                Piece(f"{m[2].lower()}.m.", "abbr", (), None),
            )
            edits.append(Edit(last, m.end(), pieces))
    edits += _wrap(_TV, s, _INITIALISM, rewrite="TV")
    for m in _ERA.finditer(s):
        if not _accepted(s, m.start(), m.end()):
            continue
        pieces = (Piece(m[0].replace(".", ""), "abbr", _ERA_TYPE, None),)
        if m[0].endswith(".") and _sentence_end(s, m.end()):
            pieces += (Piece(".", None, (), None),)
        edits.append(Edit(m.start(), m.end(), pieces))
    edits += [
        Edit(m.start(), m.end(), (Piece(m[0], "abbr", (), None),))
        for m in _MONEY.finditer(s)
    ]
    edits += _wrap(_FORMATS, s)
    return sorted(edits, key=lambda e: (e.start, -e.end))


_ROMAN_RUN = re.compile(r"([IVXLCDM]+|[ivxlcdm]+)(st|nd|rd|th)?")
"""An upper or all-lowercase letter run, then an optional ordinal suffix (Req 8.7).

Only an uppercase run may take the suffix (see :func:`_roman_ok`), so ``list``
is not ``li`` + ``st``.
"""
_ROMAN_EXCLUDED = frozenset({"MI", "DI", "MIX"})
"""Compared on the uppercased run (case-insensitive, Req 8.7)."""


def _roman_ok(s: str, m: re.Match[str]) -> bool:
    """Return True if the run ``m`` is an English Roman numeral to wrap (Req 8.7)."""
    numeral, end = m[1], m.end()
    if not boundary_before(s, m.start()) or blocked_after(s, end):
        return False
    if m[2] and numeral.islower():
        return False  # A lowercase run takes no suffix (``list``, ``mist``).
    if numeral == "i":
        return True
    upper = numeral.upper()
    if upper not in ROMAN or upper in _ROMAN_EXCLUDED:
        return False
    if len(numeral) > 1:
        return True
    # Single V/X/v/x, not before a word joiner and ``⸺`` (obscured name).
    return upper in "VX" and s[m.end(1) : m.end(1) + 2] != "\u2060\u2e3a"


def roman_numerals(text: TrackedText) -> list[Edit]:
    """Roman_Wrap upper and lowercase Roman numerals, suffix outside (Req 8.7)."""
    s = text.text
    return [
        Edit(m.start(), m.end(1), (Piece(m[1], "span", ("z3998:roman",), None),))
        for m in _ROMAN_RUN.finditer(s)
        if _roman_ok(s, m)
    ]


RULES: tuple[Callable[[TrackedText], list[Edit]], ...] = (
    name_titles,
    initialisms,
    abbreviations,
    measurements,
    time_era,
    roman_numerals,
)
"""Ordered rule steps (Req 3.8)."""
