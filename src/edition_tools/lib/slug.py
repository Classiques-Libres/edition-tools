# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Slug helpers used to name draft project directories."""

import re
import unicodedata

_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    """Lowercase, fold diacritics, collapse non [a-z0-9] runs to '-', trim edges.

    Args:
        name: The text to slugify.

    Returns:
        A slug matching ``^[a-z0-9]+(-[a-z0-9]+)*$``.

    Raises:
        ValueError: If no ``a-z0-9`` character remains after folding.
    """
    decomposed = unicodedata.normalize("NFKD", name)
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    slug = _NON_SLUG.sub("-", stripped.lower()).strip("-")
    if not slug:
        raise ValueError(f"cannot derive a slug from {name!r}")
    return slug


def author_slug(authors: list[str]) -> str:
    """Slugify each author, in order, joined with '-'.

    Args:
        authors: Author names.

    Returns:
        The joined slug.

    Raises:
        ValueError: If any author name cannot be slugified.
    """
    return "-".join(slugify(a) for a in authors)
