# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""The checks of the Linter, registered with ``linter.check``.

Importing this package imports every check module so their decorators run, in
the order that fixes the order ``lint_project`` runs them.
"""

from edition_tools.lib.lint_checks import (  # noqa: I001
    filesystem as filesystem,
    metadata as metadata,
    markup as markup,
    semantics as semantics,
    typography as typography,
)
from edition_tools.lib.linter import CHECKS

ALL_CHECKS = tuple(CHECKS)
"""The registered checks, in the order ``lint_project`` runs them."""
