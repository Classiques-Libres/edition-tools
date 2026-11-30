# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""French typography rules (guillemets, non-breaking spaces, ellipsis)."""

import re

_GUILLEMETS = re.compile(r'"\s*([^"]*?)\s*"')
_HIGH_PUNCT = re.compile(r"(?<=[^\s\u00a0:;!?])([:;!?])")
_DASH = re.compile(r"--|(?<=\w) - (?=\w)")
_ELLIPSIS = re.compile(r"\.\.\.")
_APOSTROPHE = re.compile(r"(?<=\w)'(?=\w)")


def apply(text: str) -> str:
    """Apply French typography rules to text (idempotent)."""
    text = _GUILLEMETS.sub("\u00ab\u00a0\\1\u00a0\u00bb", text)
    text = _HIGH_PUNCT.sub("\u00a0\\1", text)
    text = _DASH.sub("\u2014", text)
    text = _ELLIPSIS.sub("\u2026", text)
    return _APOSTROPHE.sub("\u2019", text)
