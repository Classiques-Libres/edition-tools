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
from types import ModuleType

from classiques_libres_tools.lib.language_tag import primary_subtag, registry_key
from classiques_libres_tools.lib.typography import english, french
from classiques_libres_tools.lib.typography.tracked import TrackedText

logger = logging.getLogger(__name__)

RuleSet = Callable[..., bool]
"""``(text, *, quotes, elements, paragraph) -> odd_quotes``."""

_REGISTRY: dict[str, ModuleType] = {"fr": french, "en": english}
"""Language modules, each exposing ``typogrify``, ``SUBTITLE_SEPARATOR`` and
``TITLE_CASE``."""


def rule_key(language_tag: str | None) -> str | None:
    """Return the registry key for the tag's primary subtag (case-insensitive).

    Returns None for a missing or blank tag, or when no Rule_Set is registered.
    """
    return registry_key(language_tag, _REGISTRY)


def rules_for(key: str) -> RuleSet:
    """Return the Rule_Set registered under ``key`` (a value from :func:`rule_key`)."""
    return _REGISTRY[key].typogrify


def subtitle_separator(subtag: str) -> str:
    """Return the separator between a title and its subtitle; ``": "`` by default.

    Exact lookup on the primary subtag (no case folding), like the former
    ``lang == "fr"`` rule of build-title and build-toc.
    """
    module = _REGISTRY.get(subtag)
    return module.SUBTITLE_SEPARATOR if module else ": "


def title_case(subtag: str) -> bool:
    """Tell whether token-derived titles use title case; False by default.

    Exact lookup on the primary subtag, like the former ``lang == "en"`` rule.
    """
    module = _REGISTRY.get(subtag)
    return module.TITLE_CASE if module else False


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
