# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Regex search and per-match replacement for the ``interactive-replace`` command.

Adapted from ``se interactive-replace`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/interactive_replace.py``),
with a line-based prompt instead of curses and stdlib ``re`` instead of ``regex``.
"""

import logging
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from edition_tools.i18n import I18n
from edition_tools.lib.errors import CleanError, InteractiveReplaceError
from edition_tools.lib.files import read_text, replace_file

NS = "interactive-replace"
ANSWERS = ("y", "n", "a", "r", "q")
CONTEXT_LIMIT = 60
ANSI = ("\x1b[7m", "\x1b[0m")
TEXT = ("[[", "]]")
_VISIBLE = str.maketrans({"\u00a0": "⍽", "\u202f": "⎵", "\t": "→"})

_logger = logging.getLogger(__name__)
_command_logger = logging.getLogger("edition_tools.commands.interactive_replace")
t = I18n(NS, None)
_ = t.gettranslation

_BOM = b"\xef\xbb\xbf"


def compile_pattern(regex: str, template: str, flags: re.RegexFlag) -> re.Pattern[str]:
    r"""Compile the Pattern and check the Replacement_Template against its groups.

    ``Pattern.sub`` compiles a string template before scanning, so substituting
    into ``""`` validates it whether or not the text has a match.

    Args:
        regex: The Pattern, in stdlib ``re`` syntax.
        template: The Replacement_Template (``\1``, ``\g<name>``, escapes).
        flags: The ``re`` flags.

    Returns:
        The compiled Pattern.

    Raises:
        InteractiveReplaceError: If the Pattern or the template is invalid.
    """
    try:
        pattern = re.compile(regex, flags)
    except re.error as error:
        raise InteractiveReplaceError(
            _("error.regex").format(reason=error.msg, position=error.pos)
        ) from error
    try:
        pattern.sub(template, "")
    except (re.error, IndexError) as error:
        raise InteractiveReplaceError(
            _("error.template").format(reason=str(error))
        ) from error
    return pattern


def read_file(path: Path) -> tuple[str, bool]:
    """Read an ``.xhtml`` file as strict UTF-8, line endings kept.

    Args:
        path: The file.

    Returns:
        The File_Text without byte order mark, and whether the file had one.

    Raises:
        InteractiveReplaceError: If the file cannot be read or is not valid UTF-8.
    """
    try:
        text, data = read_text(path, ns=NS)
    except CleanError as error:
        raise InteractiveReplaceError(str(error)) from error
    return text, data.startswith(_BOM)


def write_file(path: Path, text: str, *, bom: bool) -> None:
    """Replace a file's content atomically as UTF-8, restoring its byte order mark.

    Args:
        path: The file.
        text: The new File_Text.
        bom: Whether to write a byte order mark first.

    Raises:
        InteractiveReplaceError: If the file cannot be written; it is then unchanged.
    """
    data = (("\ufeff" if bom else "") + text).encode("utf-8")
    try:
        replace_file(path, data, ns=NS)
    except CleanError as error:
        raise InteractiveReplaceError(str(error)) from error


def decide(total: int, ask: Callable[[int], str]) -> tuple[list[bool], str | None]:
    """Collect one Decision per Match, letting ``a``, ``r`` and ``q`` settle the rest.

    Args:
        total: The number of Matches in the file.
        ask: Returns the Answer for the Match at the given index; may raise
            ``KeyboardInterrupt``.

    Returns:
        ``accepted`` (always ``total`` long) and the stop reason: ``None`` to go
        on with the next file, ``"q"`` to stop after this file, ``"interrupt"``
        for Ctrl+C.
    """
    accepted: list[bool] = []
    for k in range(total):
        try:
            answer = ask(k)
        except KeyboardInterrupt:
            answer = "interrupt"
        if answer in ("y", "n"):
            accepted.append(answer == "y")
            continue
        accepted += [answer == "a"] * (total - k)
        return accepted, answer if answer in ("q", "interrupt") else None
    return accepted, None


def apply_decisions(
    text: str,
    matches: Sequence[re.Match[str]],
    expansions: Sequence[str],
    accepted: Sequence[bool],
) -> str:
    """Build the new File_Text in one pass, replacing only accepted Matches.

    Args:
        text: The File_Text the Matches were found in.
        matches: The Matches, in text order.
        expansions: The Expansion of each Match.
        accepted: The Decision for each Match.

    Returns:
        The new File_Text.
    """
    parts: list[str] = []
    last = 0
    for match, expansion, keep in zip(matches, expansions, accepted, strict=True):
        parts += [text[last : match.start()], expansion if keep else match.group()]
        last = match.end()
    parts.append(text[last:])
    return "".join(parts)


def render_match(
    text: str,
    match: re.Match[str],
    expansion: str,
    *,
    index: int,
    total: int,
    markers: tuple[str, str],
) -> str:
    r"""Render the location line, the original and the replacement lines of a Match.

    Context around the Match is cut to ``CONTEXT_LIMIT`` characters on each side
    (counted on the raw text); the Match and the Expansion are never cut.

    Args:
        text: The File_Text the Match was found in.
        match: The Match.
        expansion: The Expansion of the Match.
        index: The 1-based rank of the Match in the file.
        total: The number of Matches in the file.
        markers: The opening and closing markers around the Match.

    Returns:
        The rendered lines, each ending in ``\n``.
    """
    start, end = match.span()
    ls = text.rfind("\n", 0, start) + 1
    le = text.find("\n", end - 1 if end > start else start)
    if le == -1:
        le = len(text)
    before = text[ls:start]
    after = text[end:le].removesuffix("\r") if end <= le else ""
    if len(before) > CONTEXT_LIMIT:
        before = "…" + before[-CONTEXT_LIMIT:]
    if len(after) > CONTEXT_LIMIT:
        after = after[:CONTEXT_LIMIT] + "…"
    match_line = text.count("\n", 0, start) + 1
    out = [_("location").format(line=match_line, index=index, total=total) + "\n"]
    for sign, middle in (("-", match.group()), ("+", expansion)):
        lines = (before + markers[0] + middle + markers[1] + after).split("\n")
        out += [
            f"{sign}{n:>5} | {line.removesuffix(chr(13)).translate(_VISIBLE)}\n"
            for n, line in enumerate(lines, match_line)
        ]
    return "".join(out)


def markers_for(stream: TextIO) -> tuple[str, str]:
    """Choose the Match markers for an output stream.

    Args:
        stream: The output stream.

    Returns:
        ``ANSI`` reverse video on a terminal without ``NO_COLOR``, else ``TEXT``.
    """
    return ANSI if stream.isatty() and not os.environ.get("NO_COLOR") else TEXT


def write_out(stream: TextIO, text: str) -> None:
    """Write text to a stream, escaping characters its encoding cannot hold.

    Args:
        stream: The output stream.
        text: The text to write.
    """
    enc = getattr(stream, "encoding", None) or "utf-8"
    stream.write(text.encode(enc, "backslashreplace").decode(enc))
    stream.flush()


def read_answer(stdin: TextIO, stdout: TextIO) -> str:
    """Prompt until a valid Answer is read; end of input counts as ``q``.

    Args:
        stdin: The input stream.
        stdout: The output stream for the Prompt and the invalid-answer message.

    Returns:
        One of ``ANSWERS``.

    Raises:
        KeyboardInterrupt: On Ctrl+C, left to the caller.
    """
    write_out(stdout, _("prompt"))
    while line := stdin.readline():
        answer = line.strip().lower()
        if answer in ANSWERS:
            return answer
        write_out(stdout, _("invalid-answer") + "\n")
        write_out(stdout, _("prompt"))
    return "q"


@dataclass
class ReviewRun:
    """Progress of one run across files."""

    markers: tuple[str, str]
    read_error: bool = False
    write_error: bool = False
    any_match: bool = False
    stop: str | None = None
    files_written: int = 0
    total_accepted: int = 0


def review_file(
    path: Path,
    pattern: re.Pattern[str],
    replacement: str,
    run: ReviewRun,
    stdin: TextIO,
    stdout: TextIO,
) -> bool:
    """Prompt for each Match of one file and write it after its last Decision.

    Returns:
        ``True`` if the run must stop (the user quit or a write failed).
    """
    try:
        text, bom = read_file(path)
    except InteractiveReplaceError as error:
        _command_logger.error(str(error))
        run.read_error = True
        return False
    matches = list(pattern.finditer(text))
    if not matches:
        return False
    run.any_match = True
    expansions = [match.expand(replacement) for match in matches]
    write_out(stdout, _("header").format(path=path, count=len(matches)) + "\n")

    def ask(k: int) -> str:
        """Show Match ``k`` and return the Answer."""
        write_out(
            stdout,
            render_match(
                text,
                matches[k],
                expansions[k],
                index=k + 1,
                total=len(matches),
                markers=run.markers,
            ),
        )
        return read_answer(stdin, stdout)

    accepted, run.stop = decide(len(matches), ask)
    new = apply_decisions(text, matches, expansions, accepted)
    if new != text:
        try:
            write_file(path, new, bom=bom)
        except InteractiveReplaceError as error:
            _command_logger.error(str(error))
            run.write_error = True
            return True
        count = sum(accepted)
        _command_logger.info(_("info.file-written").format(path=path, count=count))
        run.files_written += 1
        run.total_accepted += count
    return bool(run.stop)
