# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Semanticate Rule_Set registry keyed by primary language subtag.

Same dispatch as :mod:`classiques_libres_tools.lib.typography.registry`: one
case-insensitive lookup on the primary subtag (Req 3.1); unregistered languages
get no rule (Req 3.2).
"""

from collections.abc import Callable

from classiques_libres_tools.lib.language_tag import registry_key
from classiques_libres_tools.lib.semantics import Edit, english, french
from classiques_libres_tools.lib.typography.tracked import TrackedText

RuleSet = tuple[Callable[[TrackedText], list[Edit]], ...]
"""Ordered rule steps, each returning the Edits it proposes for a Block_Text."""

_REGISTRY: dict[str, RuleSet] = {"fr": french.RULES, "en": english.RULES}


def rule_key(language_tag: str | None) -> str | None:
    """Return the registry key for the tag's primary subtag (case-insensitive).

    Returns None for a missing or blank tag, or when no Rule_Set is registered.
    """
    return registry_key(language_tag, _REGISTRY)


def rule_set(key: str) -> RuleSet:
    """Return the Rule_Set registered under ``key`` (a value from :func:`rule_key`)."""
    return _REGISTRY[key]
