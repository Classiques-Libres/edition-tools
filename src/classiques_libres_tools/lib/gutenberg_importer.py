# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Import a book from Project Gutenberg and dispatch source URLs to importers.

Adapted from the behavior of ``se create-draft --pg-id`` in Standard Ebooks tools
(https://github.com/standardebooks/tools): HTML edition first, plain text fallback.
"""

import logging
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from lxml import etree

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib import http_client
from classiques_libres_tools.lib.errors import ImporterError, UnsupportedSourceError
from classiques_libres_tools.lib.html_cleaner import (
    clean_gutenberg_html,
    plain_text_to_xhtml_paragraphs,
    strip_gutenberg_banner,
)

logger = logging.getLogger(__name__)
t = I18n("create-draft", None)
_ = t.gettranslation

GUTENBERG_HOST = "www.gutenberg.org"
GUTENBERG_URL_RE = re.compile(
    r"^https?://www\.gutenberg\.org/(?:ebooks/(?P<ebook>\d{1,7})|files/(?P<file>\d{1,7})/.*)$",
    re.IGNORECASE,
)
_RDF_NS = {
    "dcterms": "http://purl.org/dc/terms/",
    "pgterms": "http://www.gutenberg.org/2009/pgterms/",
}


@dataclass(frozen=True)
class ImportResult:
    """Result of importing a source text."""

    body_xhtml: str
    source_url: str
    author: str | None = None
    title: str | None = None


def parse_gutenberg_id(url: str) -> int | None:
    """Return the Gutenberg ebook number of ``url``, or None if it is not one.

    Args:
        url: A candidate Gutenberg URL (http or https).

    Returns:
        The ebook number, or None.
    """
    parts = urlsplit(url.strip())
    m = GUTENBERG_URL_RE.match(
        parts._replace(query="", fragment="").geturl().rstrip("/")
    )
    if m is None:
        return None
    return int(m.group("ebook") or m.group("file"))


def _decode(data: bytes) -> str:
    """Decode bytes as UTF-8, tolerating stray bytes."""
    return data.decode("utf-8", errors="replace")


def _fetch_metadata(book_id: int) -> tuple[str | None, str | None]:
    """Return (author, title) from the ebook RDF; (None, None) if unavailable."""
    try:
        root = ET.fromstring(
            http_client.fetch(f"https://{GUTENBERG_HOST}/ebooks/{book_id}.rdf")
        )
    except (ImporterError, ET.ParseError) as e:
        logger.debug("No Gutenberg metadata for %s: %s", book_id, e)
        return None, None
    title = root.findtext(".//dcterms:title", namespaces=_RDF_NS)
    author = root.findtext(".//dcterms:creator//pgterms:name", namespaces=_RDF_NS)
    return (author or "").strip() or None, (title or "").strip() or None


def _try_html(base: str, book_id: int) -> str:
    """Return the cleaned HTML edition, or '' if absent or empty."""
    try:
        raw = http_client.fetch(f"{base}/pg{book_id}-images.html")
        return clean_gutenberg_html(_decode(raw)).strip()
    except (ImporterError, ValueError, etree.LxmlError) as e:
        logger.debug("No usable HTML edition for %s: %s", book_id, e)
        return ""


def import_gutenberg(url: str) -> ImportResult:
    """Import a Project Gutenberg ebook as XHTML.

    Args:
        url: A Gutenberg ebook or files URL.

    Returns:
        The imported body and the ebook author/title when known.

    Raises:
        UnsupportedSourceError: If ``url`` is not a Gutenberg ebook URL.
        ImporterError: On download failure or when no content is obtained.
    """
    book_id = parse_gutenberg_id(url)
    if book_id is None:
        raise UnsupportedSourceError(_("error.not-gutenberg-url").format(url=url))
    base = f"https://{GUTENBERG_HOST}/cache/epub/{book_id}"
    body = _try_html(base, book_id)
    if not body:
        try:
            text = _decode(http_client.fetch(f"{base}/pg{book_id}.txt"))
        except ImporterError as e:
            raise ImporterError(
                _("error.no-gutenberg-edition").format(url=url, reason=e)
            ) from e
        body = plain_text_to_xhtml_paragraphs(strip_gutenberg_banner(text)).strip()
    if not body:
        raise ImporterError(_("error.gutenberg-empty").format(url=url))
    author, title = _fetch_metadata(book_id)
    return ImportResult(body_xhtml=body, source_url=url, author=author, title=title)


def select_importer(url: str) -> Callable[[str], ImportResult]:
    """Pick the importer for ``url`` from its hostname, without any network use.

    Args:
        url: The ``--source-url`` value.

    Returns:
        ``import_gutenberg`` or ``import_wikibooks``.

    Raises:
        UnsupportedSourceError: For other hosts or malformed Gutenberg/Wikibooks URLs.
    """
    from classiques_libres_tools.lib import wikibooks_importer

    supported = f"{GUTENBERG_HOST}, *.wikibooks.org"
    host = (urlsplit(url.strip()).hostname or "").lower()
    if host == GUTENBERG_HOST:
        if parse_gutenberg_id(url) is None:
            raise UnsupportedSourceError(_("error.not-gutenberg-url").format(url=url))
        return import_gutenberg
    if wikibooks_importer.is_wikibooks_host(host):
        if wikibooks_importer.page_title(url) is None:
            raise UnsupportedSourceError(_("error.not-wikibooks-url").format(url=url))
        return wikibooks_importer.import_wikibooks
    raise UnsupportedSourceError(
        _("error.unsupported-source").format(url=url, hosts=supported)
    )
