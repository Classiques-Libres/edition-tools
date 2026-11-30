# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for the typography rules."""

from hypothesis import given, settings
from hypothesis import strategies as st

from classiques_libres_tools.lib.typography.registry import apply_typography

# Plain Unicode text, plus text biased toward characters the rules rewrite.
_SPECIAL = "\"'`-.:;!?«»“”\u2018\u2019…&< >\u00a0\u202f\n\t abcé"
_TEXT = st.one_of(
    st.text(max_size=2000),
    st.text(alphabet=_SPECIAL, max_size=2000),
)


# Feature: create-draft-command, Property 23: Typography rules are idempotent
# **Validates: Requirements 8.5**
@settings(max_examples=200, deadline=None)
@given(text=_TEXT)
def test_typography_rules_are_idempotent(text):
    """Applying the French or English rules twice equals applying them once."""
    for tag in ("fr", "en"):
        once = apply_typography(tag, text)
        assert apply_typography(tag, once) == once
