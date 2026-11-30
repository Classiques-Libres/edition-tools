# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Entry Module for the Classiques Libres Tools."""

import logging
from argparse import ArgumentParser

import classiques_libres_tools.commands.command as registry
from classiques_libres_tools.commands import *  # noqa: F403
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.logging import configure_basic_logging
from classiques_libres_tools.version import get_version_string

# Configure logging
configure_basic_logging()
logger = logging.getLogger(__name__)
# Configure i18n translations
t = I18n("cli", None)
_ = t.gettranslation


def build_parser() -> ArgumentParser:
    """Builds the ArgumentParser for the CLI tool."""
    parser = ArgumentParser(
        description=_("description"), epilog=_("epilog"), add_help=False
    )
    parser.add_argument("-h", "--help", help=_("help.help"), action="help")
    parser.add_argument("-V", "--version", help=_("version.help"), action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("-v", "--verbose", help=_("verbose.help"), action="store_true")
    group.add_argument("-q", "--quiet", help=_("quiet.help"), action="store_true")
    sub_parsers = parser.add_subparsers(help="Commands", dest="command")
    sorted_cmds = dict(sorted(registry.CMD_REGISTRY.items()))
    for command, cls in sorted_cmds.items():
        desc: str = cls().get_description()
        cmd_parser = sub_parsers.add_parser(command, help=desc)
        cls().build_parser(cmd_parser)
    return parser


def main() -> None:
    """Entry point for the Classiques Libres Tools CLI."""
    parser = build_parser()
    args = parser.parse_args()
    if args.version:
        logger.info(f"Classiques Libres CLI Version {get_version_string()}")
        return
    if args.verbose:
        logging.getLogger().setLevel(logging.DEBUG)
    if args.quiet:
        logging.getLogger().setLevel(logging.WARNING)
    if (args.command is not None) and (args.command != ""):
        logger.debug(f"Calling Command: {args.command}")
        registry.CMD_REGISTRY[args.command]().main(args)
    else:
        logger.debug("No Command called")
        parser.print_help()


if __name__ == "__main__":
    main()
