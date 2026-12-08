# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Minimal HTTP client (stdlib only) used by the importers."""

import logging
import urllib.error
import urllib.request
from http.client import HTTPMessage
from typing import IO
from urllib.parse import urlsplit, urlunsplit

from edition_tools.i18n import I18n
from edition_tools.lib.errors import ImporterError, UnsupportedSourceError
from edition_tools.version import get_version_string

_logger = logging.getLogger(__name__)
t = I18n("create-draft", None)
_ = t.gettranslation

USER_AGENT = f"edition-tools/{get_version_string()}"


class _HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Redirect handler that refuses any redirect to a non-https URL."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        """Refuse non-https targets before they are requested, else follow.

        Raises:
            urllib.error.HTTPError: If ``newurl`` is not an https URL.
        """
        if urlsplit(newurl).scheme.lower() != "https":
            raise urllib.error.HTTPError(
                req.full_url,
                code,
                f"redirect to non-https URL {newurl} refused",
                headers,
                fp,
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_HttpsOnlyRedirectHandler)


def fetch(url: str, *, timeout: float = 30.0) -> bytes:
    """Fetch a URL and return the response body.

    Upgrades http to https and rejects any other scheme before any request.

    Args:
        url: The http(s) URL to fetch.
        timeout: Timeout in seconds.

    Returns:
        The raw response body.

    Raises:
        UnsupportedSourceError: If the scheme is not http or https.
        ImporterError: On any network, HTTP status or timeout failure.
    """
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise UnsupportedSourceError(_("error.unsupported-scheme").format(url=url))
    if scheme == "http":
        url = urlunsplit(parts._replace(scheme="https"))
    _logger.debug("Fetching %s", url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            # ponytail: no response size cap; a hostile server could exhaust
            # memory. Upgrade: read(MAX + 1) and raise ImporterError past MAX.
            return response.read()
    except (OSError, ValueError) as e:  # URLError, HTTPError, timeout are OSError
        raise ImporterError(_("error.network").format(url=url, reason=e)) from e
