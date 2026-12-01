# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build Manifest Command.

Adapted from ``se build-manifest`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/build_manifest.py``).
"""

import logging
import sys
from argparse import ArgumentParser, Namespace
from pathlib import Path

from lxml import etree

from classiques_libres_tools.commands.command import Command, register_command
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import parse_markup, read_text
from classiques_libres_tools.lib.errors import DraftBuilderError
from classiques_libres_tools.lib.manifest_generator import generate_manifest
from classiques_libres_tools.lib.opf_project import (
    content_files,
    load_project,
    replace_or_insert,
    write_changed,
)

# Configure logging
logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build-manifest"
t = I18n(NS, None)
_ = t.gettranslation

PARSED_SUFFIXES = frozenset({".xhtml", ".xml"})


@register_command("build-manifest")
class BuildManifest(Command):
    """Build Manifest Command."""

    def __init__(self):
        """Constructor."""

    def build_parser(self: Command, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("directories", nargs="+", help=_("directories.help"))
        parser.add_argument(
            "-s", "--stdout", action="store_true", help=_("stdout.help")
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(build_manifest_parser=parser)
        return parser

    def get_description(self: Command) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self: Command, args: Namespace) -> None:
        """Entry point for the Command.

        Generates every manifest in memory first, then writes the changed
        package files, so an error never leaves a file rewritten.
        """
        # dict keys dedupe while keeping the order given
        directories = list(dict.fromkeys(Path(d) for d in args.directories))
        if args.stdout and len(directories) > 1:
            args.build_manifest_parser.error(_("error.stdout-multiple-directories"))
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
                    tree = None
                    if path.suffix in PARSED_SUFFIXES:
                        text, _data = read_text(path, ns=NS)
                        tree = parse_markup(text, path=path, ns=NS)
                    files.append((path, tree))
                manifest = generate_manifest(files, project.content_dir)
                if args.stdout:
                    etree.indent(manifest, space="\t")
                    print(etree.tostring(manifest, encoding="unicode"))
                    return
                etree.indent(manifest, space="\t", level=1)
                replace_or_insert(
                    project.metadata_tree.getroot(),
                    "manifest",
                    manifest,
                    after="metadata",
                    at_start=True,
                )
                queued.append((project.metadata_path, project.metadata_tree))
            rewritten = write_changed(queued, ns=NS)
        except DraftBuilderError as error:
            logger.error(str(error))
            sys.exit(1)
        for path in rewritten:
            logger.info(_("info.file-built").format(path=path))
        if not rewritten:
            logger.info(_("info.no-change"))
