# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Classiques Libres CLI Commands."""

import glob
from os.path import basename, dirname, isfile, join

# Build list of all Modules (.py files) in this package.
# Importing the package will register all commands in the registry.
modules: list[str] = glob.glob(join(dirname(__file__), "*.py"))
__all__ = [  # pyright: ignore[reportUnsupportedDunderAll]
    basename(f)[:-3] for f in modules if isfile(f) and not f.endswith("__init__.py")
]
