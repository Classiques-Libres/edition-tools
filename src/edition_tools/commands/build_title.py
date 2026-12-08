# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build-title Command.

Adapted from ``se build-title`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/build_title.py``).
"""

import logging
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from edition_tools.commands.clef_command import (
    ClefCommand,
    exit_on_error,
    register_command,
)
from edition_tools.i18n import I18n
from edition_tools.lib.batch import (
    discover_files,
    log_rewritten,
    read_files,
    write_changed,
)
from edition_tools.lib.errors import (
    DraftBuilderError,
    ReportedError,
)
from edition_tools.lib.title_generator import process_title

# Configure logging
_logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build-title"
t = I18n(NS, None)
_ = t.gettranslation

SUFFIXES = frozenset({".xhtml"})


@register_command("build-title")
class BuildTitle(ClefCommand):
    """Build-title Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("targets", nargs="+", help=_("targets.help"))
        parser.add_argument(
            "-s", "--stdout", action="store_true", help=_("stdout.help")
        )
        parser.add_argument(
            "-n", "--no-newline", action="store_true", help=_("no-newline.help")
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(command_parser=parser)
        return parser

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command.

        Computes every file in memory first, then writes only the changed
        ones, so an error never leaves a file rewritten.
        """
        files = self.validate_arguments(args)
        if not files:
            return
        outputs: list[tuple[Path, bytes, bytes]] = []
        with exit_on_error(_logger):
            try:
                for path, text, data in read_files(files, ns=NS, log=_logger):
                    title, encoded = process_title(path, text, data, stdout=args.stdout)
                    if args.stdout:
                        sys.stdout.write(title + ("" if args.no_newline else "\n"))
                    elif encoded is not None:
                        outputs.append((path, encoded, data))
            except DraftBuilderError as error:
                if not outputs:
                    raise
                # ponytail: historical quirk kept by code-quality-refactor; a compute
                # error after a changed file also logs warning.none-rewritten. Fix in
                # its own bugfix.
                _logger.error(str(error))
                log_rewritten([], ns=NS, log=_logger)
                raise ReportedError from error
            rewritten = write_changed(outputs, ns=NS, log=_logger)
        for path in rewritten:
            _logger.info(_("info.file-built").format(path=path))
        if not rewritten and not args.stdout:
            _logger.info(_("info.no-change"))

    def validate_arguments(self, args: Namespace) -> list[Path]:
        """Validate output options and discover the requested XHTML files."""
        parser = args.command_parser
        if args.no_newline and not args.stdout:
            parser.error(_("error.no-newline-without-stdout"))
        with exit_on_error(_logger):
            files = discover_files(args.targets, ns=NS, suffixes=SUFFIXES)
        if args.stdout and len(files) > 1:
            parser.error(_("error.stdout-multiple-files"))
        return files
