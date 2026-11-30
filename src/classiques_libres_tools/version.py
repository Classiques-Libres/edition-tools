# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Version of the Classiques Libres Toolbox."""

import importlib.metadata

version_string = importlib.metadata.version("classiques-libres-tools")


def get_version_string() -> str:
    """Returns the Version of the project (see pyproject.toml)."""
    return version_string
