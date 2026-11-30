# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for classiques_libres_tools.i18n."""

import importlib.resources
import json

import pytest

from classiques_libres_tools.i18n import LOCALES, MISSING_TRANSLATION, I18n

PACKAGE = "classiques_libres_tools.locales"


def load(lang: str) -> dict:
    """Read a locale file straight from the package."""
    with importlib.resources.open_text(PACKAGE, f"{lang}.json") as file:
        return json.load(file)


@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize(
    ("ns", "key"), [("cli", "description"), ("clean", "description")]
)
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
    assert t.gettranslation("description", ns="clean") == en["clean"]["description"]
    assert t.gettranslation("description") == en["cli"]["description"]


def test_cache_returns_same_object_without_reopening(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The second geti18n hits the cache and opens no file."""
    real_open = importlib.resources.open_text
    opened: list[tuple] = []

    def counting(*args: object, **kwargs: object) -> object:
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
    ],
    ids=["fr_FR", "xx_XX", "windows-name"],
)
def test_default_language_from_locale(
    monkeypatch: pytest.MonkeyPatch, loc: tuple[str, str], expected: str
) -> None:
    """With no language given, the system locale picks the file or en."""
    monkeypatch.setattr("locale.getlocale", lambda: loc)
    result = I18n("cli", None).gettranslation("description")
    assert result == load(expected)["cli"]["description"]
