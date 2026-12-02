# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for the French and English Rule_Sets."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from classiques_libres_tools.lib.typography import english, french
from classiques_libres_tools.lib.typography.registry import apply_typography
from classiques_libres_tools.lib.typography.tracked import TrackedText

# Letters chosen so that no rule rewrites letters (no "oe"/"ae" ligature, no "Mr",
# no "etc", no ordinal suffix): any letter change would blur "position relative
# to letters".
LETTERS = "bcdilnrstuyéàçBLT"
QUOTES = "\"'"
OTHERS = " \u00a0.,;:!?-«»()…"

text_strategy = st.text(alphabet=LETTERS + QUOTES + OTHERS, max_size=60)

RULE_SETS = {"fr": french.typogrify, "en": english.typogrify}


def _skeleton(text: str) -> str:
    """Keep only letters and straight quotes, so quote positions are comparable."""
    return "".join(c for c in text if c in LETTERS or c in QUOTES)


# Feature: typogrify-command, Property 6: No-quotes mode keeps quotes
@pytest.mark.parametrize("lang", ["fr", "en"])
@settings(max_examples=100)
@given(source=text_strategy)
def test_no_quotes_mode_keeps_quotes(lang: str, source: str) -> None:
    """With ``quotes=False`` straight quotes stay put and no guillemet appears.

    **Validates: Requirements 5.5**
    """
    text = TrackedText.from_string(source, lang)
    RULE_SETS[lang](text, quotes=False, paragraph=True)
    assert _skeleton(text.text) == _skeleton(source)
    for guillemet in "«»":
        assert text.text.count(guillemet) <= source.count(guillemet)


# Former ``english.apply`` (git HEAD before the TrackedText rewrite), kept as the
# reference for Property 7.
_OLD_OPEN_DOUBLE = re.compile(r'(^|[\s(\[])"')
_OLD_OPEN_SINGLE = re.compile(r"(^|[\s(\[])'")
# Deliberate change since: whitespace runs around the hyphen, because `clean`'s
# formatter collapses them and a second pass would then see " - " (idempotence).
_OLD_DASH = re.compile(r"--|(?<=\w)[ \t\r\n]+-[ \t\r\n]+(?=\w)")
_OLD_ELLIPSIS = re.compile(r"\.\.\.| \. \. \. ")
_OLD_BEFORE_AMP = re.compile(r" &")


def _former_english_apply(text: str) -> str:
    """Apply the former English rules to a plain string."""
    text = _OLD_OPEN_DOUBLE.sub("\\1\u201c", text).replace('"', "\u201d")
    text = _OLD_OPEN_SINGLE.sub("\\1\u2018", text).replace("'", "\u2019")
    text = _OLD_DASH.sub("\u2014", text)
    text = _OLD_ELLIPSIS.sub("\u2026", text)
    return _OLD_BEFORE_AMP.sub("\u00a0&", text)


# No "@", "/" or "w": no token can take a URL shape ("://", "www.", "x@y").
english_strategy = st.text(
    alphabet="abcdeHTé0" + QUOTES + " \u00a0\t\n.,;:!?-&()[]…\u201c\u2019",
    max_size=80,
)


# Feature: typogrify-command, Property 7: English rules match the former implementation
@settings(max_examples=100)
@given(source=english_strategy)
def test_english_matches_former_implementation(source: str) -> None:
    """``apply_typography("en", text)`` equals the former ``english.apply(text)``.

    **Validates: Requirements 8.4, 12.1**
    """
    assert apply_typography("en", source) == _former_english_apply(source)
