# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property and unit tests for ``edition_tools.lib.html_cleaner``."""

import html
import re

from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.html_cleaner import (
    clean_wikibooks_html,
    plain_text_to_xhtml_paragraphs,
)

_PARAGRAPH = st.text(
    alphabet=st.sampled_from("abcXYZ019 &<>\"'éà.,;!?"), min_size=1, max_size=30
).filter(lambda p: p == p.strip())
_SEPARATOR = st.sampled_from(["\n\n", "\n \n", "\n\n\n", "\n\t\n\n"])

_NOISE = {
    "edit": '<span class="mw-editsection">[edit] NOISE{i}</span>',
    "navbox": '<div class="navbox">NOISE{i}</div>',
    "toc": '<div class="toc"><ul><li>NOISE{i}</li></ul></div>',
    "script": "<script>var NOISE{i} = 1;</script>",
}


@settings(max_examples=100)
@given(paragraphs=st.lists(_PARAGRAPH, max_size=50), data=st.data())
def test_plain_text_paragraph_count_and_content(
    paragraphs: list[str], data: st.DataObject
):
    """Property 18: N paragraphs give N ordered ``<p>`` with the same text."""
    # Feature: create-draft-command, Property 18: Plain-text fallback preserves paragraph count and content  # noqa: E501
    # Validates: Requirements 4.5
    seps = [data.draw(_SEPARATOR) for _ in paragraphs]
    text = "".join(p + s for p, s in zip(paragraphs, seps, strict=True))
    out = plain_text_to_xhtml_paragraphs(text)
    found = [html.unescape(m) for m in re.findall(r"<p>(.*?)</p>", out, re.DOTALL)]
    assert found == paragraphs


@settings(max_examples=100)
@given(
    items=st.lists(
        st.one_of(st.just("real"), st.sampled_from(sorted(_NOISE))),
        max_size=30,
    )
)
def test_noise_removed_real_content_kept(items: list[str]):
    """Property 19: noise elements vanish, real paragraphs survive."""
    # Feature: create-draft-command, Property 19: Noise elements are removed, real content is kept  # noqa: E501
    # Validates: Requirements 5.2
    parts: list[str] = []
    reals: list[str] = []
    for i, kind in enumerate(items):
        if kind == "real":
            parts.append(f"<p>REAL{i}x</p>")
            reals.append(f"REAL{i}x")
        else:
            parts.append(_NOISE[kind].format(i=i))
    out = clean_wikibooks_html("<div>" + "".join(parts) + "</div>")
    assert "NOISE" not in out
    assert "<script" not in out
    assert all(marker in out for marker in reals)


def test_empty_after_cleaning_is_detectable():
    """A page holding only noise cleans to an empty string the caller can test."""
    # Validates: Requirements 5.7
    noisy = "".join(v.format(i=0) for v in _NOISE.values())
    assert clean_wikibooks_html(noisy).strip() == ""
    assert clean_wikibooks_html("   ").strip() == ""
