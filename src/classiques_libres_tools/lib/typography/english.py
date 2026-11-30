# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""English typography rules, adapted from Standard Ebooks ``typogrify()``."""

import re

_OPEN_DOUBLE = re.compile(r'(^|[\s(\[])"')
_OPEN_SINGLE = re.compile(r"(^|[\s(\[])'")
_DASH = re.compile(r"--|(?<=\w) - (?=\w)")
_ELLIPSIS = re.compile(r"\.\.\.| \. \. \. ")
_BEFORE_AMP = re.compile(r" &")


def apply(text: str) -> str:
    """Apply English typography rules to text (idempotent)."""
    # Opening quotes first: any remaining straight quote is then a closing one.
    text = _OPEN_DOUBLE.sub("\\1\u201c", text).replace('"', "\u201d")
    text = _OPEN_SINGLE.sub("\\1\u2018", text).replace("'", "\u2019")
    text = _DASH.sub("\u2014", text)
    text = _ELLIPSIS.sub("\u2026", text)
    return _BEFORE_AMP.sub("\u00a0&", text)
