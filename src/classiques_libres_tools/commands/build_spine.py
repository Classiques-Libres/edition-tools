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
from functools import partial
from pathlib import Path

from lxml import etree

from classiques_libres_tools.commands.command import (
    Command,
    register_command,
    run_projects,
)
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import format_tree, parse_markup
from classiques_libres_tools.lib.files import read_text
from classiques_libres_tools.lib.opf_project import (
    content_files,
    load_project,
    replace_or_insert,
)
from classiques_libres_tools.lib.spine_generator import generate_spine
from classiques_libres_tools.lib.xhtml import OPF_NAMESPACE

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

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("directories", nargs="+", help=_("directories.help"))
        parser.add_argument(
            "-s", "--stdout", action="store_true", help=_("stdout.help")
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(command_parser=parser)
        return parser

    def get_description(self) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command."""
        run_projects(args, partial(_build, stdout=args.stdout), ns=NS, logger=logger)


def _build(directory: Path, *, stdout: bool) -> tuple[Path, etree._ElementTree] | None:
    """Generate the spine of one project and splice it into its package.

    Returns:
        ``(package path, package tree)`` to write, or None after printing the
        spine (``--stdout``).
    """
    project = load_project(directory, ns=NS)
    files = []
    for path in content_files(project.content_dir, exclude=project.metadata_path):
        if path.suffix == ".xhtml":
            text, _data = read_text(path, ns=NS)
            files.append((path, parse_markup(text, path=path, ns=NS)))
    spine = generate_spine(files)
    if stdout:
        output = format_tree(etree.ElementTree(spine), path=directory, ns=NS)
        sys.stdout.write(output.rstrip("\n") + "\n")
        return None
    _splice(project.metadata_tree.getroot(), spine)
    return project.metadata_path, project.metadata_tree
