# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Natural_Order sort key shared by the build commands."""

import re

_RUN = re.compile(r"\d+|\D+")


def natural_key(value: str) -> tuple[tuple[int, int, str], ...]:
    """Return the Natural_Order sort key of a string.

    The string is split into runs of decimal digits and runs of other
    characters. Digit runs compare as integers, other runs by code point, left
    to right.

    Args:
        value: The string to build a key for.

    Returns:
        A tuple of ``(0, integer, "")`` for digit runs and ``(1, 0, text)`` for
        other runs.
    """
    return tuple(
        (0, int(run), "") if run.isdecimal() else (1, 0, run)
        for run in _RUN.findall(value)
    )
