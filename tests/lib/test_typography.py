# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the typography registry and the rules in string mode."""

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from classiques_libres_tools.lib.typography import english, french
from classiques_libres_tools.lib.typography.registry import (
    apply_typography,
    rules_for,
    subtitle_separator,
    title_case,
)

SAMPLE = 'He said "it\'s me -- Tom & Ann"... Quoi? Oui: non; \'x\' "a" !'


@pytest.mark.parametrize("tag", ["en", "fr"])
def test_idempotent(tag: str) -> None:
    """Applying the rules twice equals applying them once."""
    once = apply_typography(tag, SAMPLE)
    assert apply_typography(tag, once) == once


def test_french_space_widths() -> None:
    """French: NNBSP before ``; ! ?`` and inside guillemets, NBSP before ``:``."""
    fr = apply_typography("fr", SAMPLE)
    assert "\u201c" not in fr
    assert "\u00ab\u202fa\u202f\u00bb" in fr
    assert "\u00ab\u202fit\u2019s" in fr
    assert "Quoi\u202f?" in fr
    assert "Oui\u00a0:" in fr
    assert "non\u202f;" in fr
    assert fr.endswith("\u202f!")
    assert "\u00a0?" not in fr
    assert "\u00a0;" not in fr


def test_english_output() -> None:
    """English: curly quotes, em dash, ellipsis, NBSP before ``&`` only."""
    en = apply_typography("en", SAMPLE)
    assert "\u00a0?" not in en
    assert "\u00a0:" not in en
    assert "\u201cit\u2019s me \u2014 Tom\u00a0& Ann\u201d\u2026" in en


def test_unknown_language_unchanged() -> None:
    """Unregistered languages leave text unchanged."""
    assert apply_typography("de", '"a" ?') == '"a" ?'


@pytest.mark.parametrize(
    ("subtag", "separator", "case"),
    [
        ("fr", "\u00a0: ", False),
        ("en", ": ", True),
        ("de", ": ", False),
        ("", ": ", False),
        (" fr", ": ", False),
        ("FR", ": ", False),
        ("EN", ": ", False),
    ],
)
def test_language_rules(subtag: str, separator: str, case: bool) -> None:
    """Separator and title case come from the module registered for the subtag."""
    assert subtitle_separator(subtag) == separator
    assert title_case(subtag) is case


def test_rules_for_returns_module_typogrify() -> None:
    """``rules_for`` still returns each language's ``typogrify`` function."""
    assert rules_for("fr") is french.typogrify
    assert rules_for("en") is english.typogrify


# Feature: code-quality-refactor, Property 2: Language rules come from the
# typography registry
@settings(max_examples=200)
@given(
    st.sampled_from(["fr", "en", "de", "", " fr", "FR", "fr-CA", "en-GB"]) | st.text()
)
def test_registry_matches_former_rules(subtag: str) -> None:
    """The registry agrees with F's ``lang == "fr"`` / ``lang == "en"`` rules.

    **Validates: Requirements 2.11, 2.12, 3.9**
    """
    assert subtitle_separator(subtag) == ("\u00a0: " if subtag == "fr" else ": ")
    assert title_case(subtag) == (subtag == "en")
