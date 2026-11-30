# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Typography rules registry keyed by primary language subtag."""

import logging
from collections.abc import Callable

from classiques_libres_tools.lib.language_tag import primary_subtag
from classiques_libres_tools.lib.typography import english, french

logger = logging.getLogger(__name__)

TypographyRules = Callable[[str], str]

_REGISTRY: dict[str, TypographyRules] = {"fr": french.apply, "en": english.apply}


def apply_typography(language_tag: str, text: str) -> str:
    """Apply the rules registered for the tag's primary subtag.

    Returns text unchanged (and logs at info level) if none are registered.
    """
    subtag = primary_subtag(language_tag)
    rules = _REGISTRY.get(subtag)
    if rules is None:
        logger.info("No typography rules registered for language %r", subtag)
        return text
    return rules(text)
