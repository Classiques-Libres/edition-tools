# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for classiques_libres_tools.lib.slug."""

import re

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from classiques_libres_tools.lib.slug import author_slug, slugify

SLUG_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")

# Characters that never fold to a-z or 0-9.
_UNSLUGGABLE = st.characters(
    whitelist_categories=("Zs", "Pd", "Ps", "Pe", "Po", "Cc"),
    max_codepoint=0x7F,
) | st.sampled_from(
    ["\u2014", "\u2013", "\u00ab", "\u00bb", "\u2026", "\uff0c", "日", "本", "語"]
)

_text = st.text(max_size=500)


@st.composite
def sluggable(draw: st.DrawFn) -> str:
    """Build a string of up to ~1000 chars guaranteed to contain a sluggable char."""
    return draw(_text) + draw(st.sampled_from("aZ09éÀ")) + draw(_text)


# Feature: create-draft-command, Property 1: Slug shape
@settings(max_examples=200)
@given(sluggable())
def test_slug_shape(name: str) -> None:
    """Slugs match the strict hyphen-joined alphanumeric shape."""
    assert SLUG_RE.fullmatch(slugify(name))


# Feature: create-draft-command, Property 2: Unsluggable names are rejected
@settings(max_examples=200)
@given(st.text(_UNSLUGGABLE, max_size=1000))
def test_unsluggable_rejected(name: str) -> None:
    """Names with nothing foldable to a-z0-9 raise ValueError."""
    with pytest.raises(ValueError, match="slug"):
        slugify(name)


# Feature: create-draft-command, Property 3: Slugging is idempotent
@settings(max_examples=200)
@given(sluggable())
def test_slugify_idempotent(name: str) -> None:
    """Slugifying a slug returns it unchanged."""
    once = slugify(name)
    assert slugify(once) == once


# Feature: create-draft-command, Property 4: Author slug is an ordered join
# of per-author slugs
@settings(max_examples=200)
@given(st.lists(sluggable(), min_size=1, max_size=10))
def test_author_slug_ordered_join(authors: list[str]) -> None:
    """author_slug joins per-author slugs with '-' in the given order."""
    assert author_slug(authors) == "-".join(slugify(a) for a in authors)
