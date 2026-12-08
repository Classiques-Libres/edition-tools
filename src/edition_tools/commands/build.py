# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build Command.

Adapted from ``se build`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/build.py``).
"""

import logging
import os
import sys
from argparse import ArgumentParser, Namespace
from collections.abc import Mapping, Sequence
from pathlib import Path

from edition_tools.commands.clef_command import ClefCommand, register_command
from edition_tools.i18n import I18n
from edition_tools.lib import (
    epub_builder,
    external_validators,
)
from edition_tools.lib.build_runner import BuildOptions, BuildRun
from edition_tools.lib.command_runner import (
    CommandRunner,
    SubprocessCommandRunner,
)
from edition_tools.lib.errors import DraftBuilderError, ReportedError

# Configure logging
_logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build"
t = I18n(NS, None)
_ = t.gettranslation

DEFAULT_TIMEOUT = 600


@register_command("build")
class Build(ClefCommand):
    """Build Command."""

    def __init__(self, runner: CommandRunner | None = None) -> None:
        """Create the Command.

        Args:
            runner: The Command_Runner for external validators (tests inject a
                fake one); the real subprocess runner by default.
        """
        super().__init__()
        self.runner = runner or SubprocessCommandRunner()

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("directories", nargs="+", help=_("directories.help"))
        parser.add_argument("-o", "--output-dir", type=Path, help=_("output-dir.help"))
        parser.add_argument("-c", "--check", action="store_true", help=_("check.help"))
        parser.add_argument(
            "-y", "--check-only", action="store_true", help=_("check-only.help")
        )
        parser.add_argument("-p", "--proof", action="store_true", help=_("proof.help"))
        parser.add_argument(
            "--epubcheck", action="store_true", help=_("epubcheck.help")
        )
        parser.add_argument("--nu", action="store_true", help=_("nu.help"))
        parser.add_argument("--ace", action="store_true", help=_("ace.help"))
        parser.add_argument(
            "--check-external", action="store_true", help=_("check-external.help")
        )
        parser.add_argument(
            "--external-timeout",
            default=str(DEFAULT_TIMEOUT),
            metavar="SECONDS",
            help=_("external-timeout.help"),
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(command_parser=parser)
        return parser

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command.

        Each directory is independent: a failure is logged and the others still
        run. The exit status is 1 if anything failed, 2 for a usage error.
        """
        tools, executables, timeout, timestamp, directories = self.validate_arguments(
            args
        )
        options = BuildOptions(args.check, args.check_only, args.proof, args.output_dir)
        run = BuildRun(options, tools, executables, timeout, timestamp, self.runner)
        for directory in directories:
            report = run.process(directory)
            if report and len(directories) > 1:
                sys.stdout.write(f"{directory}\n")
            for block in report:
                sys.stdout.write(block + "\n")
        if run.failed:
            sys.exit(1)

    def validate_arguments(
        self, args: Namespace
    ) -> tuple[Sequence[str], Mapping[str, Path], int, int, list[Path]]:
        """Validate options and resolve external tools and build settings."""
        parser = args.command_parser
        if args.check_only:
            for flag, given in (
                ("--check", args.check),
                ("--proof", args.proof),
                ("--output-dir", args.output_dir is not None),
            ):
                if given:
                    parser.error(_("error.check-only-conflict").format(option=flag))
        value = args.external_timeout
        if not (value.isascii() and value.isdecimal() and int(value) > 0):
            parser.error(_("error.invalid-external-timeout").format(value=value))
        timeout = int(value)

        tools = external_validators.selected(args)
        try:
            executables = external_validators.resolve_all(tools, ns=NS) if tools else {}
        except ReportedError:
            sys.exit(1)
        building = not (args.check_only and not tools)
        try:
            timestamp = (
                epub_builder.release_timestamp(os.environ, ns=NS) if building else 0
            )
        except DraftBuilderError as error:
            _logger.error(str(error))
            sys.exit(1)

        directories = list(dict.fromkeys(Path(d) for d in args.directories))
        return tools, executables, timeout, timestamp, directories
