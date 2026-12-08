# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Create-draft Command."""

import logging
from argparse import ArgumentParser, ArgumentTypeError, Namespace
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from edition_tools.commands.clef_command import (
    ClefCommand,
    exit_on_error,
    fail,
    register_command,
)
from edition_tools.i18n import I18n
from edition_tools.lib.draft_builder import build_draft, resolve_source
from edition_tools.lib.gutenberg_importer import ImportResult
from edition_tools.lib.language_tag import is_valid_language_tag
from edition_tools.lib.licenses import (
    DEFAULT_LICENSE,
    SUPPORTED_LICENSES,
    normalize_license,
)
from edition_tools.lib.metadata_writer import DraftMetadata
from edition_tools.lib.wikibooks_importer import is_wikibooks_host

# Configure logging
_logger = logging.getLogger(__name__)
_fail = partial(fail, logger=_logger)
# Configure i18n translations
t = I18n("create-draft", None)
_ = t.gettranslation

MAX_AUTHORS = 10
MAX_AUTHOR_LEN = 200
MAX_TITLE_LEN = 300
WIKIBOOKS_LICENSE = "cc-by-sa-4.0"


def _bounded(max_len: int, key: str):
    """Return an argparse type that trims and rejects values over ``max_len``.

    Empty values pass through: ``main`` reports them as missing options.
    """

    def convert(value: str) -> str:
        value = value.strip()
        if len(value) > max_len:
            raise ArgumentTypeError(_(key).format(value=value))
        return value

    return convert


def _resolve_license(value: str | None, source_url: str | None) -> str:
    """Return the license id to use, validating ``value`` and applying defaults.

    Exits with status 1 on an unsupported value. Without ``value``, a Wikibooks
    source defaults to CC BY-SA 4.0 and anything else to CC0.
    """
    host = urlsplit(source_url).hostname if source_url else None
    wikibooks = bool(host) and is_wikibooks_host(host)
    if value is None:
        if not wikibooks:
            return DEFAULT_LICENSE
        _logger.info(
            _("info.license-wikibooks-default").format(license=WIKIBOOKS_LICENSE)
        )
        return WIKIBOOKS_LICENSE
    try:
        license_id = normalize_license(value)
    except ValueError:
        _fail(
            _("error.invalid-license").format(
                value=value, supported=", ".join(SUPPORTED_LICENSES)
            )
        )
    if wikibooks and license_id == "cc0-1.0":
        _logger.warning(_("warning.wikibooks-cc0"))
    return license_id


@register_command("create-draft")
class CreateDraft(ClefCommand):
    """Create-draft Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument(
            "--author",
            action="append",
            type=_bounded(MAX_AUTHOR_LEN, "error.author-length"),
            help=_("author.help"),
        )
        parser.add_argument(
            "--title",
            type=_bounded(MAX_TITLE_LEN, "error.title-length"),
            help=_("title.help"),
        )
        parser.add_argument("--language", help=_("language.help"))
        parser.add_argument("--translator", help=_("translator.help"))
        parser.add_argument("--illustrator", help=_("illustrator.help"))
        parser.add_argument("--email", help=_("email.help"))
        parser.add_argument("--source-url", help=_("source-url.help"))
        parser.add_argument(
            "--output-dir", type=Path, default=Path.cwd(), help=_("output-dir.help")
        )
        parser.add_argument("--license", help=_("license.help"))
        parser.add_argument("--force", action="store_true", help=_("force.help"))
        return parser

    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""
        return _("description.short") if short else _("description.long")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command."""
        metadata, imported = self.validate_arguments(args)
        with exit_on_error(_logger):
            path = build_draft(
                metadata,
                args.output_dir,
                source_url=metadata.source_url,
                force=args.force,
                imported=imported,
            )
        _logger.info(_("info.draft-created").format(path=path))

    def validate_arguments(
        self, args: Namespace
    ) -> tuple[DraftMetadata, ImportResult | None]:
        """Validate options and resolve missing source metadata."""
        author_values: list[str] = args.author or []
        authors = [a for a in author_values if a]
        title = args.title or ""
        language = (args.language or "").strip()
        source_url = (args.source_url or "").strip() or None

        if len(args.author or []) > MAX_AUTHORS:
            _fail(_("error.author-count").format(count=len(args.author)))
        if language and not is_valid_language_tag(language):
            _fail(_("error.invalid-language").format(value=language))

        license_id = _resolve_license(args.license, source_url)

        missing = [
            opt
            for opt, ok in (
                ("--author", authors),
                ("--title", title),
                ("--language", language),
            )
            if not ok
        ]
        with exit_on_error(_logger):
            imported = None
            if missing and source_url and "--language" not in missing:
                imported = resolve_source(source_url)
                if not authors and imported.author and imported.author.strip():
                    authors = [imported.author.strip()[:MAX_AUTHOR_LEN]]
                if not title and imported.title and imported.title.strip():
                    title = imported.title.strip()[:MAX_TITLE_LEN]
                missing = [
                    opt
                    for opt, ok in (("--author", authors), ("--title", title))
                    if not ok
                ]
                if missing:
                    _fail(
                        _("error.missing-source-metadata").format(
                            options=", ".join(missing)
                        )
                    )
            elif missing:
                _fail(_("error.missing-options").format(options=", ".join(missing)))

            metadata = DraftMetadata(
                authors=authors,
                title=title,
                language_tag=language,
                translator=(args.translator or "").strip() or None,
                illustrator=(args.illustrator or "").strip() or None,
                email=(args.email or "").strip() or None,
                source_url=source_url,
                license=license_id,
            )
        return metadata, imported
