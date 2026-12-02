# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Report formatting and exit status shared by ``lint`` and ``build``."""

from collections.abc import Iterable

from classiques_libres_tools.lib.linter import LintMessage

_LABELS = {"error": "[Error]", "review": "[Manual Review]"}


def sort_key(message: LintMessage) -> tuple[str, int, str]:
    """Return the Report order key of a message.

    Messages without a file come first, then messages without a line, then the
    Lint_Code.

    Args:
        message: The message to key.

    Returns:
        A ``(path, line, code)`` tuple.
    """
    path = "" if message.path is None else str(message.path)
    line = -1 if message.line is None else message.line
    return (path, line, message.code)


def format_messages(messages: Iterable[LintMessage]) -> str:
    """Render the Report lines of one Target_Directory.

    Args:
        messages: The messages, in any order.

    Returns:
        The sorted lines joined by newlines, without a trailing newline; an
        empty string when there is no message.
    """
    lines: list[str] = []
    for message in sorted(messages, key=sort_key):
        parts = [message.code, _LABELS[message.severity]]
        if message.path is not None:
            parts.append(message.path.name)
        parts.append(message.text)
        lines.append(" ".join(parts))
        for excerpt in message.excerpts:
            prefix = "" if excerpt.line is None else f"Line {excerpt.line}: "
            lines.append(f"\t{prefix}{excerpt.text}")
    return "\n".join(lines)


def exit_status(had_setup_error: bool, directories_with_messages: bool) -> int:
    """Return the exit status of a run (usage errors exit 2 elsewhere).

    Args:
        had_setup_error: A directory could not be loaded or processed.
        directories_with_messages: Some message remains after Ignore_Rules.

    Returns:
        1 when either flag is set, otherwise 0.
    """
    return 1 if had_setup_error or directories_with_messages else 0
