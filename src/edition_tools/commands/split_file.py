# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Split-file Command.

Adapted from ``se split-file`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/split_file.py``).
"""

import logging
from argparse import ArgumentParser, Namespace
from functools import partial
from importlib.resources import files
from pathlib import Path

from edition_tools.commands.clef_command import (
    ClefCommand,
    exit_on_error,
    fail,
    register_command,
)
from edition_tools.i18n import I18n
from edition_tools.lib.chapter_splitter import (
    SPLIT_MARKER,
    detect_language,
    plan_chapters,
    render_chapter,
    split_into_chapters,
    write_chapters,
)
from edition_tools.lib.language_tag import is_valid_language_tag

# Configure logging
_logger = logging.getLogger(__name__)
_fail = partial(fail, logger=_logger)
# Configure i18n translations
t = I18n("split-file", None)
_ = t.gettranslation

BOM = "\ufeff"


def _source_errors() -> tuple[str, str, str]:
    """Return the missing, unreadable and invalid-UTF-8 messages for the source."""
    return (
        _("error.source-missing"),
        _("error.source-unreadable"),
        _("error.source-invalid-utf8"),
    )


def _template_errors() -> tuple[str, str, str]:
    """Return the missing, unreadable and invalid-UTF-8 messages for the template."""
    return (
        _("error.template-missing"),
        _("error.template-unreadable"),
        _("error.template-invalid-utf8"),
    )


def _read_text(path: Path, messages: tuple[str, str, str]) -> str:
    """Read ``path`` as strict UTF-8 with one leading BOM removed.

    Args:
        path: The file to read.
        messages: The missing, unreadable and invalid-UTF-8 message templates.

    Returns:
        The decoded text. Exits with status 1 if the file is missing, not a
        regular file, unreadable or not valid UTF-8.
    """
    missing, unreadable, invalid = messages
    if not path.is_file():
        _fail(missing.format(path=path))
    try:
        data = path.read_bytes()
    except OSError as error:
        _fail(unreadable.format(path=path, reason=error.strerror))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        _fail(invalid.format(path=path))
    return text.removeprefix(BOM)


@register_command("split-file")
class SplitFile(ClefCommand):
    """Split-file Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("filename", help=_("filename.help"))
        parser.add_argument(
            "-f",
            "--filename-format",
            default="chapter-%n.xhtml",
            help=_("filename-format.help"),
        )
        # A plain str so main reports a bad value with exit 1, not argparse's 2.
        parser.add_argument("-s", "--start-at", default="1", help=_("start-at.help"))
        parser.add_argument("-t", "--template-file", help=_("template-file.help"))
        parser.add_argument("-l", "--language", help=_("language.help"))
        parser.add_argument(
            "-o",
            "--output-dir",
            type=Path,
            default=Path.cwd(),
            help=_("output-dir.help"),
        )
        parser.add_argument("--force", action="store_true", help=_("force.help"))
        return parser

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command."""
        start_at, filename_format, template, source, text, language = (
            self.validate_arguments(args)
        )
        with exit_on_error(_logger):
            if SPLIT_MARKER not in text:
                _logger.warning(_("warning.no-marker").format(path=source))
            segments = split_into_chapters(text, source=str(source))
            chapters = plan_chapters(segments, start_at, filename_format)
            rendered = [
                (chapter.filename, render_chapter(template, chapter, language))
                for chapter in chapters
            ]
            written = write_chapters(
                args.output_dir, rendered, force=args.force, source=source
            )
        for path in written:
            _logger.info(_("info.file-written").format(path=path))

    def validate_arguments(
        self, args: Namespace
    ) -> tuple[int, str, str, Path, str, str]:
        """Validate options and resolve the source, template and language."""
        start_at = args.start_at
        if not (start_at.isascii() and start_at.isdigit() and int(start_at) >= 1):
            _fail(_("error.invalid-start-at").format(value=start_at))
        filename_format = args.filename_format
        if "%n" not in filename_format:
            _fail(_("error.format-missing-n").format(value=filename_format))
        if "/" in filename_format or "\\" in filename_format:
            _fail(_("error.format-separator").format(value=filename_format))

        if args.template_file:
            template = _read_text(Path(args.template_file), _template_errors())
        else:
            packaged = files("edition_tools") / "data" / "templates"
            template = (packaged / "chapter.xhtml").read_text("utf-8")
            template = template.removeprefix(BOM)

        source = Path(args.filename)
        text = _read_text(source, _source_errors())
        if not text.strip():
            _fail(_("error.source-empty").format(path=source))

        if args.language is not None:
            language = args.language
            if not is_valid_language_tag(language):
                _fail(_("error.invalid-language").format(value=language))
        else:
            language = detect_language(text)
            if language is None:
                _fail(_("error.language-required").format(path=source))

        return int(start_at), filename_format, template, source, text, language
