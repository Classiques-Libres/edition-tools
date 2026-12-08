# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for edition_tools.i18n."""

import importlib.resources
import json
from collections.abc import Callable
from typing import Any, cast
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.i18n import (
    DEFAULT_LOCAL,
    LOCALES,
    MISSING_TRANSLATION,
    I18n,
)

PACKAGE = "edition_tools.locales"
DESCRIPTION_KEYS = [
    ("cli", "description"),
    ("clean", "description.short"),
    ("create-draft", "description.short"),
]


def load(lang: str) -> dict[str, Any]:
    """Read a locale file straight from the package."""
    with importlib.resources.open_text(PACKAGE, f"{lang}.json") as file:
        return json.load(file)


@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize(("ns", "key"), DESCRIPTION_KEYS)
def test_existing_key_matches_json(lang: str, ns: str, key: str) -> None:
    """An existing key returns the JSON value, not the marker."""
    result = I18n(ns, lang).gettranslation(key)
    assert result == load(lang)[ns][key]
    assert result != MISSING_TRANSLATION


def test_unknown_locale_falls_back_to_en() -> None:
    """An unknown locale uses the en strings."""
    assert (
        I18n("cli", "zz").gettranslation("description")
        == load("en")["cli"]["description"]
    )


def test_key_missing_in_locale_falls_back_to_en(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A key absent from fr is read from en."""
    monkeypatch.setitem(LOCALES, "fr", {"cli": {}})
    monkeypatch.setitem(LOCALES, "en", {"cli": {"k": "v"}})
    assert I18n("cli", "fr").gettranslation("k") == "v"


@pytest.mark.parametrize(
    ("ctor_ns", "call_ns", "key"),
    [
        ("cli", None, "nope"),
        ("nope", None, "description"),
        ("cli", "nope", "description"),
    ],
    ids=["unknown-key", "unknown-ns-ctor", "unknown-ns-call"],
)
def test_missing_returns_marker(ctor_ns: str, call_ns: str | None, key: str) -> None:
    """Missing key or namespace returns the marker without raising."""
    assert I18n(ctor_ns, "en").gettranslation(key, ns=call_ns) == MISSING_TRANSLATION


def test_namespace_none_reads_top_level(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no namespace, top-level keys are read."""
    monkeypatch.setitem(LOCALES, "en", {"top": "x"})
    assert I18n(None, "en").gettranslation("top") == "x"


def test_call_namespace_overrides_without_persisting() -> None:
    """A per-call namespace wins once and the constructor one stays."""
    t = I18n("cli", "en")
    en = load("en")
    assert (
        t.gettranslation("description.short", ns="clean")
        == en["clean"]["description.short"]
    )
    assert t.gettranslation("description") == en["cli"]["description"]


def test_cache_returns_same_object_without_reopening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second geti18n hits the cache and opens no file."""
    real_open = importlib.resources.open_text
    opened: list[tuple[Any, ...]] = []

    def counting(*args: Any, **kwargs: Any) -> Any:
        """Record the call arguments, then delegate to the real open."""
        opened.append(args)
        return real_open(*args, **kwargs)

    LOCALES.clear()
    monkeypatch.setattr(importlib.resources, "open_text", counting)
    t = I18n("cli", "fr")
    assert len(opened) == 1
    first = t.geti18n("fr")
    second = t.geti18n("fr")
    assert first is second
    assert len(opened) == 1


@pytest.mark.parametrize(
    ("loc", "expected"),
    [
        (("fr_FR", "UTF-8"), "fr"),
        (("xx_XX", "UTF-8"), "en"),
        (("English_United States", "1252"), "en"),
        ((None, None), "en"),
        (("", None), "en"),
    ],
    ids=["fr_FR", "xx_XX", "windows-name", "unset", "empty"],
)
def test_default_language_from_locale(
    monkeypatch: pytest.MonkeyPatch,
    loc: tuple[str | None, str | None],
    expected: str,
) -> None:
    """With no language given, the system locale picks the file or en."""
    monkeypatch.setattr("locale.getlocale", lambda: loc)
    result = I18n("cli", None).gettranslation("description")
    assert result == load(expected)["cli"]["description"]


# Feature: robustness-defects-fix, Property 1: unset locale falls back to English
@settings(max_examples=100)
@given(
    language=st.none() | st.just(""),
    encoding=st.none() | st.just("UTF-8"),
    ns_key=st.sampled_from(DESCRIPTION_KEYS),
)
def test_unset_locale_falls_back_to_en(
    language: str | None, encoding: str | None, ns_key: tuple[str, str]
) -> None:
    """A locale without a language part resolves to en, without raising.

    **Validates: Requirements 2.1**
    """
    ns, key = ns_key
    with mock.patch("locale.getlocale", return_value=(language, encoding)):
        t = I18n(ns, None)
        assert t.gettranslation(key) == load("en")[ns][key]


# Feature: robustness-defects-fix, Property 2: locale selection is preserved
@settings(max_examples=100)
@given(
    language=st.sampled_from(
        ["fr_FR", "fr_CA", "en_US", "C", "xx_XX", "English_United States"]
    ),
    encoding=st.none() | st.sampled_from(["UTF-8", "1252"]),
    ns_key=st.sampled_from(DESCRIPTION_KEYS),
)
def test_locale_with_language_selects_same_file(
    language: str, encoding: str | None, ns_key: tuple[str, str]
) -> None:
    """A locale with a language part picks fr for ``fr_*``, en otherwise.

    **Validates: Requirements 3.1**
    """
    expected = "fr" if language.startswith("fr_") else "en"
    ns, key = ns_key
    with mock.patch("locale.getlocale", return_value=(language, encoding)):
        t = I18n(ns, None)
        assert t.gettranslation(key) == load(expected)[ns][key]


# --- code-quality-refactor: preservation oracle (task 2) ---------------------
# Verbatim copy of F's ``I18n.gettranslation`` (before code-quality-refactor
# task 4.9 rewrites it as a single lookup loop). It only uses the public
# ``geti18n``, ``DEFAULT_LOCAL`` and ``MISSING_TRANSLATION``, so it survives the
# refactoring unchanged.


def _old_gettranslation(
    self: I18n, key: str, ns: str | None = None, lang: str | None = None
) -> str:
    """Return a translation exactly as F's ``I18n.gettranslation`` did."""
    if ns is None and self._ns is None:  # pyright: ignore[reportPrivateUsage]
        try:
            return self.geti18n(lang)[key]
        except KeyError:
            try:
                return self.geti18n(DEFAULT_LOCAL)[key]
            except KeyError:
                return MISSING_TRANSLATION
    else:
        if ns is None:
            ns = self._ns  # pyright: ignore[reportPrivateUsage]
        assert ns is not None
        try:
            return self.geti18n(lang)[ns][key]
        except KeyError:
            try:
                return self.geti18n(DEFAULT_LOCAL)[ns][key]
            except KeyError:
                return MISSING_TRANSLATION


def _all_keys() -> list[str]:
    """Return every top-level and namespaced key of both locale files, sorted."""
    keys: set[str] = set()
    for lang in ("en", "fr"):
        for name, table in load(lang).items():
            keys.add(name)
            if isinstance(table, dict):
                keys.update(cast(dict[str, object], table))
    return sorted(keys)


_NAMESPACES = [*sorted(load("en")), "nope"]
_LANGS = ["en", "fr", "xx", None]


def _call(
    ctor_ns: str | None,
    ctor_lang: str | None,
    lookup: Callable[[I18n, str, str | None, str | None], str],
    key: str,
    ns: str | None,
    lang: str | None,
) -> tuple[object, set[str]]:
    """Run ``lookup`` on a fresh instance from an empty cache.

    Returns:
        The result and the keys of ``LOCALES`` after the call.
    """
    LOCALES.clear()
    instance = I18n(ctor_ns, ctor_lang)
    result = lookup(instance, key, ns, lang)
    return result, set(LOCALES)


# Feature: code-quality-refactor, Property 8: Shared helpers equal the code they replace
@settings(max_examples=200, deadline=None)
@given(
    key=st.sampled_from([*_all_keys(), "nope", ""]),
    ctor_ns=st.sampled_from([None, *_NAMESPACES]),
    ns=st.sampled_from([None, *_NAMESPACES]),
    ctor_lang=st.sampled_from(_LANGS),
    lang=st.sampled_from(_LANGS),
)
def test_gettranslation_matches_old_property(
    key: str,
    ctor_ns: str | None,
    ns: str | None,
    ctor_lang: str | None,
    lang: str | None,
) -> None:
    """``gettranslation`` returns F's string and loads the same ``LOCALES`` keys.

    **Validates: Requirements 3.2, 3.12**
    """
    new = _call(ctor_ns, ctor_lang, I18n.gettranslation, key, ns, lang)
    old = _call(ctor_ns, ctor_lang, _old_gettranslation, key, ns, lang)
    assert new == old
