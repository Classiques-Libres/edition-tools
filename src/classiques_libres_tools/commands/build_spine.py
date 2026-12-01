# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build Spine Command.

Adapted from ``se build-spine`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/build_spine.py``).
"""

import logging
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from lxml import etree

from classiques_libres_tools.commands.command import Command, register_command
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import format_tree, parse_markup, read_text
from classiques_libres_tools.lib.errors import DraftBuilderError
from classiques_libres_tools.lib.opf_project import (
    OPF_NAMESPACE,
    content_files,
    load_project,
    replace_or_insert,
    write_changed,
)
from classiques_libres_tools.lib.spine_generator import generate_spine

# Configure logging
logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build-spine"
t = I18n(NS, None)
_ = t.gettranslation

_OPF = f"{{{OPF_NAMESPACE}}}"


def _splice(package: etree._Element, spine: etree._Element) -> None:
    """Put the generated spine into the package, keeping existing attributes.

    The new ``spine`` takes the attributes of the first replaced ``spine``, and
    each new ``itemref`` the non-``idref`` attributes of an existing ``itemref``
    with the same ``idref`` (Req 9.5).
    """
    old = package.find(f"{_OPF}spine")
    if old is not None:
        for name, value in old.attrib.items():
            spine.set(name, value)
        previous = {}
        for itemref in package.iterfind(f"{_OPF}spine/{_OPF}itemref"):
            previous.setdefault(itemref.get("idref"), itemref)
        for itemref in spine:
            existing = previous.get(itemref.get("idref"))
            if existing is not None:
                for name, value in existing.attrib.items():
                    if name != "idref":
                        itemref.set(name, value)
    replace_or_insert(package, "spine", spine, after=("manifest", "metadata"))


@register_command("build-spine")
class BuildSpine(Command):
    """Build Spine Command."""

    def __init__(self):
        """Constructor."""

    def build_parser(self: Command, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("directories", nargs="+", help=_("directories.help"))
        parser.add_argument(
            "-s", "--stdout", action="store_true", help=_("stdout.help")
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(build_spine_parser=parser)
        return parser

    def get_description(self: Command) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self: Command, args: Namespace) -> None:
        """Entry point for the Command.

        Generates every spine in memory first, then writes the changed package
        files, so an error never leaves a file rewritten.
        """
        # dict keys dedupe while keeping the order given
        directories = list(dict.fromkeys(Path(d) for d in args.directories))
        if args.stdout and len(directories) > 1:
            args.build_spine_parser.error(_("error.stdout-multiple-directories"))
        missing = [path for path in directories if not path.is_dir()]
        for path in missing:
            logger.error(_("error.directory-missing").format(path=path))
        if missing:
            sys.exit(1)
        queued: list[tuple[Path, etree._ElementTree]] = []
        try:
            for directory in directories:
                logger.debug(_("debug.directory").format(path=directory))
                project = load_project(directory, ns=NS)
                files = []
                for path in content_files(
                    project.content_dir, exclude=project.metadata_path
                ):
                    if path.suffix == ".xhtml":
                        text, _data = read_text(path, ns=NS)
                        files.append((path, parse_markup(text, path=path, ns=NS)))
                spine = generate_spine(files)
                if args.stdout:
                    output = format_tree(
                        etree.ElementTree(spine), path=directory, ns=NS
                    )
                    sys.stdout.write(output.rstrip("\n") + "\n")
                    return
                _splice(project.metadata_tree.getroot(), spine)
                queued.append((project.metadata_path, project.metadata_tree))
            rewritten = write_changed(queued, ns=NS)
        except DraftBuilderError as error:
            logger.error(str(error))
            sys.exit(1)
        for path in rewritten:
            logger.info(_("info.file-built").format(path=path))
        if not rewritten:
            logger.info(_("info.no-change"))
