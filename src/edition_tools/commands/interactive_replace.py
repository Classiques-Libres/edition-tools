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

from edition_tools.commands.clef_command import (
    ClefCommand,
    exit_on_error,
    register_command,
)
from edition_tools.i18n import I18n
from edition_tools.lib.batch import discover_files
from edition_tools.lib.errors import InteractiveReplaceError
from edition_tools.lib.interactive_replacer import (
    NS,
    ReviewRun,
    compile_pattern,
    markers_for,
    review_file,
)

# Configure logging
_logger = logging.getLogger(__name__)
# Configure i18n translations
t = I18n(NS, None)
_ = t.gettranslation

SUFFIXES = frozenset({".xhtml"})


def _flags(args: Namespace) -> re.RegexFlag:
    """Return the ``re`` flags selected on the command line."""
    flags = re.NOFLAG
    if args.dot_all:
        flags |= re.DOTALL
    if args.ignore_case:
        flags |= re.IGNORECASE
    if args.multiline:
        flags |= re.MULTILINE
    return flags


@register_command("interactive-replace")
class InteractiveReplace(ClefCommand):
    """Interactive-replace Command."""

    def __init__(self, stdin: TextIO | None = None, stdout: TextIO | None = None):
        """Constructor.

        Args:
            stdin: Stream the Answers are read from; ``sys.stdin`` if ``None``.
            stdout: Stream the matches and prompts go to; ``sys.stdout`` if ``None``.
        """
        self.stdin = stdin
        self.stdout = stdout

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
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

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command.

        Prompts for each Match file by file and writes each file right after
        its last Decision, so earlier files keep their changes if the user quits.
        """
        pattern, files = self.validate_arguments(args)
        if not files:
            return
        stdin = self.stdin or sys.stdin
        stdout = self.stdout or sys.stdout
        run = ReviewRun(markers=markers_for(stdout))
        for path in files:
            _logger.debug(_("debug.file").format(path=path))
            if review_file(path, pattern, args.replace, run, stdin, stdout):
                break

        if not run.any_match and not run.write_error:
            _logger.warning(_("warning.no-match"))
        _logger.info(
            _("info.summary").format(files=run.files_written, count=run.total_accepted)
        )
        if run.stop == "interrupt":
            _logger.warning(_("warning.interrupted"))
        if run.write_error:
            sys.exit(1)
        if run.stop == "interrupt":
            sys.exit(130)
        if run.read_error:
            sys.exit(1)

    def validate_arguments(self, args: Namespace) -> tuple[re.Pattern[str], list[Path]]:
        """Validate the expression and replacement and discover target files."""
        try:
            pattern = compile_pattern(args.regex, args.replace, _flags(args))
        except InteractiveReplaceError as error:
            _logger.error(str(error))
            sys.exit(1)
        with exit_on_error(_logger):
            files = discover_files(args.targets, ns=NS, suffixes=SUFFIXES)
        return pattern, files
