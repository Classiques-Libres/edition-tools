# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Find-unusual-character Command."""

import logging
from argparse import ArgumentParser, Namespace

from classiques_libres_tools.commands.command import Command, register_command
from classiques_libres_tools.i18n import I18n

# Configure logging
logger = logging.getLogger(__name__)
# Configure i18n translations
t = I18n("find-unusual-characters", None)
_ = t.gettranslation


@register_command("find-unusual-characters")
class FindUnusualCharacter(Command):
    """Find-unusual-character Command."""

    def __init__(self):
        """Constructor."""

    def build_parser(self: Command, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("-t", help="SUB1: t arg consuming option")
        parser.add_argument("-u", help="SUB1: u narg=* arg", nargs="*")
        return parser

    def get_description(self: Command) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self: Command, args: Namespace) -> None:
        """Entry point for the Command."""
        print(args)
