# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""English typography rules, adapted from Standard Ebooks ``typogrify()``."""

import re

from classiques_libres_tools.lib.typography.tracked import TrackedText
from classiques_libres_tools.lib.xhtml import XML_WS

SUBTITLE_SEPARATOR = ": "
"""Separator between a title and its subtitle (build-title, build-toc)."""
TITLE_CASE = True
"""Token-derived titles capitalize every word (build-title)."""

# Lookbehind, not a group: the preceding character may belong to another language.
_OPEN_DOUBLE = re.compile(r'(?:^|(?<=[\s(\[]))"')
_OPEN_SINGLE = re.compile(r"(?:^|(?<=[\s(\[]))'")
_DOUBLE = re.compile('"')
_SINGLE = re.compile("'")
# Runs of spaces around the hyphen: the formatter collapses them between passes.
_DASH = re.compile(rf"--|(?<=\w){XML_WS.pattern}-{XML_WS.pattern}(?=\w)")
_ELLIPSIS = re.compile(r"\.\.\.| \. \. \. ")
_BEFORE_AMP = re.compile(r" &")


def typogrify(
    text: TrackedText,
    *,
    quotes: bool = True,
    elements: bool = True,
    paragraph: bool = False,
) -> bool:
    """Apply the English rules to ``text`` in place (idempotent).

    Args:
        text: The tracked text; only characters in the active language change.
        quotes: When False, straight quotes are left as they are.
        elements: Unused (no English rule inserts elements).
        paragraph: Unused (no English rule depends on the Paragraph_Start).

    Returns:
        Always False: the English rules never report unbalanced quotes.
    """
    if quotes:
        # Opening quotes first: any remaining straight quote is then a closing one.
        text.sub(_OPEN_DOUBLE, "\u201c")
        text.sub(_DOUBLE, "\u201d")
        text.sub(_OPEN_SINGLE, "\u2018")
        text.sub(_SINGLE, "\u2019")
    text.sub(_DASH, "\u2014")
    text.sub(_ELLIPSIS, "\u2026")
    text.sub(_BEFORE_AMP, "\u00a0&")
    return False
