# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""I18n Translation Class."""

import importlib.resources
import json
import locale
from typing import Any

DEFAULT_LOCAL: str = "en"
LOCALES_PACKAGE: str = "edition_tools.locales"
MISSING_TRANSLATION: str = "/!\\ Missing Translation"
LOCALES: dict[str, dict[str, Any]] = {}


class I18n:
    """I18n Translation Class."""

    _lang: str | None = None
    _ns: str | None = None

    def __init__(self: I18n, ns: str | None, lang: str | None):
        """Constructor."""
        self._ns = ns
        self._lang = self.gettranslationslocale(lang)
        self.geti18n(self._lang)

    def getlocale(self) -> str:
        """Gets the 2 letter language code from the locale, or the default."""
        language = locale.getlocale()[0]
        return language[:2] if language else DEFAULT_LOCAL

    def gettranslationslocale(self: I18n, lang: str | None = None) -> str:
        """Gets the 2 letter country code that will be used."""
        if lang is None:
            lang = self._lang if self._lang is not None else self.getlocale()
        if lang in LOCALES:
            return lang
        if importlib.resources.is_resource(LOCALES_PACKAGE, f"{lang}.json"):
            return lang
        else:
            return DEFAULT_LOCAL

    def geti18n(self: I18n, lang: str | None = None) -> dict[str, Any]:
        """Get JSON i18n from locales."""
        if lang is None:
            lang = self._lang if self._lang is not None else self.getlocale()
        if lang in LOCALES:
            return LOCALES[lang]
        if not importlib.resources.is_resource(LOCALES_PACKAGE, f"{lang}.json"):
            lang = DEFAULT_LOCAL
        with importlib.resources.open_text(LOCALES_PACKAGE, f"{lang}.json") as file:
            LOCALES[lang] = json.load(file)
            return LOCALES[lang]

    def gettranslation(
        self, key: str, ns: str | None = None, lang: str | None = None
    ) -> str:
        """Get translation, falling back to the default locale, then a marker."""
        ns = self._ns if ns is None else ns
        # The default locale is only loaded when the first lookup misses.
        for candidate in (lang, DEFAULT_LOCAL):
            try:
                table = self.geti18n(candidate)
                return table[key] if ns is None else table[ns][key]
            except KeyError:
                pass
        return MISSING_TRANSLATION
