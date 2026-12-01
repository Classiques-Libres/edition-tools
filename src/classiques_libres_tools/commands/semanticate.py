# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Semanticate Command.

Adapted from ``se semanticate`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/semanticate.py``).
"""

import logging
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from classiques_libres_tools.commands.command import Command, register_command
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.batch import discover_files, write_changed
from classiques_libres_tools.lib.cleaner import format_tree, parse_markup, read_text
from classiques_libres_tools.lib.errors import (
    DraftBuilderError,
    SemanticateError,
)
from classiques_libres_tools.lib.semanticator import is_ignored, semanticate_tree

# Configure logging
logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "semanticate"
t = I18n(NS, None)
_ = t.gettranslation

SUFFIXES = frozenset({".xhtml"})


def _process(path: Path) -> tuple[bytes, bytes] | None:
    """Read, parse, semanticate and format one file in memory.

    Args:
        path: The ``.xhtml`` file.

    Returns:
        ``(new bytes, bytes on disk)`` if the file changed, else ``None``
        (also for an Ignored_File, which is left unwritten).

    Raises:
        DraftBuilderError: The file cannot be read, parsed, semanticated or
            formatted.
    """
    text, data = read_text(path, ns=NS)
    tree = parse_markup(text, path=path, ns=NS)
    if is_ignored(tree):
        logger.debug(_("debug.skip-ignored").format(path=path))
        return None
    if not semanticate_tree(tree, path=path):
        return None
    try:
        output = format_tree(tree, path=path, ns=NS)
    except DraftBuilderError as error:
        raise SemanticateError(str(error)) from error
    return output.encode("utf-8"), data


@register_command("semanticate")
class Semanticate(Command):
    """Semanticate Command."""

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

        Processes every file in memory first, then writes only the changed
        ones, so an error never leaves a file rewritten.
        """
        files = discover_files(args.targets, _, SUFFIXES)
        if not files:
            return
        outputs: list[tuple[Path, bytes, bytes]] = []
        try:
            for path in files:
                logger.debug(_("debug.file").format(path=path))
                result = _process(path)
                if result is not None:
                    outputs.append((path, *result))
        except DraftBuilderError as error:
            logger.error(str(error))
            sys.exit(1)
        rewritten = write_changed(outputs, _, NS)
        for path in rewritten:
            logger.info(_("info.file-semanticated").format(path=path))
        if not rewritten:
            logger.info(_("info.no-change"))
