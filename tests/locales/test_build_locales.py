# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Locale consistency tests for the ``build-*`` commands."""

import json
import string
from pathlib import Path
from typing import Any

import pytest

import edition_tools

PACKAGE = Path(edition_tools.__file__).parent
LOCALES_DIR = PACKAGE / "locales"
STRINGS_DIR = PACKAGE / "data" / "templates" / "strings"
BOOK_KEYS = [
    "title-titlepage",
    "title-frontispiece",
    "toc-halftitlepage",
    "toc-epigraph",
]
TITLE_TOKENS = [
    "halftitlepage",
    "dedication",
    "preamble",
    "introduction",
    "foreword",
    "preface",
    "epigraph",
    "prologue",
    "afterword",
    "appendix",
    "glossary",
    "endnotes",
    "loi",
    "imprint",
    "colophon",
    "copyright-page",
    "bibliography",
    "index",
]


def _load(directory: Path, lang: str) -> dict[str, Any]:
    """Return the parsed ``<lang>.json`` of a directory."""
    return json.loads((directory / f"{lang}.json").read_text(encoding="utf-8"))


def _placeholders(text: str) -> set[str]:
    """Return the named placeholders of a format string."""
    return {field for _, field, _, _ in string.Formatter().parse(text) if field}


def test_build_keys_match_in_en_and_fr() -> None:
    """Every ``build-*`` key is in both locales with the same placeholders.

    **Validates: Requirements 15.5**
    """
    en, fr = _load(LOCALES_DIR, "en"), _load(LOCALES_DIR, "fr")
    namespaces = sorted(name for name in en if name.startswith("build-"))
    # Guard against a filter that silently matches nothing.
    assert {"build-manifest", "build-spine", "build-title", "build-toc"} <= set(
        namespaces
    )
    for ns in namespaces:
        assert ns in fr, f"fr.json: missing {ns}"
        assert set(en[ns]) == set(fr[ns]), ns
        for key, text in en[ns].items():
            assert _placeholders(text) == _placeholders(fr[ns][key]), f"{ns}.{key}"
    assert {name for name in fr if name.startswith("build-")} == set(namespaces)


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_book_strings_present(lang: str) -> None:
    """The title and toc Book_Strings exist for each shipped language.

    **Validates: Requirements 15.1**
    """
    strings = _load(STRINGS_DIR, lang)
    keys = BOOK_KEYS + [f"title-type-{token}" for token in TITLE_TOKENS]
    missing = [key for key in keys if not strings.get(key)]
    assert not missing
