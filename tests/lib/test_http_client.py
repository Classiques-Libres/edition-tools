# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for classiques_libres_tools.lib.http_client (network always mocked)."""

import io
import urllib.error
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from classiques_libres_tools.lib import http_client
from classiques_libres_tools.lib.errors import ImporterError, UnsupportedSourceError

_HOST = st.from_regex(
    r"[a-z][a-z0-9]{0,10}(\.[a-z]{2,6}){1,2}(:[0-9]{2,4})?", fullmatch=True
)
_PATH = st.from_regex(r"(/[A-Za-z0-9._~%-]{0,10}){0,4}", fullmatch=True)
_QUERY = st.from_regex(r"([A-Za-z0-9=&._~%-]{1,20})?", fullmatch=True)


def _ok_response(body: bytes = b"ok") -> mock.MagicMock:
    """Build a context-manager mock response returning ``body``."""
    resp = mock.MagicMock()
    resp.__enter__.return_value = io.BytesIO(body)
    return resp


# Feature: create-draft-command, Property 21: http upgraded to https, rest unchanged
@settings(max_examples=100)
@given(host=_HOST, path=_PATH, query=_QUERY)
def test_http_upgraded_to_https(host: str, path: str, query: str) -> None:
    """Only the scheme changes for http URLs.

    **Validates: Requirements 6.3**
    """
    suffix = f"{host}{path}" + (f"?{query}" if query else "")
    with mock.patch("urllib.request.urlopen", return_value=_ok_response()) as m:
        http_client.fetch("http://" + suffix)
    assert m.call_args.args[0].full_url == "https://" + suffix


# Feature: create-draft-command, Property 22: non-http(s) rejected, zero requests
@settings(max_examples=100)
@given(
    scheme=st.from_regex(r"[a-z][a-z0-9+.-]{0,8}", fullmatch=True).filter(
        lambda s: s not in ("http", "https")
    ),
    rest=st.from_regex(r"[a-z0-9./]{0,20}", fullmatch=True),
)
def test_non_http_schemes_rejected(scheme: str, rest: str) -> None:
    """Non-http(s) schemes raise UnsupportedSourceError with no request.

    **Validates: Requirements 6.4**
    """
    with (
        mock.patch("urllib.request.urlopen") as m,
        pytest.raises(UnsupportedSourceError),
    ):
        http_client.fetch(f"{scheme}://{rest}")
    m.assert_not_called()


def test_fetch_request_parameters() -> None:
    """One request with timeout 30 and a User-Agent naming the tool.

    **Validates: Requirements 6.2, 6.5**
    """
    with mock.patch("urllib.request.urlopen", return_value=_ok_response(b"body")) as m:
        assert http_client.fetch("https://example.org/a") == b"body"
    assert m.call_count == 1
    assert m.call_args.kwargs["timeout"] == 30
    ua = m.call_args.args[0].get_header("User-agent")
    assert ua
    assert "classiques-libres-tools" in ua


@pytest.mark.parametrize(
    "exc",
    [urllib.error.URLError("boom"), TimeoutError("slow"), OSError("net")],
)
def test_fetch_failure_raises_importer_error(exc: Exception) -> None:
    """Network failures are wrapped in ImporterError.

    **Validates: Requirements 6.5**
    """
    with (
        mock.patch("urllib.request.urlopen", side_effect=exc),
        pytest.raises(ImporterError),
    ):
        http_client.fetch("https://example.org/")
