# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the typography rules in string mode (``apply_typography``)."""

import pytest

from classiques_libres_tools.lib.typography.registry import apply_typography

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
