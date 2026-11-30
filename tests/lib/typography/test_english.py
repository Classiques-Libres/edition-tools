# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Example tests for the English Rule_Set (Requirements 5.5, 8.4, 13.2)."""

import pytest

from classiques_libres_tools.lib.typography import english
from classiques_libres_tools.lib.typography.tracked import TrackedText

NB = "\u00a0"

# Sample string of the former english.apply test.
SAMPLE = 'He said "it\'s me -- Tom & Ann"... Quoi? Oui: non; \'x\' "a" !'


def _run(source: str, **kwargs: bool) -> tuple[str, bool]:
    """Apply the English rules to one English node; return the text and ``odd``."""
    text = TrackedText.from_string(source, "en")
    odd = english.typogrify(text, **kwargs)
    return text.text, odd


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            SAMPLE,
            (
                f"He said \u201cit\u2019s me \u2014 Tom{NB}& Ann\u201d\u2026 "
                "Quoi? Oui: non; \u2018x\u2019 \u201ca\u201d !"
            ),
        ),
        ('"a"', "\u201ca\u201d"),
        ("('a')", "(\u2018a\u2019)"),
        ("don't", "don\u2019t"),
        ("a--b", "a\u2014b"),
        ("a - b", "a\u2014b"),
        ("- b", "- b"),
        ("wait...", "wait\u2026"),
        ("wait . . . ", "wait\u2026"),
        ("Tom & Ann", f"Tom{NB}& Ann"),
        ("Quoi? Oui: non;", "Quoi? Oui: non;"),
    ],
)
def test_english_rules(source: str, expected: str) -> None:
    """Each English rule gives the former ``english.apply`` output."""
    assert _run(source) == (expected, False)


def test_no_quotes_keeps_straight_quotes() -> None:
    """With ``quotes=False`` quotes stay straight; other rules still apply."""
    assert _run(SAMPLE, quotes=False) == (
        f'He said "it\'s me \u2014 Tom{NB}& Ann"\u2026 Quoi? Oui: non; \'x\' "a" !',
        False,
    )


def test_idempotent_on_sample() -> None:
    """Running the rules on their own output changes nothing."""
    once, _ = _run(SAMPLE)
    assert _run(once) == (once, False)
