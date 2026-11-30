# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the typography rules."""

import pytest

from classiques_libres_tools.lib.typography import english, french
from classiques_libres_tools.lib.typography.registry import apply_typography

SAMPLE = 'He said "it\'s me -- Tom & Ann"... Quoi? Oui: non; \'x\' "a" !'


@pytest.mark.parametrize("module", [english, french])
def test_idempotent(module):
    """Applying the rules twice equals applying them once."""
    once = module.apply(SAMPLE)
    assert module.apply(once) == once


def test_no_cross_application():
    """French emits no curly double quotes; English no nbsp before high punctuation."""
    fr = french.apply(SAMPLE)
    assert "\u201c" not in fr
    assert "\u00ab\u00a0a\u00a0\u00bb" in fr
    assert "Quoi\u00a0?" in fr
    en = english.apply(SAMPLE)
    assert "\u00a0?" not in en
    assert "\u00a0:" not in en
    assert "\u201cit\u2019s me \u2014 Tom\u00a0& Ann\u201d\u2026" in en


def test_registry_dispatch_and_fallback():
    """Dispatch on primary subtag; unknown languages leave text unchanged."""
    assert apply_typography("fr-CA", "a ?") == french.apply("a ?")
    assert apply_typography("EN-us", '"a"') == "\u201ca\u201d"
    assert apply_typography("de", '"a" ?') == '"a" ?'
