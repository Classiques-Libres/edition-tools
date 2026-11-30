# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Minimal HTTP client (stdlib only) used by the importers."""

import logging
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

from classiques_libres_tools.lib.errors import ImporterError, UnsupportedSourceError
from classiques_libres_tools.version import get_version_string

logger = logging.getLogger(__name__)

USER_AGENT = f"classiques-libres-tools/{get_version_string()}"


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
        raise UnsupportedSourceError(f"Unsupported URL scheme: {url!r}")
    if scheme == "http":
        url = urlunsplit(parts._replace(scheme="https"))
    logger.debug("Fetching %s", url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read()
    except (OSError, ValueError) as e:  # URLError, HTTPError, timeout are OSError
        raise ImporterError(f"Failed to fetch {url}: {e}") from e
