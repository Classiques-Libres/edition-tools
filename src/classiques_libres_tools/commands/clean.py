# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Clean Command."""

import logging
from argparse import ArgumentParser, Namespace

from classiques_libres_tools.commands.command import Command, register_command
from classiques_libres_tools.i18n import I18n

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
        parser.add_argument("-t", help="test argument")
        return parser

    def get_description(self: Command) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self: Command, args: Namespace) -> None:
        """Entry point for the Command."""
        logger.info(args)
