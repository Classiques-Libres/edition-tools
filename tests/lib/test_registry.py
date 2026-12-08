# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the typography registry and the no cross-application property."""

import logging
import re
from types import ModuleType

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.typography import english, french
from edition_tools.lib.typography.registry import (
    apply_typography,
    rule_key,
    rules_for,
)
from edition_tools.lib.typography.tracked import TrackedText

SAMPLE = 'Il dit : "oui" ... et "non" !'

# Text rich in the characters both rule sets care about, with no curly quotes
# or nbsp in the input so any such character in the output was introduced.
_text = st.text(
    alphabet=st.sampled_from([*"ab Z\"':;!?.-&()\n", "é", "—"]),
    max_size=200,
)


def _run(module: ModuleType, key: str, text: str) -> str:
    """Apply ``module.typogrify`` directly to a one-node tracked text."""
    tracked = TrackedText.from_string(text, key)
    module.typogrify(tracked, elements=False, paragraph=False)
    return tracked.text


# Feature: create-draft-command, Property 24: Typography rules never cross-apply
@settings(max_examples=100)
@given(text=_text)
def test_rules_never_cross_apply(text: str) -> None:
    """French adds no curly quotes; English adds no nbsp before high punctuation.

    **Validates: Requirements 2.5, 2.6, 2.8, 8.6**
    """
    assert not set(apply_typography("fr", text)) & {"\u201c", "\u201d"}
    assert not re.search("\u00a0[:;!?]", apply_typography("en", text))


@pytest.mark.parametrize("tag", ["fr", "FR", "Fr-CA", "fr-ca"])
def test_french_dispatch(tag: str) -> None:
    """Tags with primary subtag fr (any case, with region) use French rules."""
    assert apply_typography(tag, SAMPLE) == _run(french, "fr", SAMPLE)


@pytest.mark.parametrize("tag", ["en", "EN", "en-US", "en-gb"])
def test_english_dispatch(tag: str) -> None:
    """Tags with primary subtag en (any case, with region) use English rules."""
    assert apply_typography(tag, SAMPLE) == _run(english, "en", SAMPLE)


@pytest.mark.parametrize(
    ("tag", "key"),
    [
        ("fr", "fr"),
        ("FR", "fr"),
        ("fr-FR", "fr"),
        ("fr-CA", "fr"),
        ("FR-ca", "fr"),
        ("en", "en"),
        ("EN-us", "en"),
        ("en-GB", "en"),
        (" en-GB\n", "en"),
        ("de", None),
        ("", None),
        ("  ", None),
        (" \t", None),
        (None, None),
    ],
)
def test_rule_key(tag: str | None, key: str | None) -> None:
    """rule_key strips XML_Whitespace and maps blank/unregistered tags to None.

    Requirements 3.1, 3.2.
    """
    assert rule_key(tag) == key


def test_rules_for() -> None:
    """rules_for returns the registered Rule_Set functions."""
    assert rules_for("fr") is french.typogrify
    assert rules_for("en") is english.typogrify


def test_unknown_language_unchanged_and_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unregistered language returns the text as-is and logs at info level."""
    with caplog.at_level(logging.INFO):
        assert apply_typography("xx", SAMPLE) == SAMPLE
    assert any(
        r.levelno == logging.INFO and "xx" in r.getMessage() for r in caplog.records
    )
