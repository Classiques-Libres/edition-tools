# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Interactive-replace Command.

Adapted from ``se interactive-replace`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/interactive_replace.py``),
with a line-based prompt instead of curses.
"""

import logging
import re
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path
from typing import TextIO

from classiques_libres_tools.commands.command import Command, register_command
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import discover
from classiques_libres_tools.lib.errors import InteractiveReplaceError
from classiques_libres_tools.lib.interactive_replacer import (
    NS,
    apply_decisions,
    compile_pattern,
    decide,
    markers_for,
    read_answer,
    read_file,
    render_match,
    write_file,
    write_out,
)

# Configure logging
logger = logging.getLogger(__name__)
# Configure i18n translations
t = I18n(NS, None)
_ = t.gettranslation

SUFFIXES = frozenset({".xhtml"})


@register_command("interactive-replace")
class InteractiveReplace(Command):
    """Interactive-replace Command."""

    def __init__(self, stdin: TextIO | None = None, stdout: TextIO | None = None):
        """Constructor.

        Args:
            stdin: Stream the Answers are read from; ``sys.stdin`` if ``None``.
            stdout: Stream the matches and prompts go to; ``sys.stdout`` if ``None``.
        """
        self.stdin = stdin
        self.stdout = stdout

    def build_parser(self: Command, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("regex", help=_("regex.help"))
        parser.add_argument("replace", help=_("replace.help"))
        parser.add_argument("targets", nargs="+", help=_("targets.help"))
        parser.add_argument(
            "-d", "--dot-all", action="store_true", help=_("dot-all.help")
        )
        parser.add_argument(
            "-i", "--ignore-case", action="store_true", help=_("ignore-case.help")
        )
        parser.add_argument(
            "-m", "--multiline", action="store_true", help=_("multiline.help")
        )
        # ponytail: shadows this subparser's parse_known_args (called by the root
        # parser's subparsers action) so flags may sit between Targets; relies on
        # parse_known_intermixed_args not calling parse_known_args (true on 3.15).
        parser.parse_known_args = parser.parse_known_intermixed_args
        return parser

    def get_description(self: Command) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self: Command, args: Namespace) -> None:
        """Entry point for the Command.

        Prompts for each Match file by file and writes each file right after
        its last Decision, so earlier files keep their changes if the user quits.
        """
        stdin = self.stdin or sys.stdin
        stdout = self.stdout or sys.stdout
        flags = re.NOFLAG
        if args.dot_all:
            flags |= re.DOTALL
        if args.ignore_case:
            flags |= re.IGNORECASE
        if args.multiline:
            flags |= re.MULTILINE
        try:
            pattern = compile_pattern(args.regex, args.replace, flags)
        except InteractiveReplaceError as error:
            logger.error(str(error))
            sys.exit(1)

        found = discover([Path(target) for target in args.targets], SUFFIXES)
        for path in found.missing:
            logger.error(_("error.target-missing").format(path=path))
        if found.missing:
            sys.exit(1)
        for path in found.skipped:
            logger.warning(_("warning.unsupported").format(path=path))
        if not found.files:
            logger.warning(_("warning.no-files"))
            return

        markers = markers_for(stdout)
        read_error = write_error = any_match = False
        stop = None
        files_written = total_accepted = 0
        for path in found.files:
            logger.debug(_("debug.file").format(path=path))
            try:
                text, bom = read_file(path)
            except InteractiveReplaceError as error:
                logger.error(str(error))
                read_error = True
                continue
            matches = list(pattern.finditer(text))
            if not matches:
                continue
            any_match = True
            expansions = [match.expand(args.replace) for match in matches]
            write_out(stdout, _("header").format(path=path, count=len(matches)) + "\n")

            def ask(k: int, text=text, matches=matches, expansions=expansions) -> str:
                """Show Match ``k`` and return the Answer."""
                write_out(
                    stdout,
                    render_match(
                        text,
                        matches[k],
                        expansions[k],
                        index=k + 1,
                        total=len(matches),
                        markers=markers,
                    ),
                )
                return read_answer(stdin, stdout)

            accepted, stop = decide(len(matches), ask)
            new = apply_decisions(text, matches, expansions, accepted)
            if new != text:
                try:
                    write_file(path, new, bom=bom)
                except InteractiveReplaceError as error:
                    logger.error(str(error))
                    write_error = True
                    break
                count = sum(accepted)
                logger.info(_("info.file-written").format(path=path, count=count))
                files_written += 1
                total_accepted += count
            if stop:
                break

        if not any_match and not write_error:
            logger.warning(_("warning.no-match"))
        logger.info(_("info.summary").format(files=files_written, count=total_accepted))
        if stop == "interrupt":
            logger.warning(_("warning.interrupted"))
        if write_error:
            sys.exit(1)
        if stop == "interrupt":
            sys.exit(130)
        if read_error:
            sys.exit(1)
