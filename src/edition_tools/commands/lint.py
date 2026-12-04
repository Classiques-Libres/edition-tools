# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Lint Command.

Adapted from ``se lint`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/lint.py``).
"""

import logging
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from edition_tools.commands.command import Command, register_command
from edition_tools.i18n import I18n
from edition_tools.lib import lint_ignore, lint_report, linter, opf_project
from edition_tools.lib.errors import DraftBuilderError

# Configure logging
_logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "lint"
t = I18n(NS, None)
_ = t.gettranslation


@register_command("lint")
class Lint(Command):
    """Lint Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("directories", nargs="+", help=_("directories.help"))
        parser.add_argument(
            "-a", "--allow", action="append", default=[], help=_("allow.help")
        )
        parser.add_argument(
            "-s",
            "--skip-lint-ignore",
            action="store_true",
            help=_("skip-lint-ignore.help"),
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(command_parser=parser)
        return parser

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command.

        Each directory is independent: a failure is logged and the others still
        run. The exit status is 1 if any directory failed or kept a message.
        """
        if args.allow and args.skip_lint_ignore:
            args.command_parser.error(_("error.allow-and-skip"))
        codes = linter.known_codes()
        for code in args.allow:
            if code not in codes:
                args.command_parser.error(_("error.unknown-code").format(code=code))
        # dict keys dedupe while keeping the order given
        directories = list(dict.fromkeys(Path(d) for d in args.directories))
        verbose = getattr(args, "verbose", False)
        failed = found = False
        for directory in directories:
            if not directory.is_dir():
                _logger.error(_("error.directory-missing").format(path=directory))
                failed = True
                continue
            try:
                messages = _lint(directory, args, codes)
            except (DraftBuilderError, OSError) as error:
                _logger.error(
                    _("error.directory-failed").format(path=directory, reason=error)
                )
                failed = True
                continue
            found = found or bool(messages)
            if verbose or (messages and len(directories) > 1):
                sys.stdout.write(f"{directory}\n")
            if messages:
                sys.stdout.write(lint_report.format_messages(messages) + "\n")
            elif verbose:
                sys.stdout.write(_("info.ok") + "\n")
        if status := lint_report.exit_status(failed, found):
            sys.exit(status)


def _lint(
    directory: Path, args: Namespace, codes: frozenset[str]
) -> list[linter.LintMessage]:
    """Lint one directory and apply its Ignore_File.

    Raises:
        DraftBuilderError: The directory cannot be loaded.
    """
    messages = linter.lint_project(directory, ns=NS)
    if args.skip_lint_ignore:
        return messages
    rules, extra = lint_ignore.load_ignore_file(directory, known_codes=codes, ns=NS)
    content_dir = opf_project.load_project(directory, ns=NS).content_dir
    kept, unused = lint_ignore.apply_ignore_rules(
        messages, rules, allow=args.allow, content_dir=content_dir, ns=NS
    )
    return kept + extra + unused
