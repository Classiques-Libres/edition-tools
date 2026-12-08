# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for edition_tools.lib.natural_order."""

import random

from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.natural_order import natural_key

_TEXT_RUN = st.text(alphabet="abcXYZ-_. é", min_size=1, max_size=4)
# No leading zeros, so distinct digit runs never compare equal as integers.
_DIGIT_RUN = st.integers(min_value=0, max_value=10**6).map(str)


@st.composite
def _alternating(draw: st.DrawFn) -> str:
    """Build a string of alternating non-digit and digit runs."""
    runs = draw(st.integers(min_value=0, max_value=6))
    digit_first = draw(st.booleans())
    parts = [
        draw(_DIGIT_RUN if (i % 2 == 0) == digit_first else _TEXT_RUN)
        for i in range(runs)
    ]
    return "".join(parts)


# Feature: build-commands, Property 8: Natural_Order total ordering
@given(
    items=st.lists(_alternating(), max_size=12),
    seed=st.randoms(use_true_random=False),
)
@settings(max_examples=100)
def test_sort_is_order_independent_and_idempotent(
    items: list[str], seed: random.Random
):
    """Sorting by natural_key ignores input order and is idempotent."""
    shuffled = list(items)
    seed.shuffle(shuffled)
    once = sorted(items, key=natural_key)
    assert sorted(shuffled, key=natural_key) == once
    assert sorted(once, key=natural_key) == once


# Feature: build-commands, Property 8: Natural_Order total ordering
@given(
    prefix=st.one_of(st.just(""), _TEXT_RUN),
    suffix=st.one_of(st.just(""), _TEXT_RUN),
    pair=st.tuples(
        st.integers(min_value=0, max_value=10**6),
        st.integers(min_value=0, max_value=10**6),
    ).filter(lambda p: p[0] < p[1]),
)
@settings(max_examples=100)
def test_numeric_run_compares_by_value(prefix: str, suffix: str, pair: tuple[int, int]):
    """Strings differing only in a numeric run order by that run's value."""
    low, high = pair
    assert natural_key(f"{prefix}{low}{suffix}") < natural_key(
        f"{prefix}{high}{suffix}"
    )
