# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Logging configuration for Classique Libres Toolbox."""

import logging
import sys


def configure_basic_logging() -> None:
    """Configure Basic Logging to the Standard Output."""
    logging.basicConfig(
        stream=sys.stdout, level=logging.INFO, format="%(levelname)s - %(message)s"
    )
