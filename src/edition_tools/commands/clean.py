# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Clean Command.

Adapted from ``se clean`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/clean.py``).
"""

import logging
from argparse import ArgumentParser, Namespace
from pathlib import Path

from edition_tools.commands.clef_command import (
    ClefCommand,
    exit_on_error,
    register_command,
)
from edition_tools.i18n import I18n
from edition_tools.lib.batch import discover_files, read_files, write_changed
from edition_tools.lib.cleaner import format_text

# Configure logging
_logger = logging.getLogger(__name__)
# Configure i18n translations
t = I18n("clean", None)
_ = t.gettranslation


@register_command("clean")
class Clean(ClefCommand):
    """Clean Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("targets", nargs="+", help=_("targets.help"))
        return parser

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command.

        Reads every file, then formats every file, then writes only the changed
        ones, so a read or format error never leaves a file rewritten.
        """
        files = self.validate_arguments(args)
        if not files:
            return
        with exit_on_error(_logger):
            # list() first: every file is read before any is formatted.
            read = list(read_files(files, ns="clean", log=_logger))
            outputs = [
                (path, format_text(path, text).encode("utf-8"), data)
                for path, text, data in read
            ]
            rewritten = write_changed(outputs, ns="clean")
        for path in rewritten:
            _logger.info(_("info.file-cleaned").format(path=path))

    def validate_arguments(self, args: Namespace) -> list[Path]:
        """Discover the requested files."""
        with exit_on_error(_logger):
            return discover_files(args.targets, ns="clean")
