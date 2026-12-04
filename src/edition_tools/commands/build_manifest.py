# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build Manifest Command.

Adapted from ``se build-manifest`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/build_manifest.py``).
"""

import logging
from argparse import ArgumentParser, Namespace
from functools import partial
from pathlib import Path

from lxml import etree

from edition_tools.commands.command import (
    Command,
    register_command,
    run_projects,
)
from edition_tools.i18n import I18n
from edition_tools.lib.cleaner import parse_markup
from edition_tools.lib.files import read_text
from edition_tools.lib.manifest_generator import generate_manifest
from edition_tools.lib.opf_project import (
    content_files,
    load_project,
    replace_or_insert,
)

# Configure logging
_logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build-manifest"
t = I18n(NS, None)
_ = t.gettranslation

PARSED_SUFFIXES = frozenset({".xhtml", ".xml"})


@register_command("build-manifest")
class BuildManifest(Command):
    """Build Manifest Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("directories", nargs="+", help=_("directories.help"))
        parser.add_argument(
            "-s", "--stdout", action="store_true", help=_("stdout.help")
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(command_parser=parser)
        return parser

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command."""
        run_projects(args, partial(_build, stdout=args.stdout), ns=NS, logger=_logger)


def _build(directory: Path, *, stdout: bool) -> tuple[Path, etree._ElementTree] | None:
    """Generate the manifest of one project and splice it into its package.

    Returns:
        ``(package path, package tree)`` to write, or None after printing the
        manifest (``--stdout``).
    """
    project = load_project(directory, ns=NS)
    files = []
    for path in content_files(project.content_dir, exclude=project.metadata_path):
        tree = None
        if path.suffix in PARSED_SUFFIXES:
            text, _data = read_text(path, ns=NS)
            tree = parse_markup(text, path=path, ns=NS)
        files.append((path, tree))
    manifest = generate_manifest(files, project.content_dir)
    if stdout:
        etree.indent(manifest, space="\t")
        print(etree.tostring(manifest, encoding="unicode"))
        return None
    etree.indent(manifest, space="\t", level=1)
    replace_or_insert(
        project.metadata_tree.getroot(),
        "manifest",
        manifest,
        after="metadata",
        at_start=True,
    )
    return project.metadata_path, project.metadata_tree
