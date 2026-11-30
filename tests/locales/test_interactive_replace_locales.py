# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Locale consistency tests for the ``interactive-replace`` command."""

import json
import re
import string
from pathlib import Path

import pytest

from classiques_libres_tools.commands import interactive_replace
from classiques_libres_tools.lib import interactive_replacer

NS = "interactive-replace"
LOCALES_DIR = Path(interactive_replace.__file__).parent.parent / "locales"
SOURCES = (Path(interactive_replace.__file__), Path(interactive_replacer.__file__))
# Keys lib/cleaner.py looks up with ns="interactive-replace" (read_text, replace_file).
CLEANER_KEYS = {"error.read", "error.invalid-utf8", "error.write"}
ANSWERS = ("y", "n", "a", "r", "q")


def _locale(lang: str) -> dict[str, str]:
    """Return the ``interactive-replace`` namespace of ``locales/<lang>.json``."""
    data = json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    return data[NS]


def _placeholders(text: str) -> set[str]:
    """Return the named placeholders of a format string."""
    return {field for _, field, _, _ in string.Formatter().parse(text) if field}


def _used_keys() -> set[str]:
    """Return every ``_()`` key of the command and library, plus the cleaner keys."""
    pattern = re.compile(r"""\b_\(\s*["']([^"']+)["']""")
    used = set(CLEANER_KEYS)
    for path in SOURCES:
        used |= set(pattern.findall(path.read_text(encoding="utf-8")))
    return used


def test_keys_and_placeholders_match() -> None:
    """Every used key exists in both locales, with the same placeholders.

    **Validates: Requirements 7.1, 8.4**
    """
    used = _used_keys()
    # Guard against a regex that silently matches nothing.
    assert {"description", "prompt", "error.regex", "info.summary"} <= used
    en, fr = _locale("en"), _locale("fr")
    for key in sorted(used):
        assert key in en, f"en.json: missing {NS}.{key}"
        assert key in fr, f"fr.json: missing {NS}.{key}"
        assert _placeholders(en[key]) == _placeholders(fr[key]), key


@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("key", ["prompt", "invalid-answer"])
def test_answer_letters_unchanged(lang: str, key: str) -> None:
    """``prompt`` and ``invalid-answer`` name each Answer letter as a word.

    **Validates: Requirements 7.3**
    """
    value = _locale(lang)[key]
    missing = [a for a in ANSWERS if not re.search(rf"\b{a}\b", value)]
    assert not missing, f"{lang}.json: {NS}.{key} lacks {missing}"
