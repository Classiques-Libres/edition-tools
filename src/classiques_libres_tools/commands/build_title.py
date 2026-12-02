# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build-title Command.

Adapted from ``se build-title`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/build_title.py``).
"""

import logging
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from lxml import etree

from classiques_libres_tools.commands.command import (
    Command,
    exit_on_error,
    register_command,
)
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.batch import (
    discover_files,
    log_rewritten,
    read_files,
    write_changed,
)
from classiques_libres_tools.lib.cleaner import format_tree, parse_markup
from classiques_libres_tools.lib.errors import (
    BuildError,
    DraftBuilderError,
    ReportedError,
)
from classiques_libres_tools.lib.language_tag import primary_subtag
from classiques_libres_tools.lib.template_strings import load_strings
from classiques_libres_tools.lib.title_generator import deduce_title
from classiques_libres_tools.lib.xhtml import XML_LANG

# Configure logging
logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build-title"
t = I18n(NS, None)
_ = t.gettranslation

SUFFIXES = frozenset({".xhtml"})


def _title_elements(root: etree._Element) -> list[etree._Element]:
    """Return every ``head/title`` element of the root (Title_Element)."""
    return root.xpath("*[local-name()='head']/*[local-name()='title']")  # type: ignore[return-value]


def _process(
    path: Path, text: str, data: bytes, *, stdout: bool
) -> tuple[str, bytes | None]:
    """Deduce the title of one file and compute its new content in memory.

    Args:
        path: The ``.xhtml`` file.
        text: Its decoded text.
        data: Its bytes on disk.
        stdout: Whether the title is only printed (the file is not rewritten).

    Returns:
        ``(title, new bytes or None if unchanged)``.

    Raises:
        DraftBuilderError: The file cannot be parsed, or has no title source.
    """
    tree = parse_markup(text, path=path, ns=NS)
    root = tree.getroot()
    lang = primary_subtag(root.get(XML_LANG) or root.get("lang") or "")
    try:
        title = deduce_title(root, load_strings(lang), lang)
    except BuildError as error:
        raise BuildError(_("error.in-file").format(path=path, reason=error)) from error
    if not title:
        logger.warning(_("warning.title-not-found").format(path=path))
        return title, None
    elements = _title_elements(root)
    if not elements:
        logger.warning(_("warning.no-title-element").format(path=path))
    if stdout or not elements:
        return title, None
    for element in elements:
        for child in list(element):
            element.remove(child)
        element.text = title
    output = format_tree(tree, path=path, ns=NS).encode("utf-8")
    return title, (output if output != data else None)


@register_command("build-title")
class BuildTitle(Command):
    """Build-title Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("targets", nargs="+", help=_("targets.help"))
        parser.add_argument(
            "-s", "--stdout", action="store_true", help=_("stdout.help")
        )
        parser.add_argument(
            "-n", "--no-newline", action="store_true", help=_("no-newline.help")
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(command_parser=parser)
        return parser

    def get_description(self) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command.

        Computes every file in memory first, then writes only the changed
        ones, so an error never leaves a file rewritten.
        """
        parser = args.command_parser
        if args.no_newline and not args.stdout:
            parser.error(_("error.no-newline-without-stdout"))
        with exit_on_error(logger):
            files = discover_files(args.targets, ns=NS, suffixes=SUFFIXES)
        if not files:
            return
        if args.stdout and len(files) > 1:
            parser.error(_("error.stdout-multiple-files"))
        outputs: list[tuple[Path, bytes, bytes]] = []
        with exit_on_error(logger):
            try:
                for path, text, data in read_files(files, ns=NS, log=logger):
                    title, encoded = _process(path, text, data, stdout=args.stdout)
                    if args.stdout:
                        sys.stdout.write(title + ("" if args.no_newline else "\n"))
                    elif encoded is not None:
                        outputs.append((path, encoded, data))
            except DraftBuilderError as error:
                if not outputs:
                    raise
                # ponytail: historical quirk kept by code-quality-refactor; a compute
                # error after a changed file also logs warning.none-rewritten. Fix in
                # its own bugfix.
                logger.error(str(error))
                log_rewritten([], ns=NS, log=logger)
                raise ReportedError from error
            rewritten = write_changed(outputs, ns=NS, log=logger)
        for path in rewritten:
            logger.info(_("info.file-built").format(path=path))
        if not rewritten and not args.stdout:
            logger.info(_("info.no-change"))
