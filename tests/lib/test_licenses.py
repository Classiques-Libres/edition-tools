# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for ``lib.licenses`` and the per-license template strings."""

import json
from importlib.resources import files

import pytest

from classiques_libres_tools.lib.licenses import (
    DEFAULT_LICENSE,
    LICENSE_KEY_SUFFIXES,
    SUPPORTED_LICENSES,
    is_attribution,
    normalize_license,
)


def _strings(lang: str) -> dict[str, str]:
    """Load the raw strings file for ``lang``."""
    path = files("classiques_libres_tools") / "data" / "templates" / "strings"
    return json.loads((path / f"{lang}.json").read_text(encoding="utf-8"))


def test_default_and_supported() -> None:
    """The default is CC0 and the supported set has the four identifiers."""
    assert DEFAULT_LICENSE == "cc0-1.0"
    assert set(SUPPORTED_LICENSES) == {
        "cc0-1.0",
        "cc-by-4.0",
        "cc-by-sa-4.0",
        "cc-by-sa-3.0",
    }


def test_normalize_is_case_and_space_insensitive() -> None:
    """Identifiers are trimmed and lowercased."""
    assert normalize_license("  CC-BY-SA-4.0 ") == "cc-by-sa-4.0"


def test_normalize_rejects_unknown() -> None:
    """Unknown values raise ValueError listing the supported ids."""
    with pytest.raises(ValueError, match=r"cc-by-4\.0"):
        normalize_license("mit")


def test_is_attribution() -> None:
    """Every license but CC0 requires attribution."""
    assert not is_attribution("cc0-1.0")
    assert all(is_attribution(i) for i in SUPPORTED_LICENSES if i != "cc0-1.0")


@pytest.mark.parametrize("lang", ["en", "fr"])
@pytest.mark.parametrize("license_id", SUPPORTED_LICENSES)
def test_every_license_has_all_strings(lang: str, license_id: str) -> None:
    """Each license has its four string keys in both languages."""
    strings = _strings(lang)
    for suffix in LICENSE_KEY_SUFFIXES:
        assert strings[f"license-{license_id}-{suffix}"]
