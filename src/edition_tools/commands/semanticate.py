# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Semanticate Command.

Adapted from ``se semanticate`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/semanticate.py``).
"""

import logging
from argparse import ArgumentParser, Namespace
from pathlib import Path

from lxml import etree

from edition_tools.commands.command import (
    Command,
    exit_on_error,
    register_command,
)
from edition_tools.i18n import I18n
from edition_tools.lib.batch import (
    discover_files,
    transform_files,
    write_changed,
)
from edition_tools.lib.semanticator import is_ignored, semanticate_tree

# Configure logging
_logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "semanticate"
t = I18n(NS, None)
_ = t.gettranslation

SUFFIXES = frozenset({".xhtml"})


def _semanticate(tree: etree._ElementTree, path: Path) -> bool:
    """Semanticate one parsed file in place; an Ignored_File is left unchanged.

    Returns:
        Whether the tree changed.

    Raises:
        SemanticateError: The ``epub`` prefix is bound to another namespace.
    """
    if is_ignored(tree):
        _logger.debug(_("debug.skip-ignored").format(path=path))
        return False
    return semanticate_tree(tree, path=path)


@register_command("semanticate")
class Semanticate(Command):
    """Semanticate Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("targets", nargs="+", help=_("targets.help"))
        return parser

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command.

        Processes every file in memory first, then writes only the changed
        ones, so an error never leaves a file rewritten.
        """
        with exit_on_error(_logger):
            files = discover_files(args.targets, ns=NS, suffixes=SUFFIXES)
            if not files:
                return
            outputs = transform_files(files, _semanticate, ns=NS, log=_logger)
            rewritten = write_changed(outputs, ns=NS)
        for path in rewritten:
            _logger.info(_("info.file-semanticated").format(path=path))
        if not rewritten:
            _logger.info(_("info.no-change"))
