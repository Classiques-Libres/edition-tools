# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build and validate ebook projects for a single run."""

import logging
import os
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from edition_tools.i18n import I18n
from edition_tools.lib import (
    epub_builder,
    external_validators,
    lint_ignore,
    lint_report,
    linter,
    opf_project,
)
from edition_tools.lib.command_runner import CommandRunner
from edition_tools.lib.errors import DraftBuilderError

_logger = logging.getLogger("edition_tools.commands.build")
NS = "build"
LINT_NS = "lint"
t = I18n(NS, None)
_ = t.gettranslation


@dataclass(frozen=True)
class BuildOptions:
    """Build choices shared by all projects in a run."""

    check: bool
    check_only: bool
    proof: bool
    output_dir: Path | None


class BuildRun:
    """State of one ``build`` run: options, collisions, output directory."""

    def __init__(
        self,
        args: BuildOptions,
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

    def process(self, directory: Path) -> list[str]:
        """Process one directory, recording failures and returning reports."""
        _logger.debug(_("debug.directory").format(path=directory))
        if not directory.is_dir():
            _logger.error(_("error.directory-missing").format(path=directory))
            self.failed = True
            return []
        report: list[str] = []
        try:
            self._process(directory, report)
        except (DraftBuilderError, OSError) as error:
            _logger.error(
                _("error.directory-failed").format(path=directory, reason=error)
            )
            self.failed = True
        return report

    def _process(self, directory: Path, report: list[str]) -> None:
        """Lint, build, write and validate one directory.

        Raises:
            DraftBuilderError: The directory cannot be loaded or built.
            OSError: The output cannot be written.
        """
        args = self.args
        if args.check or args.check_only:
            messages = lint_for_build(directory)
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


def lint_for_build(directory: Path) -> list[linter.LintMessage]:
    """Lint one directory with its Ignore_File applied.

    Raises:
        DraftBuilderError: The directory cannot be loaded.
    """
    codes = linter.known_codes()
    return lint_ignore.lint_with_ignore(
        directory, codes=codes, allow=[], skip=False, ns=LINT_NS
    )
