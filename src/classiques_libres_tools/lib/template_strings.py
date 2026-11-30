# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Book-language template strings for the draft front and back matter."""

import json
import logging
from functools import cache
from importlib import resources

from classiques_libres_tools.lib.language_tag import primary_subtag

logger = logging.getLogger(__name__)

_PACKAGE = "classiques_libres_tools.data.templates"
_FALLBACK = "en"


@cache
def _read(lang: str) -> dict[str, str] | None:
    """Return the strings of `lang`, or None if no such file exists (cached).

    Only a 2-3 ASCII letter name is ever turned into a path, and only an
    existing file of the strings directory is opened. Values are kept as is.
    """
    if not (lang.isascii() and lang.isalpha() and 2 <= len(lang) <= 3):
        return None
    path = resources.files(_PACKAGE) / "strings" / f"{lang}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def load_strings(language_tag: str) -> dict[str, str]:
    """Return the template strings for the primary subtag of `language_tag`.

    Strings of the language overlay the English ones, so a missing key falls
    back to English. When no file exists for the language, English only is
    returned and an info message names the language (on every call).
    """
    lang = primary_subtag(language_tag)
    strings = dict(_read(_FALLBACK) or {})
    if lang != _FALLBACK:
        own = _read(lang)
        if own is None:
            logger.info("No template strings for language '%s'; using English.", lang)
        else:
            strings.update(own)
    return strings
