# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Syntactic BCP 47 language tag validation (shape only, no registry lookup)."""

import re
from collections.abc import Container

# 2-35 chars of ASCII letters, digits and hyphens; the first hyphen-delimited
# segment (primary subtag) is 2 or 3 letters.
LANGUAGE_TAG_RE = re.compile(
    r"(?=[A-Za-z0-9-]{2,35}\Z)[A-Za-z]{2,3}(?:-[A-Za-z0-9-]*)?\Z"
)


def is_valid_language_tag(tag: str) -> bool:
    """Return True if `tag` has the shape of a language tag (e.g. 'fr', 'en-US')."""
    return LANGUAGE_TAG_RE.match(tag) is not None


def primary_subtag(tag: str) -> str:
    """Return the lowercase primary subtag, e.g. 'fr' from 'fr-CA'."""
    return tag.split("-", 1)[0].lower()


def registry_key(tag: str | None, registry: Container[str]) -> str | None:
    """Return the primary subtag of ``tag`` if ``registry`` holds it, else ``None``.

    A missing or blank tag (XML whitespace only) has no key.
    """
    key = primary_subtag((tag or "").strip(" \t\r\n"))
    return key if key and key in registry else None
