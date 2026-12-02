# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""French typography rules, applied in place to a :class:`TrackedText`.

Adapted from ``se.typography.typogrify`` (Standard Ebooks tools,
https://github.com/standardebooks/tools) for the Classiques Libres French house
style: NNBSP before ``; ! ?`` and inside ``« »``, NBSP before ``:``, en dash for
incises, ``—`` for dialogue at paragraph start, ``sup`` ordinals and the mandatory
``œ``/``æ`` ligatures. Every rule is idempotent: the forms it writes are left
unchanged by a second pass.
"""

import re
from collections.abc import Callable

from classiques_libres_tools.lib.typography.tracked import TrackedText

SUBTITLE_SEPARATOR = "\u00a0: "
"""Separator between a title and its subtitle (build-title, build-toc)."""
TITLE_CASE = False
"""Token-derived titles capitalize the first letter only (build-title)."""

SR = r"[ \t\r\n\u00a0\u202f\u2009]+"
"""Space_Run: XML_Whitespace, NBSP, NNBSP and thin space."""
L = r"[^\W\d_]"
"""A letter."""
LD = r"[^\W_]"
"""A letter or a digit."""
PRE = r"(?:[^\W_]|[»)\]…\u201d])"
"""A character after which ``; ! ? :`` get a space (Req 4.2, 4.4)."""
_NOT_SR = r"[^ \t\r\n\u00a0\u202f\u2009]"

LIGATURES = frozenset(
    {
        "oeuvre",
        "oeuvres",
        "oeil",
        "coeur",
        "coeurs",
        "soeur",
        "soeurs",
        "boeuf",
        "boeufs",
        "oeuf",
        "oeufs",
        "noeud",
        "noeuds",
        "voeu",
        "voeux",
        "moeurs",
        "manoeuvre",
        "manoeuvres",
    }
)
"""Words (lowercase, spelled with ``oe``/``ae``) whose ligature is mandatory."""

_LIGATURE_OF = {"o": "œ", "O": "Œ", "a": "æ", "A": "Æ"}
_LIG_PAIR = re.compile(r"([oOaA])[eE]")

# Steps 1 and 2: ellipsis. Step 1 also takes a Space_Run before "..."/"…" so that
# step 23 cannot create a new "etc…" for a second pass.
_ETC = re.compile(rf"(?<!{L})etc(?:(?:\.?(?:{SR})?(?:…|\.\.\.))+|\.)(?![.…]|{L})")
_ELLIPSIS = re.compile(r"(?<!\.)\.\.\.(?!\.)")
# Steps 4 to 6: quotes and apostrophe.
_DQUOTE = re.compile('"')
_AFTER_INNER_OPEN = re.compile(rf"(?<=\u201c){SR}")
_BEFORE_INNER_CLOSE = re.compile(rf"{SR}(?=\u201d)")
_APOSTROPHE = re.compile(rf"(?<={L})'(?={L})")
# Steps 7 and 8: dashes.
_DIALOGUE = re.compile(
    # Leading NBSP/NNBSP are skipped too: step 8 would turn them into a space.
    rf"(?<![^\x01])([ \t\r\n\u00a0\u202f\u2009]*)"
    rf"(?:---|--|-(?!\d)|[\u2013\u2014\u2015])(?:{SR})?"
)
# A dash after "«" or before ";!?:»" counts as spaced on that side, because steps
# 17 to 21 insert a Space_Run there; a second pass would otherwise see a new incise.
# A whole Space_Run right after "\x01" or at the start of the text is not a left
# space: the formatter writes a line break after "br" and strips a block's leading
# whitespace, so a second pass would not read the same incise.
_LEFT = rf"(?:(?<=[^\x01 \t\r\n\u00a0\u202f\u2009]){SR}|(?<=«))"
_RIGHT = rf"(?:{SR}|(?=[;!?:»]))"
_INCISE = re.compile(
    rf"(?:{_LEFT}|(?<={L}))(?:---|--)(?:{_RIGHT}|(?={L}))"
    rf"|{_LEFT}-{_RIGHT}"
    rf"|{_LEFT}\u2013(?:{SR}|(?=[.,;:!?…)»\x00\x01])|\Z)"
)
_CLOSING_FOLLOW = re.compile(r"[ \t\r\n\u00a0\u202f\u2009]*(?:[.,;:!?…)»]|\Z)")
# Steps 9 to 14: ordinals and abbreviations.
_ORD_RE = re.compile(rf"(?<!{LD})(\d+)(?:ère|ere|re)(?!{L})")
_ORD_ER = re.compile(rf"(?<!{LD})(\d+)er(?!{L})")
_ORD_IER = re.compile(rf"(?<!{LD})Ier(?!{LD})")
_ORD_E = re.compile(rf"(?<!{LD})(\d+|[IVXLCDM]{{2,}})(?:ième|ieme|ème|eme|e)(?!{L})")
_NUMERO = re.compile(rf"([Nn])[\u00b0\u00ba](?:{SR})?(?=\d)")
# Also before ";!?:»", where steps 17 to 21 insert a Space_Run (idempotence).
_MR = re.compile(rf"(?<!{LD})Mr\.?(?={SR}|[;!?:»])")
_ABBR = re.compile(rf"(?<!{LD})(Mme|Mlle|Mgr|Dr)\.(?={SR}({L}))")
# Step 15: ligatures.
_EX_AEQUO = re.compile(rf"(?<!{L})(ex{SR})(aequo)(?!{L})", re.IGNORECASE)
_WORD = re.compile(rf"{L}+")
# Steps 16 to 23: spaces.
_BANG_GAP = re.compile(rf"(?<=[!?]){SR}(?=[!?])")
# Not after "\x01": the formatter writes a line break after "br" (idempotence).
_SPACE_HIGH = re.compile(rf"(?<=[^ \t\r\n\x01]){SR}(?=[;!?])")
_HIGH = re.compile(rf"(?<={PRE})([;!?])")
_SPACE_COLON = re.compile(rf"(?<=[^ \t\r\n\x01]){SR}(?=:)")
_COLON = re.compile(rf"(?<={PRE}):")
# Any character other than XML_Whitespace after "«" (even an NBSP ending the
# Block_Text) makes the whole Space_Run an NNBSP (Req 4.6, 4.11).
_OPEN_GUILLEMET = re.compile(rf"«(?=[ \t\r\n]*[^ \t\r\n])(?:{SR})?")
_CLOSE_GUILLEMET = re.compile(rf"(?<={_NOT_SR})(?:{SR})?»")
_BEFORE_COMMA = re.compile(rf"(?<={LD}){SR}(?=[,.])")
_BEFORE_ELLIPSIS = re.compile(rf"(?<={L}){SR}(?=…)")


def _ligate(word: str) -> str:
    """Replace each ``oe``/``ae`` pair of ``word`` with its ligature (Req 8.2).

    The ligature is upper case when the ``o`` or ``a`` is; other letters keep
    their case.
    """
    return _LIG_PAIR.sub(lambda m: _LIGATURE_OF[m.group(1)], word)


def _ligate_word(m: re.Match[str]) -> str:
    """Ligate a matched word if it is in :data:`LIGATURES` (Req 8.1, 8.3)."""
    word = m.group()
    return _ligate(word) if word.casefold() in LIGATURES else word


def _inner_quotes(text: TrackedText) -> dict[int, str]:
    """Map the positions of straight quotes inside ``« »`` pairs to curly quotes.

    Each active ``"`` belongs to the innermost open ``«``; a pair that closes with
    an even number of quotes gets ``“``/``”`` alternately (Req 5.2).
    """
    stack: list[list[int]] = []
    result: dict[int, str] = {}
    for i, (char, meta) in enumerate(zip(text.text, text.meta, strict=True)):
        if meta.lang != text.active:
            continue
        if char == "«":
            stack.append([])
        elif char == "»" and stack:
            enclosed = stack.pop()
            if len(enclosed) % 2 == 0:
                for k, pos in enumerate(enclosed):
                    result[pos] = "\u201c" if k % 2 == 0 else "\u201d"
        elif char == '"' and stack:
            stack[-1].append(i)
    return result


def _alternate(first: str, second: str) -> Callable[[re.Match[str]], str]:
    """Return a replacement callable yielding ``first``, ``second``, ``first``, ..."""
    count = 0

    def repl(_m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return first if count % 2 == 1 else second

    return repl


def _incise_numbering() -> Callable[[re.Match[str]], str]:
    """Return the replacement callable for :data:`_INCISE`, numbering from 1.

    Odd dashes open and even ones close, except that a dash followed (after an
    optional Space_Run) by punctuation or the end of the text closes, with nothing
    between the dash and what follows (Req 6.4, 6.5).
    """
    count = 0

    def repl(m: re.Match[str]) -> str:
        nonlocal count
        count += 1
        if _CLOSING_FOLLOW.match(m.string, m.end()):
            return "\u00a0\u2013"
        return "\u00a0\u2013 " if count % 2 == 0 else " \u2013\u00a0"

    return repl


def _abbreviation(m: re.Match[str]) -> str:
    """Drop the period of ``Mme.``/``Mlle.``/``Mgr.``/``Dr.`` before a capital."""
    return m.group(1) if m.group(2).isupper() else m.group()


def _colon(m: re.Match[str]) -> str:
    """Insert an NBSP before ``:`` unless it sits between two digits (Req 4.5)."""
    s, start, end = m.string, m.start(), m.end()
    if start > 0 and s[start - 1].isdecimal() and end < len(s) and s[end].isdecimal():
        return m.group()
    return "\u00a0:"


def typogrify(
    text: TrackedText,
    *,
    quotes: bool = True,
    elements: bool = True,
    paragraph: bool = False,
) -> bool:
    """Apply the French rules to ``text`` in place.

    Args:
        text: The Block_Text, with ``active`` set to the French registry key.
        quotes: Convert straight double quotes and apostrophes (False for
            ``--no-quotes``, Req 5.5).
        elements: Apply the rules that insert ``sup`` elements (Req 7.1 to 7.4).
        paragraph: The text is the Block_Text of a ``p`` element, so dialogue
            dashes at Paragraph_Starts are normalized (Req 6.1).

    Returns:
        True when the straight double quotes are odd and were left unchanged
        (Req 5.3).
    """
    text.sub(_ETC, "etc.")  # 1
    text.sub(_ELLIPSIS, "…")  # 2
    odd = False
    if quotes:
        odd = text.count('"') % 2 == 1  # 3
        if not odd:
            inner = _inner_quotes(text)  # 4
            text.sub(_DQUOTE, lambda m: inner.get(m.start(), m.group()))
            text.sub(_AFTER_INNER_OPEN, "")
            text.sub(_BEFORE_INNER_CLOSE, "")
            text.sub(_DQUOTE, _alternate("«", "»"))  # 5
        text.sub(_APOSTROPHE, "\u2019")  # 6
    if paragraph:
        text.sub(_DIALOGUE, "\\1\u2014\u00a0")  # 7
    text.sub(_INCISE, _incise_numbering())  # 8
    if elements:
        text.sub(_ORD_RE, "\\1\x02re\x03", one_node=True)  # 9
        text.sub(_ORD_ER, "\\1\x02er\x03", one_node=True)
        text.sub(_ORD_IER, "I\x02er\x03", one_node=True)  # 10
        text.sub(_ORD_E, "\\1\x02e\x03", one_node=True)  # 11
        text.sub(_NUMERO, "\\1\x02o\x03\u00a0", one_node=True)  # 12
    text.sub(_MR, "M.")  # 13
    text.sub(_ABBR, _abbreviation)  # 14
    text.sub(_EX_AEQUO, lambda m: m.group(1) + _ligate(m.group(2)))  # 15
    text.sub(_WORD, _ligate_word)
    text.sub(_BANG_GAP, "")  # 16
    text.sub(_SPACE_HIGH, "\u202f")  # 17
    text.sub(_HIGH, "\u202f\\1")  # 18
    text.sub(_SPACE_COLON, "\u00a0")  # 19
    text.sub(_COLON, _colon)
    text.sub(_OPEN_GUILLEMET, "«\u202f")  # 20
    text.sub(_CLOSE_GUILLEMET, "\u202f»")  # 21
    text.sub(_BEFORE_COMMA, "")  # 22
    text.sub(_BEFORE_ELLIPSIS, "")  # 23
    return odd
