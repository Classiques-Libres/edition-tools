# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Typogrify Command.

Adapted from ``se typogrify`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/typogrify.py``).
"""

import logging
from argparse import ArgumentParser, Namespace
from pathlib import Path

from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.commands.clef_command import (
    ClefCommand,
    exit_on_error,
    register_command,
)
from edition_tools.i18n import I18n
from edition_tools.lib.batch import (
    discover_files,
    transform_files,
    write_changed,
)
from edition_tools.lib.typographer import typogrify_tree

# Configure logging
_logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "typogrify"
t = I18n(NS, None)
_ = t.gettranslation

SUFFIXES = frozenset({".xhtml"})


@register_command("typogrify")
class Typogrify(ClefCommand):
    """Typogrify Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("targets", nargs="+", help=_("targets.help"))
        parser.add_argument(
            "-n", "--no-quotes", action="store_true", help=_("no-quotes.help")
        )
        return parser

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command.

        Processes every file in memory first, then writes only the changed
        ones, so an error never leaves a file rewritten.
        """
        files = self.validate_arguments(args)
        if not files:
            return
        quotes = not args.no_quotes

        def transform(tree: LxmlElementTree, path: Path) -> bool:
            """Typogrify one parsed file in place."""
            return typogrify_tree(tree, path=path, quotes=quotes)

        with exit_on_error(_logger):
            outputs = transform_files(files, transform, ns=NS, log=_logger)
            rewritten = write_changed(outputs, ns=NS)
        for path in rewritten:
            _logger.info(_("info.file-typogrified").format(path=path))
        if not rewritten:
            _logger.info(_("info.no-change"))

    def validate_arguments(self, args: Namespace) -> list[Path]:
        """Discover the requested XHTML files."""
        with exit_on_error(_logger):
            return discover_files(args.targets, ns=NS, suffixes=SUFFIXES)
