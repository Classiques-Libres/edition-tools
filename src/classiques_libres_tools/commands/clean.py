# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Clean Command.

Adapted from ``se clean`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/clean.py``).
"""

import logging
import sys
from argparse import ArgumentParser, Namespace

from classiques_libres_tools.commands.command import Command, register_command
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.batch import discover_files, write_changed
from classiques_libres_tools.lib.cleaner import format_text, read_text
from classiques_libres_tools.lib.errors import DraftBuilderError

# Configure logging
logger = logging.getLogger(__name__)
# Configure i18n translations
t = I18n("clean", None)
_ = t.gettranslation


@register_command("clean")
class Clean(Command):
    """Clean Command."""

    def __init__(self):
        """Constructor."""

    def build_parser(self: Command, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("targets", nargs="+", help=_("targets.help"))
        return parser

    def get_description(self: Command) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self: Command, args: Namespace) -> None:
        """Entry point for the Command.

        Reads every file, then formats every file, then writes only the changed
        ones, so a read or format error never leaves a file rewritten.
        """
        files = discover_files(args.targets, _)
        if not files:
            return

        try:
            read = []
            for path in files:
                logger.debug(_("debug.file").format(path=path))
                read.append((path, *read_text(path)))
            outputs = [
                (path, format_text(path, text).encode("utf-8"), data)
                for path, text, data in read
            ]
        except DraftBuilderError as error:
            logger.error(str(error))
            sys.exit(1)

        for path in write_changed(outputs, _, "clean"):
            logger.info(_("info.file-cleaned").format(path=path))
