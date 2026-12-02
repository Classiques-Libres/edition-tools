# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Unit tests for classiques_libres_tools.lib.typography.tracked."""

import re

import pytest

from classiques_libres_tools.lib.typography.tracked import (
    BR_SENTINEL,
    PROTECTED_SENTINEL,
    SUP_CLOSE,
    SUP_OPEN,
    Meta,
    TrackedText,
)


def _fr(*parts: str) -> TrackedText:
    """Build a French tracked text with one owner per part, active ``fr``."""
    text = TrackedText.from_parts([(p, i, "fr") for i, p in enumerate(parts)])
    text.active = "fr"
    return text


def _owners(text: TrackedText) -> list[int]:
    """Return the owner of each character."""
    return [m.owner for m in text.meta]


def _non_decreasing(text: TrackedText) -> bool:
    """Return True when owners of non-sentinel characters never decrease."""
    owners = [m.owner for m in text.meta if m.owner >= 0]
    return owners == sorted(owners)


def test_init_rejects_length_mismatch():
    """Text and metadata must have the same length."""
    with pytest.raises(ValueError):
        TrackedText("ab", [Meta(0, "fr", False)])


def test_insertion_joins_first_kept_suffix_owner():
    """``<i>texte</i>;``: the NNBSP before ``;`` goes to the tail (Req 3.7)."""
    text = _fr("texte", ";")
    text.sub(re.compile(r"(?<=e)([;!?])"), "\u202f\\1")
    assert text.text == "texte\u202f;"
    assert _owners(text) == [0] * 5 + [1, 1]
    assert _non_decreasing(text)


def test_insertion_after_prefix_joins_prefix_owner():
    """``«<i>texte</i>``: the NNBSP after ``«`` joins the node of ``«``."""
    text = _fr("«", "texte")
    text.sub(re.compile(r"«"), "«\u202f")
    assert text.text == "«\u202ftexte"
    assert _owners(text) == [0, 0] + [1] * 5


def test_replacement_goes_to_first_replaced_owner():
    """A Space_Run across two nodes becomes one NNBSP in the first node (Req 3.8)."""
    text = _fr("texte ", " ;")
    text.sub(re.compile(r"[ ]+(?=;)"), "\u202f")
    assert text.text == "texte\u202f;"
    assert _owners(text) == [0] * 6 + [1]
    assert _non_decreasing(text)


def test_new_characters_take_active_language():
    """Inserted characters carry the active language and no sup flag."""
    text = _fr("a;")
    text.sub(re.compile(r";"), "\u202f;")
    assert text.meta[1] == Meta(0, "fr", False)


@pytest.mark.parametrize("sentinel", [PROTECTED_SENTINEL, BR_SENTINEL])
def test_match_across_sentinel_is_skipped(sentinel):
    """A match containing a sentinel is not applied (Req 3.9)."""
    text = TrackedText.from_parts(
        [('a"', 0, "fr"), (sentinel, -1, None), ('"b', 1, "fr")]
    )
    text.active = "fr"
    text.sub(re.compile(rf'"{sentinel}"'), "x")
    assert text.text == f'a"{sentinel}"b'


def test_lookaround_may_see_sentinel():
    """Lookarounds see sentinels; only the matched characters are checked."""
    text = TrackedText.from_parts([(PROTECTED_SENTINEL, -1, None), (";", 0, "fr")])
    text.active = "fr"
    text.sub(re.compile(r"(?<=[^ ])([;])"), "\u202f\\1")
    assert text.text == PROTECTED_SENTINEL + "\u202f;"


@pytest.mark.parametrize(
    "url", ["http://a.b/c?x", "www.exemple.fr?", "nom@exemple.fr?"]
)
def test_url_token_is_never_edited(url):
    """Every character of a URL_Token has no language, so no rule edits it (Req 3.4)."""
    text = TrackedText.from_string(f"voir {url}", "fr")
    assert all(m.lang is None for m in text.meta[5:])
    text.sub(re.compile(r"\?"), "!")
    assert text.text == f"voir {url}"


def test_match_across_languages_is_skipped():
    """A match spanning a foreign-language node is not applied."""
    text = TrackedText.from_parts([("a ", 0, "fr"), (";", 1, "en")])
    text.active = "fr"
    text.sub(re.compile(r" ;"), "\u202f;")
    assert text.text == "a ;"


def test_only_active_language_is_edited():
    """With another active language, characters of ``fr`` are left alone."""
    text = TrackedText.from_parts([("a;", 0, "fr"), ("b;", 1, "en")])
    text.active = "en"
    text.sub(re.compile(r";"), "!")
    assert text.text == "a;b!"


def test_no_active_language_does_nothing():
    """Without an active language, sub is a no-op."""
    text = TrackedText.from_parts([("a;", 0, "fr")])
    text.sub(re.compile(r";"), "!")
    assert text.text == "a;"


def test_one_node_skips_multi_owner_match():
    """``<i>1</i>er`` is not turned into an ordinal (Req 7.8)."""
    text = _fr("1", "er")
    text.sub(re.compile(r"(\d+)er"), f"\\1{SUP_OPEN}er{SUP_CLOSE}", one_node=True)
    assert text.text == "1er"
    assert not any(m.sup for m in text.meta)


def test_sup_markers_set_flag_and_are_stripped():
    """Sup markers mark the enclosed characters and are not stored."""
    text = TrackedText.from_string("le 1er jour", "fr")
    text.sub(re.compile(r"(\d+)er"), f"\\1{SUP_OPEN}er{SUP_CLOSE}", one_node=True)
    assert text.text == "le 1er jour"
    assert [m.sup for m in text.meta] == [False] * 4 + [True, True] + [False] * 5
    assert SUP_OPEN not in text.text
    assert SUP_CLOSE not in text.text


def test_callable_replacement_and_unchanged_match():
    """A callable returning the match leaves the text and metadata unchanged."""
    text = _fr("ab")
    before = list(text.meta)
    text.sub(re.compile(r"\w"), lambda m: m.group())
    assert text.text == "ab"
    assert text.meta == before


def test_empty_match_is_skipped():
    """Zero-width matches are never applied."""
    text = _fr("ab")
    text.sub(re.compile(r"(?=b)"), "x")
    assert text.text == "ab"


def test_count_only_active_language():
    """``count`` ignores characters of other languages."""
    text = TrackedText.from_parts([('"a"', 0, "fr"), ('"', 1, "en")])
    text.active = "fr"
    assert text.count('"') == 2


def test_owner_order_stays_non_decreasing():
    """Several edits over several nodes keep owners in document order."""
    text = _fr("« a", " b ", "; c", " »")
    text.sub(re.compile(r"[ ]+(?=[;»])"), "\u202f")
    text.sub(re.compile(r"«[ ]*"), "«\u202f")
    assert text.text == "«\u202fa b\u202f; c\u202f»"
    assert _non_decreasing(text)
    assert len(text.text) == len(text.meta)


@pytest.mark.parametrize("space", ["\u00a0", "\u202f"])
def test_url_token_after_no_break_space(space):
    """A URL right after a NBSP/NNBSP (``—\u00a0http://...``) is still a URL_Token.

    Regression: tokens split on XML whitespace only, so a second typogrify pass
    over ``—\u00a0http://a.b/c`` inserted a NBSP before ``:`` (Req 3.4, 9.1).
    """
    text = TrackedText.from_string(f"\u2014{space}http://a.b/c", "fr")
    assert [m.lang for m in text.meta[:2]] == ["fr", "fr"]
    assert all(m.lang is None for m in text.meta[2:])
    text.sub(re.compile(r":"), "\u00a0:")
    assert text.text == f"\u2014{space}http://a.b/c"
