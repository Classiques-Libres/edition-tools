# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Library error messages routed through i18n keep their English text."""

import json
import string
from importlib.resources import files
from typing import cast

import pytest

from edition_tools.lib import http_client
from edition_tools.lib.errors import UnsupportedSourceError

URL = "https://example.org/x"
PATH = "/tmp/p"
REASON = "boom"

# (namespace, key, sample arguments, old literal for those arguments)
MESSAGES: list[tuple[str, str, dict[str, str], str]] = [
    ("create-draft", "error.unsupported-scheme", {"url": "ftp://x/y"},
     f"Unsupported URL scheme: {'ftp://x/y'!r}"),
    ("create-draft", "error.network", {"url": URL, "reason": REASON},
     f"Failed to fetch {URL}: {REASON}"),
    ("create-draft", "error.not-gutenberg-url", {"url": URL},
     f"Not a Gutenberg ebook URL: {URL}"),
    ("create-draft", "error.no-gutenberg-edition", {"url": URL, "reason": REASON},
     f"No HTML or plain-text edition available for {URL}: {REASON}"),
    ("create-draft", "error.gutenberg-empty", {"url": URL},
     f"Imported Gutenberg content is empty: {URL}"),
    ("create-draft", "error.not-wikibooks-url", {"url": URL},
     f"Not a Wikibooks page URL: {URL}"),
    ("create-draft", "error.unsupported-source", {"url": URL, "hosts": "a, b"},
     f"Unsupported source host in {URL}. Supported hosts: a, b"),
    ("create-draft", "error.wikibooks-invalid", {"url": URL, "reason": REASON},
     f"Invalid Wikibooks API response for {URL}: {REASON}"),
    ("create-draft", "error.wikibooks-invalid-type", {"url": URL},
     f"Invalid Wikibooks API response for {URL}"),
    ("create-draft", "error.wikibooks-api", {"url": URL, "reason": REASON},
     f"Wikibooks API error for {URL}: {REASON}"),
    ("create-draft", "error.wikibooks-not-found", {"url": URL},
     f"Wikibooks page not found or invalid response: {URL}"),
    ("create-draft", "error.wikibooks-html", {"url": URL, "reason": REASON},
     f"Invalid HTML in Wikibooks page {URL}: {REASON}"),
    ("create-draft", "error.wikibooks-empty", {"url": URL},
     f"Imported Wikibooks content is empty: {URL}"),
    ("create-draft", "error.dir-exists", {"path": PATH},
     f"Project directory already exists: {PATH}"),
    ("create-draft", "error.output-dir", {"path": PATH, "reason": REASON},
     f"Cannot create draft at {PATH}: {REASON}"),
    ("create-draft", "error.unresolved-key", {"key": "k"},
     "Unresolved template string key: k"),
    ("build-title", "error.hgroup-no-section", {},
     "title: the hgroup has no ancestor section or article"),
    ("build-title", "error.hgroup-empty", {},
     "title: no title found in the hgroup"),
    ("build-title", "error.in-file", {"path": PATH, "reason": REASON},
     f"{PATH}: {REASON}"),
]  # fmt: skip


def _load(lang: str) -> dict[str, dict[str, str]]:
    """Load a locale file straight from the package."""
    text = files("edition_tools.locales").joinpath(f"{lang}.json")
    return cast(dict[str, dict[str, str]], json.loads(text.read_text(encoding="utf-8")))


def _fields(template: str) -> set[tuple[str, str | None]]:
    """Return the (field name, conversion) pairs of a format string."""
    return {
        (name, conversion)
        for _text, name, _spec, conversion in string.Formatter().parse(template)
        if name is not None
    }


# Feature: code-quality-refactor, Property 3: Library messages through i18n,
# English unchanged
@pytest.mark.parametrize(("ns", "key", "args", "old"), MESSAGES)
def test_message_key_in_both_locales_with_old_english(
    ns: str, key: str, args: dict[str, str], old: str
):
    """Each key exists in en and fr with equal placeholders; en renders as before.

    **Validates: Requirements 2.13, 3.2, 3.10**
    """
    en, fr = _load("en")[ns][key], _load("fr")[ns][key]
    assert _fields(en) == _fields(fr)
    assert en.format(**args) == old


def test_fetch_unsupported_scheme_message_is_unchanged():
    """``http_client.fetch`` raises the old English text before any request."""
    with pytest.raises(UnsupportedSourceError) as info:
        http_client.fetch("ftp://x/y")
    assert str(info.value) == "Unsupported URL scheme: 'ftp://x/y'"
