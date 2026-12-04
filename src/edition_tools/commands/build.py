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
import shutil
import sys
import tempfile
from argparse import ArgumentParser, Namespace
from collections.abc import Mapping, Sequence
from pathlib import Path

from edition_tools.commands.command import Command, register_command
from edition_tools.i18n import I18n
from edition_tools.lib import (
    epub_builder,
    external_validators,
    lint_ignore,
    lint_report,
    linter,
    opf_project,
)
from edition_tools.lib.command_runner import (
    CommandRunner,
    SubprocessCommandRunner,
)
from edition_tools.lib.errors import DraftBuilderError, ReportedError

# Configure logging
_logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build"
LINT_NS = "lint"
t = I18n(NS, None)
_ = t.gettranslation

DEFAULT_TIMEOUT = 600


@register_command("build")
class Build(Command):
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

        run = _Run(args, tools, executables, timeout, timestamp, self.runner)
        # dict keys dedupe while keeping the order given
        directories = list(dict.fromkeys(Path(d) for d in args.directories))
        for directory in directories:
            run.process(directory, header=len(directories) > 1)
        if run.failed:
            sys.exit(1)


class _Run:
    """State of one ``build`` run: options, collisions, output directory."""

    def __init__(
        self,
        args: Namespace,
        tools: Sequence[str],
        executables: Mapping[str, Path],
        timeout: int,
        timestamp: int,
        runner: CommandRunner,
    ) -> None:
        """Keep the parsed options and the resolved tools."""
        self.args = args
        self.tools = tools
        self.executables = executables
        self.timeout = timeout
        self.timestamp = timestamp
        self.runner = runner
        self.failed = False
        self.stems: dict[str, Path] = {}
        self.output_ready = False

    def process(self, directory: Path, *, header: bool) -> None:
        """Process one Target_Directory; log and record any failure."""
        _logger.debug(_("debug.directory").format(path=directory))
        if not directory.is_dir():
            _logger.error(_("error.directory-missing").format(path=directory))
            self.failed = True
            return
        report: list[str] = []
        try:
            self._process(directory, report)
        except (DraftBuilderError, OSError) as error:
            _logger.error(
                _("error.directory-failed").format(path=directory, reason=error)
            )
            self.failed = True
        if report and header:
            sys.stdout.write(f"{directory}\n")
        for block in report:
            sys.stdout.write(block + "\n")

    def _process(self, directory: Path, report: list[str]) -> None:
        """Lint, build, write and validate one directory.

        Raises:
            DraftBuilderError: The directory cannot be loaded or built.
            OSError: The output cannot be written.
        """
        args = self.args
        if args.check or args.check_only:
            messages = _lint(directory)
            if messages:
                report.append(lint_report.format_messages(messages))
            if args.check_only and messages:
                self.failed = True
            if args.check and any(m.severity == "error" for m in messages):
                self.failed = True
                return
        if args.check_only and not self.tools:
            return
        project = opf_project.load_project(directory, ns=NS)
        stem = epub_builder.epub_stem(project, ns=NS)
        if args.proof:
            stem += ".proof"
        if (earlier := self.stems.get(stem)) is not None:
            raise DraftBuilderError(
                _("error.stem-collision").format(stem=stem, other=earlier)
            )
        self.stems[stem] = directory
        data = epub_builder.build_project(
            directory, proof=args.proof, timestamp=self.timestamp, ns=NS
        )
        if args.check_only:
            temporary = Path(tempfile.mkdtemp(prefix="clt-build-"))
            try:
                epub = temporary / f"{stem}.epub"
                epub.write_bytes(data)
                self._validate(epub, report)
            finally:
                shutil.rmtree(temporary, ignore_errors=True)
            return
        epub = self._write(directory, stem, data)
        _logger.debug(_("debug.written").format(path=epub))
        _logger.info(_("info.file-built").format(path=epub))
        self._validate(epub, report)

    def _validate(self, epub: Path, report: list[str]) -> None:
        """Run the Selected_Validators and add the External_Report."""
        if not self.tools:
            return
        language = "fr" if t.getlocale() == "fr" else "en"
        found = external_validators.run_selected(
            self.tools,
            self.executables,
            epub,
            runner=self.runner,
            timeout=self.timeout,
            ns=NS,
            language=language,
        )
        if found:
            report.append(external_validators.format_report(found))
        if any(m.severity == "error" for m in found):
            self.failed = True

    def _write(self, directory: Path, stem: str, data: bytes) -> Path:
        """Write ``<stem>.epub`` atomically in the output directory.

        Raises:
            DraftBuilderError: The output directory is unusable.
            OSError: The file cannot be written.
        """
        output = self.args.output_dir or Path.cwd()
        if (directory / "src").resolve() in (
            output.resolve(),
            *output.resolve().parents,
        ):
            raise DraftBuilderError(_("error.output-in-src").format(path=output))
        try:
            output.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            raise DraftBuilderError(
                _("error.output-dir").format(path=output, reason=error)
            ) from error
        destination = output / f"{stem}.epub"
        handle, name = tempfile.mkstemp(dir=output, prefix=".clt-", suffix=".tmp")
        try:
            with os.fdopen(handle, "wb") as sink:
                sink.write(data)
            Path(name).chmod(0o644)
            os.replace(name, destination)
        except BaseException:
            Path(name).unlink(missing_ok=True)
            raise
        return destination


def _lint(directory: Path) -> list[linter.LintMessage]:
    """Lint one directory with its Ignore_File applied.

    Raises:
        DraftBuilderError: The directory cannot be loaded.
    """
    codes = linter.known_codes()
    messages = linter.lint_project(directory, ns=LINT_NS)
    rules, extra = lint_ignore.load_ignore_file(
        directory, known_codes=codes, ns=LINT_NS
    )
    content_dir = opf_project.load_project(directory, ns=LINT_NS).content_dir
    kept, unused = lint_ignore.apply_ignore_rules(
        messages, rules, allow=[], content_dir=content_dir, ns=LINT_NS
    )
    return kept + extra + unused
