# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Typography rules registry keyed by primary language subtag.

One Rule_Set per language serves both ``typogrify`` (on Block_Texts) and
``create-draft`` (on plain strings, through :func:`apply_typography`).
"""

import logging
from collections.abc import Callable

from classiques_libres_tools.lib.language_tag import primary_subtag
from classiques_libres_tools.lib.typography import english, french
from classiques_libres_tools.lib.typography.tracked import TrackedText

logger = logging.getLogger(__name__)

RuleSet = Callable[..., bool]
"""``(text, *, quotes, elements, paragraph) -> odd_quotes``."""

_REGISTRY: dict[str, RuleSet] = {"fr": french.typogrify, "en": english.typogrify}

_XML_WHITESPACE = " \t\r\n"


def rule_key(language_tag: str | None) -> str | None:
    """Return the registry key for the tag's primary subtag (case-insensitive).

    Returns None for a missing or blank tag, or when no Rule_Set is registered.
    """
    if language_tag is None:
        return None
    tag = language_tag.strip(_XML_WHITESPACE)
    if not tag:
        return None
    key = primary_subtag(tag)
    return key if key in _REGISTRY else None


def rules_for(key: str) -> RuleSet:
    """Return the Rule_Set registered under ``key`` (a value from :func:`rule_key`)."""
    return _REGISTRY[key]


def apply_typography(language_tag: str, text: str) -> str:
    """Apply the rules registered for the tag's primary subtag to a plain string.

    String mode for create-draft: one text node, no element insertion, no
    Paragraph_Start rules. Returns text unchanged (and logs at info level) if no
    rules are registered.
    """
    key = rule_key(language_tag)
    if key is None:
        logger.info(
            "No typography rules registered for language %r",
            primary_subtag(language_tag),
        )
        return text
    tracked = TrackedText.from_string(text, key)
    rules_for(key)(tracked, elements=False, paragraph=False)
    return tracked.text
