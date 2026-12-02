# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Command_Runner: the single place where an external process is started.

Tests inject a fake ``CommandRunner`` so no real process is ever launched.
"""

import subprocess
from collections.abc import Sequence
from typing import Protocol


class CommandRunner(Protocol):
    """Seam for running an external command."""

    def run(
        self, args: Sequence[str], *, timeout: float
    ) -> subprocess.CompletedProcess[str]:
        """Run ``args`` and return the completed process.

        Args:
            args: Program and arguments, as a list (never a shell string).
            timeout: Maximum run time in seconds.

        Returns:
            The completed process with captured text output.
        """
        ...


class SubprocessCommandRunner:
    """Real runner: no shell, stdin closed, UTF-8 output decoded leniently."""

    def run(
        self, args: Sequence[str], *, timeout: float
    ) -> subprocess.CompletedProcess[str]:
        """Run ``args`` with ``subprocess.run``.

        Args:
            args: Program and arguments.
            timeout: Maximum run time in seconds.

        Returns:
            The completed process; stdout and stderr are captured as text.

        Raises:
            subprocess.TimeoutExpired: If ``timeout`` elapses.
            OSError: If the executable cannot be started.
        """
        return subprocess.run(
            list(args),
            shell=False,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
