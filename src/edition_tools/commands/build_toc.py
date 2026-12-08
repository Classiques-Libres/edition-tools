# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build ToC Command.

Adapted from ``se build-toc`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/build_toc.py``).
"""

import logging
from argparse import ArgumentParser, Namespace
from pathlib import Path

from edition_tools.commands.clef_command import (
    ClefCommand,
    register_command,
    run_projects,
    validate_projects,
)
from edition_tools.i18n import I18n
from edition_tools.lib.toc_generator import (
    build_project,
)
from edition_tools.lib.xhtml import (
    XHTML_NAMESPACE,
)

# Configure logging
_logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build-toc"
t = I18n(NS, None)
_ = t.gettranslation

_LI = f"{{{XHTML_NAMESPACE}}}li"
_OL = f"{{{XHTML_NAMESPACE}}}ol"
_NAV = f"{{{XHTML_NAMESPACE}}}nav"


@register_command("build-toc")
class BuildToc(ClefCommand):
    """Build ToC Command."""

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
        directories = self.validate_arguments(args)
        run_projects(
            directories, build_project, ns=NS, logger=_logger, stdout=args.stdout
        )

    def validate_arguments(self, args: Namespace) -> list[Path]:
        """Validate project directories and output options."""
        return validate_projects(args, ns=NS, logger=_logger)
