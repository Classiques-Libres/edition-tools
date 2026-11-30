# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Typogrify Command.

Adapted from ``se typogrify`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/typogrify.py``).
"""

import logging
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from classiques_libres_tools.commands.command import Command, register_command
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import (
    discover,
    format_tree,
    parse_markup,
    read_text,
    replace_file,
)
from classiques_libres_tools.lib.errors import (
    CleanError,
    DraftBuilderError,
    TypogrifyError,
)
from classiques_libres_tools.lib.typographer import typogrify_tree

# Configure logging
logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "typogrify"
t = I18n(NS, None)
_ = t.gettranslation

SUFFIXES = frozenset({".xhtml"})


def _process(path: Path, *, quotes: bool) -> tuple[bytes, bytes] | None:
    """Read, parse, typogrify and format one file in memory.

    Args:
        path: The ``.xhtml`` file.
        quotes: Whether straight quotes are converted.

    Returns:
        ``(new bytes, bytes on disk)`` if the file changed, else ``None``.

    Raises:
        DraftBuilderError: The file cannot be read, parsed or formatted.
    """
    text, data = read_text(path, ns=NS)
    tree = parse_markup(text, path=path, ns=NS)
    if not typogrify_tree(tree, path=path, quotes=quotes):
        return None
    try:
        output = format_tree(tree, path=path, ns=NS)
    except DraftBuilderError as error:
        raise TypogrifyError(str(error)) from error
    return output.encode("utf-8"), data


@register_command("typogrify")
class Typogrify(Command):
    """Typogrify Command."""

    def __init__(self):
        """Constructor."""

    def build_parser(self: Command, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("targets", nargs="+", help=_("targets.help"))
        parser.add_argument(
            "-n", "--no-quotes", action="store_true", help=_("no-quotes.help")
        )
        return parser

    def get_description(self: Command) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self: Command, args: Namespace) -> None:
        """Entry point for the Command.

        Processes every file in memory first, then writes only the changed
        ones, so an error never leaves a file rewritten.
        """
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
        outputs: list[tuple[Path, bytes, bytes]] = []
        try:
            for path in found.files:
                logger.debug(_("debug.file").format(path=path))
                result = _process(path, quotes=not args.no_quotes)
                if result is not None:
                    outputs.append((path, *result))
        except DraftBuilderError as error:
            logger.error(str(error))
            sys.exit(1)
        rewritten: list[Path] = []
        try:
            for path, encoded, data in outputs:
                if encoded != data:
                    replace_file(path, encoded, ns=NS)
                    rewritten.append(path)
        except CleanError as error:
            logger.error(str(error))
            if rewritten:
                paths = ", ".join(str(path) for path in rewritten)
                logger.warning(_("warning.rewritten").format(paths=paths))
            else:
                logger.warning(_("warning.none-rewritten"))
            sys.exit(1)
        for path in rewritten:
            logger.info(_("info.file-typogrified").format(path=path))
        if not rewritten:
            logger.info(_("info.no-change"))
