# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Supported licenses for generated drafts.

String convention (resolved by ``metadata_writer``, task 12.2): the
``uncopyright.xhtml`` template only uses the generic keys
``uncopyright-heading``, ``uncopyright-notice-before``,
``uncopyright-license-name``, ``uncopyright-notice-after`` (plus
``uncopyright-source-credit-before``/``-after``). The strings files hold one
variant per license, ``license-<id>-heading``, ``license-<id>-notice-before``,
``license-<id>-name`` and ``license-<id>-notice-after``, which the writer maps
onto the generic keys for the selected license (``-name`` maps to
``uncopyright-license-name``, the others keep their suffix). The generic keys
also exist in the strings files, holding the CC0 text, so every template key
resolves on its own.
"""

DEFAULT_LICENSE = "cc0-1.0"

LICENSE_URLS: dict[str, str] = {
    "cc0-1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
    "cc-by-4.0": "https://creativecommons.org/licenses/by/4.0/",
    "cc-by-sa-4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
    "cc-by-sa-3.0": "https://creativecommons.org/licenses/by-sa/3.0/",
}

SUPPORTED_LICENSES = tuple(LICENSE_URLS)

# Suffixes of the per-license string keys, ``license-<id>-<suffix>``.
LICENSE_KEY_SUFFIXES = ("heading", "notice-before", "name", "notice-after")


def normalize_license(value: str) -> str:
    """Return the canonical identifier for ``value`` (case-insensitive, trimmed).

    Raises:
        ValueError: If ``value`` is not a supported license; the message lists
            the supported identifiers.
    """
    license_id = value.strip().lower()
    if license_id not in LICENSE_URLS:
        supported = ", ".join(SUPPORTED_LICENSES)
        raise ValueError(f"Unsupported license {value!r}; supported: {supported}")
    return license_id


def is_attribution(license_id: str) -> bool:
    """Return whether ``license_id`` requires attribution (everything but CC0)."""
    return license_id != "cc0-1.0"
