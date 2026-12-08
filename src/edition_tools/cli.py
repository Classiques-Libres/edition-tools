# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Entry Module for the Classiques Libres Tools."""

import logging
from argparse import ArgumentParser

import edition_tools.commands.clef_command as registry
from edition_tools.commands import *  # noqa: F403
from edition_tools.i18n import I18n
from edition_tools.logging import configure_basic_logging
from edition_tools.version import get_version_string

# Configure logging
configure_basic_logging()
_logger = logging.getLogger(__name__)
# Configure i18n translations
t = I18n("cli", None)
_ = t.gettranslation


def build_parser() -> ArgumentParser:
    """Builds the ArgumentParser for the CLI tool."""
    parser = ArgumentParser(
        description=_("description"), epilog=_("epilog"), add_help=False
    )
    parser.add_argument("-h", "--help", help=_("help.help"), action="help")
    parser.add_argument(
        "-V",
        "--version",
        help=_("version.help"),
        action="version",
        version=f"Classiques Libres CLI Version {get_version_string()}",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-v", "--verbose", help=_("verbose.help"), action="store_true")
    group.add_argument("-q", "--quiet", help=_("quiet.help"), action="store_true")
    sub_parsers = parser.add_subparsers(help=_("commands"), dest="command")
    sorted_cmds = dict(sorted(registry.CMD_REGISTRY.items()))
    for name, cls in sorted_cmds.items():
        command = cls()
        cmd_parser = sub_parsers.add_parser(
            name,
            help=command.get_description(short=True),
            description=command.get_description(short=False),
        )
        command.build_parser(cmd_parser)
    return parser


def main() -> None:
    """Entry point for the Classiques Libres Tools CLI."""
    parser = build_parser()
    args = parser.parse_args()
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    if args.quiet:
        logging.getLogger().setLevel(logging.WARNING)
    if (args.command is not None) and (args.command != ""):
        _logger.debug(f"Calling Command: {args.command}")
        registry.CMD_REGISTRY[args.command]().main(args)
    else:
        _logger.debug("No Command called")
        parser.print_help()


if __name__ == "__main__":
    main()
