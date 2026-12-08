# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Import a page from Wikibooks through the MediaWiki ``action=parse`` API."""

import json
import logging
from typing import cast
from urllib.parse import parse_qs, quote, unquote, urlsplit

from lxml import etree

from edition_tools.i18n import I18n
from edition_tools.lib import http_client
from edition_tools.lib.errors import ImporterError
from edition_tools.lib.gutenberg_importer import ImportResult
from edition_tools.lib.html_cleaner import clean_wikibooks_html

logger = logging.getLogger(__name__)
t = I18n("create-draft", None)
_ = t.gettranslation

_SUFFIX = ".wikibooks.org"


def is_wikibooks_host(host: str) -> bool:
    """Return True if ``host`` is a language subdomain of wikibooks.org."""
    host = host.lower()
    return host.endswith(_SUFFIX) and len(host) > len(_SUFFIX)


def page_title(url: str) -> str | None:
    """Return the page title of a Wikibooks URL, or None if it has none."""
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in ("http", "https") or not is_wikibooks_host(
        parts.hostname or ""
    ):
        return None
    if parts.path.startswith("/wiki/"):
        title = unquote(parts.path[len("/wiki/") :])
    else:
        title = (parse_qs(parts.query).get("title") or [""])[0]
    return title.strip() or None


def import_wikibooks(url: str) -> ImportResult:
    """Import a Wikibooks page as XHTML.

    Args:
        url: A Wikibooks page URL.

    Returns:
        The cleaned page body.

    Raises:
        ImporterError: If the URL is not a page URL, the request fails, the API
            reports an error, the HTML is invalid or the content is empty.
    """
    title = page_title(url)
    if title is None:
        raise ImporterError(_("error.not-wikibooks-url").format(url=url))
    host = urlsplit(url.strip()).hostname
    api = (
        f"https://{host}/w/api.php?action=parse&format=json&formatversion=2"
        f"&prop=text&redirects=1&disableeditsection=1&page={quote(title, safe='')}"
    )
    raw = http_client.fetch(api, timeout=30.0)
    try:
        data: object = json.loads(raw)
    except ValueError as e:
        raise ImporterError(
            _("error.wikibooks-invalid").format(url=url, reason=e)
        ) from e
    if not isinstance(data, dict):
        raise ImporterError(_("error.wikibooks-invalid-type").format(url=url))
    data = cast(dict[str, object], data)
    if "error" in data:
        err = data["error"]
        error = cast(dict[str, object], err)
        info = error.get("info") or error.get("code") if isinstance(err, dict) else err
        raise ImporterError(_("error.wikibooks-api").format(url=url, reason=info))
    parse = data.get("parse")
    html_text = (
        cast(dict[str, object], parse).get("text") if isinstance(parse, dict) else None
    )
    if not isinstance(html_text, str):
        raise ImporterError(_("error.wikibooks-not-found").format(url=url))
    try:
        body = clean_wikibooks_html(html_text).strip()
    except (ValueError, etree.LxmlError) as e:
        raise ImporterError(_("error.wikibooks-html").format(url=url, reason=e)) from e
    if not body:
        raise ImporterError(_("error.wikibooks-empty").format(url=url))
    return ImportResult(body_xhtml=body, source_url=url)
