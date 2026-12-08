# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property test for `lib.language_tag` against the formal grammar."""

import string

from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.language_tag import is_valid_language_tag

_LETTERS = string.ascii_letters
_ALLOWED = _LETTERS + string.digits + "-"


def _join_tag(primary: str, rest: str) -> str:
    return primary + rest


# Mix of arbitrary text, near-valid ASCII text and well-shaped tags.
_tags = st.one_of(
    st.text(max_size=40),
    st.text(alphabet=_ALLOWED + " _é", max_size=40),
    st.text(alphabet=_ALLOWED, min_size=0, max_size=40),
    st.builds(
        _join_tag,
        st.text(alphabet=_LETTERS, min_size=1, max_size=4),
        st.text(alphabet=_ALLOWED, max_size=36),
    ),
)


def _oracle(s: str) -> bool:
    """Independent statement of the grammar from the design document."""
    if not 2 <= len(s) <= 35 or any(c not in _ALLOWED for c in s):
        return False
    primary = s.split("-", 1)[0]
    return 2 <= len(primary) <= 3 and all(c in _LETTERS for c in primary)


# Feature: create-draft-command, Property 5: Language tag validity matches grammar
# **Validates: Requirements 1.3, 2.1, 2.2, 2.3**
@settings(max_examples=500)
@given(_tags)
def test_language_tag_validity_matches_grammar(tag: str) -> None:
    """is_valid_language_tag(s) holds iff s satisfies the documented grammar."""
    assert is_valid_language_tag(tag) == _oracle(tag)


def test_language_tag_examples() -> None:
    """Spot-check known valid and invalid tags."""
    assert all(is_valid_language_tag(t) for t in ("fr", "en-US", "fra", "zh-Hant-TW"))
    assert not any(
        is_valid_language_tag(t)
        for t in ("", "f", "frfr", "1fr", "fr_CA", "-fr", "fr\n", "é")
    )
