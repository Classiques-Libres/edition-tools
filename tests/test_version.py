# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for classiques_libres_tools.version."""

import importlib.metadata
import re
import tomllib
from pathlib import Path

from classiques_libres_tools.version import get_version_string


def test_matches_pyproject_and_metadata(project_root: Path) -> None:
    """The version equals pyproject.toml and the installed package metadata."""
    with (project_root / "pyproject.toml").open("rb") as f:
        declared = tomllib.load(f)["project"]["version"]
    result = get_version_string()
    assert isinstance(result, str)
    assert result == declared
    assert result == importlib.metadata.version("classiques-libres-tools")


def test_matches_version_pattern() -> None:
    """The version is dot-separated integers."""
    assert re.fullmatch(r"\d+(\.\d+)*", get_version_string())


def test_repeated_calls_are_equal() -> None:
    """Every call returns the same value."""
    assert len({get_version_string() for _ in range(5)}) == 1
