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

from classiques_libres_tools.commands.command import Command, register_command
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import (
    discover,
    format_tree,
    parse_markup,
    read_text,
    replace_file,
)
from classiques_libres_tools.lib.errors import BuildError, DraftBuilderError
from classiques_libres_tools.lib.language_tag import primary_subtag
from classiques_libres_tools.lib.template_strings import load_strings
from classiques_libres_tools.lib.title_generator import deduce_title

# Configure logging
logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build-title"
t = I18n(NS, None)
_ = t.gettranslation

SUFFIXES = frozenset({".xhtml"})
_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def _title_elements(root: etree._Element) -> list[etree._Element]:
    """Return every ``head/title`` element of the root (Title_Element)."""
    return root.xpath("*[local-name()='head']/*[local-name()='title']")  # type: ignore[return-value]


def _process(path: Path, *, stdout: bool) -> tuple[str, bytes | None, bytes]:
    """Deduce the title of one file and compute its new content in memory.

    Args:
        path: The ``.xhtml`` file.
        stdout: Whether the title is only printed (the file is not rewritten).

    Returns:
        ``(title, new bytes or None if unchanged, bytes on disk)``.

    Raises:
        DraftBuilderError: The file cannot be read, parsed, or has no title source.
    """
    text, data = read_text(path, ns=NS)
    tree = parse_markup(text, path=path, ns=NS)
    root = tree.getroot()
    lang = primary_subtag(root.get(_XML_LANG) or root.get("lang") or "")
    try:
        title = deduce_title(root, load_strings(lang), lang)
    except BuildError as error:
        raise BuildError(f"{path}: {error}") from error
    if not title:
        logger.warning(_("warning.title-not-found").format(path=path))
        return title, None, data
    elements = _title_elements(root)
    if not elements:
        logger.warning(_("warning.no-title-element").format(path=path))
    if stdout or not elements:
        return title, None, data
    for element in elements:
        for child in list(element):
            element.remove(child)
        element.text = title
    output = format_tree(tree, path=path, ns=NS).encode("utf-8")
    return title, (output if output != data else None), data


@register_command("build-title")
class BuildTitle(Command):
    """Build-title Command."""

    def __init__(self):
        """Constructor."""

    def build_parser(self: Command, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("targets", nargs="+", help=_("targets.help"))
        parser.add_argument(
            "-s", "--stdout", action="store_true", help=_("stdout.help")
        )
        parser.add_argument(
            "-n", "--no-newline", action="store_true", help=_("no-newline.help")
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(build_title_parser=parser)
        return parser

    def get_description(self: Command) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self: Command, args: Namespace) -> None:
        """Entry point for the Command.

        Computes every file in memory first, then writes only the changed
        ones, so an error never leaves a file rewritten.
        """
        parser = args.build_title_parser
        if args.no_newline and not args.stdout:
            parser.error(_("error.no-newline-without-stdout"))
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
        if args.stdout and len(found.files) > 1:
            parser.error(_("error.stdout-multiple-files"))
        outputs: list[tuple[Path, bytes]] = []
        rewritten: list[Path] = []
        try:
            for path in found.files:
                logger.debug(_("debug.file").format(path=path))
                title, encoded, _data = _process(path, stdout=args.stdout)
                if args.stdout:
                    sys.stdout.write(title + ("" if args.no_newline else "\n"))
                elif encoded is not None:
                    outputs.append((path, encoded))
            for path, encoded in outputs:
                replace_file(path, encoded, ns=NS)
                rewritten.append(path)
        except DraftBuilderError as error:
            logger.error(str(error))
            if outputs:
                if rewritten:
                    paths = ", ".join(str(path) for path in rewritten)
                    logger.warning(_("warning.rewritten").format(paths=paths))
                else:
                    logger.warning(_("warning.none-rewritten"))
            sys.exit(1)
        for path in rewritten:
            logger.info(_("info.file-built").format(path=path))
        if not rewritten and not args.stdout:
            logger.info(_("info.no-change"))
