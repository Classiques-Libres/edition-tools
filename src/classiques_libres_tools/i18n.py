# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""I18n Translation Class."""

import importlib.resources
import json
import locale

DEFAULT_LOCAL: str = "en"
LOCALES_PACKAGE: str = "classiques_libres_tools.locales"
MISSING_TRANSLATION: str = "/!\\ Missing Translation"
LOCALES: dict[str, json] = {}


class I18n:
    """I18n Translation Class."""

    _lang: str = None
    _ns: str = None

    def __init__(self: I18n, ns: str | None, lang: str | None):
        """Constructor."""
        self._ns = ns
        self._lang = self.gettranslationslocale(lang)
        self.geti18n(self._lang)

    def getlocale(self) -> str:
        """Gets the 2 letter country code from the locale."""
        return locale.getlocale()[0][:2]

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

    def geti18n(self: I18n, lang: str | None = None) -> json:
        """Get JSON i18n from locales."""
        if lang is None:
            lang = self._lang if self._lang is not None else self.getlocale()
        if lang in LOCALES:
            return LOCALES[lang]
        if not importlib.resources.is_resource(
            "classiques_libres_tools.locales", f"{lang}.json"
        ):
            lang = DEFAULT_LOCAL
        with importlib.resources.open_text(
            "classiques_libres_tools.locales", f"{lang}.json"
        ) as file:
            LOCALES[lang] = json.load(file)
            return LOCALES[lang]

    def gettranslation(
        self, key: str, ns: str | None = None, lang: str | None = None
    ) -> str:
        """Get translation."""
        if ns is None and self._ns is None:
            try:
                return self.geti18n(lang)[key]
            except KeyError:
                try:
                    return self.geti18n(DEFAULT_LOCAL)[key]
                except KeyError:
                    return MISSING_TRANSLATION
        else:
            if ns is None:
                ns = self._ns
            try:
                return self.geti18n(lang)[ns][key]
            except KeyError:
                try:
                    return self.geti18n(DEFAULT_LOCAL)[ns][key]
                except KeyError:
                    return MISSING_TRANSLATION
