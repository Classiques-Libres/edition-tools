# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for edition_tools.lib.http_client (network always mocked)."""

import contextlib
import email.message
import io
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
from collections.abc import Generator
from unittest import mock

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from edition_tools.lib import http_client
from edition_tools.lib.errors import ImporterError, UnsupportedSourceError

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
    with mock.patch.object(
        http_client._OPENER,  # pyright: ignore[reportPrivateUsage]
        "open",
        return_value=_ok_response(),
    ) as m:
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
        mock.patch.object(http_client._OPENER, "open") as m,  # pyright: ignore[reportPrivateUsage]
        pytest.raises(UnsupportedSourceError),
    ):
        http_client.fetch(f"{scheme}://{rest}")
    m.assert_not_called()


def test_fetch_request_parameters() -> None:
    """One request with timeout 30 and a User-Agent naming the tool.

    **Validates: Requirements 6.2, 6.5**
    """
    with mock.patch.object(
        http_client._OPENER,  # pyright: ignore[reportPrivateUsage]
        "open",
        return_value=_ok_response(b"body"),
    ) as m:
        assert http_client.fetch("https://example.org/a") == b"body"
    assert m.call_count == 1
    assert m.call_args.kwargs["timeout"] == 30
    ua = m.call_args.args[0].get_header("User-agent")
    assert ua
    assert "edition-tools" in ua


@pytest.mark.parametrize(
    "exc",
    [urllib.error.URLError("boom"), TimeoutError("slow"), OSError("net")],
)
def test_fetch_failure_raises_importer_error(exc: Exception) -> None:
    """Network failures are wrapped in ImporterError.

    **Validates: Requirements 6.5**
    """
    with (
        mock.patch.object(http_client._OPENER, "open", side_effect=exc),  # pyright: ignore[reportPrivateUsage]
        pytest.raises(ImporterError),
    ):
        http_client.fetch("https://example.org/")


class _FakeNetwork(urllib.request.BaseHandler):
    """Opener-level fake: https answers from a redirect table, http/ftp record.

    Runs before urllib's real protocol handlers, so nothing reaches the network.
    """

    handler_order = 50

    def __init__(self, redirects: dict[str, str], body: bytes = b"final") -> None:
        """Map https URLs to the ``Location`` of their 301 answer."""
        self.redirects = redirects
        self.body = body
        self.downgraded: list[str] = []
        self.https_requests: list[urllib.request.Request] = []

    @staticmethod
    def _response(
        req: urllib.request.Request, code: int, body: bytes, location: str | None
    ) -> urllib.response.addinfourl:
        """Build a response object as the real handlers return it."""
        headers = email.message.Message()
        if location is not None:
            headers["Location"] = location
        resp = urllib.response.addinfourl(io.BytesIO(body), headers, req.full_url, code)
        resp.msg = "Moved Permanently" if location is not None else "OK"  # pyright: ignore[reportAttributeAccessIssue]
        return resp

    def https_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        """Answer a redirect when the URL is in the table, else 200 ``body``."""
        self.https_requests.append(req)
        location = self.redirects.get(req.full_url)
        if location is not None:
            return self._response(req, 301, b"", location)
        return self._response(req, 200, self.body, None)

    def http_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
        """Record a cleartext request (must never happen) and answer it."""
        self.downgraded.append(req.full_url)
        return self._response(req, 200, b"cleartext", None)

    ftp_open = http_open


@contextlib.contextmanager
def _fake_network(
    redirects: dict[str, str], body: bytes = b"final"
) -> Generator[_FakeNetwork]:
    """Route ``fetch`` through an opener whose protocol handlers are fakes.

    The opener keeps the module's redirect handler and replaces
    ``http_client._OPENER``, so only the protocol layer is faked.
    """
    fake = _FakeNetwork(redirects, body)
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        http_client._HttpsOnlyRedirectHandler,  # pyright: ignore[reportPrivateUsage]
        fake,
    )
    with mock.patch.object(http_client, "_OPENER", opener):
        yield fake


# Feature: robustness-defects-fix, Property 1: non-https redirects are refused
@settings(max_examples=100)
@given(
    scheme=st.sampled_from(["http", "ftp", "HTTP", "Ftp"]),
    host=_HOST,
    path=_PATH,
    query=_QUERY,
    hops=st.integers(0, 2),
)
def test_non_https_redirect_refused(
    scheme: str, host: str, path: str, query: str, hops: int
) -> None:
    """A redirect to a non-https URL raises ImporterError, target never opened.

    **Validates: Requirements 2.2**
    """
    target = f"{scheme}://{host}{path}" + (f"?{query}" if query else "")
    chain = [f"https://{host}/hop{n}" for n in range(hops + 1)]
    redirects = dict(zip(chain, [*chain[1:], target], strict=True))
    with _fake_network(redirects) as fake:
        try:
            http_client.fetch(chain[0])
        except ImporterError:
            refused = True
        else:
            refused = False
    assert fake.downgraded == []
    assert refused


# Feature: robustness-defects-fix, Property 2: https-to-https redirects followed
@settings(max_examples=100)
@example(host="a.aa", path="/.", query="", relative=[True], body=b"", timeout=5.0)
@example(host="a.aa", path="/.", query="", relative=[False], body=b"", timeout=5.0)
@given(
    host=_HOST,
    path=_PATH,
    query=_QUERY,
    relative=st.lists(st.booleans(), min_size=1, max_size=3),
    body=st.binary(max_size=64),
    timeout=st.sampled_from([5.0, 30.0]),
)
def test_https_redirect_chain_followed(
    host: str,
    path: str,
    query: str,
    relative: list[bool],
    body: bytes,
    timeout: float,
) -> None:
    """1 to 3 https hops (absolute or relative) return the final body unchanged.

    **Validates: Requirements 3.3**
    """
    final_path = f"/end{path}" + (f"?{query}" if query else "")
    chain = [f"https://{host}/hop{n}" for n in range(len(relative))]
    targets = [*chain[1:], f"https://{host}{final_path}"]
    redirects = {
        src: (dst.removeprefix(f"https://{host}") if rel else dst)
        for src, dst, rel in zip(chain, targets, relative, strict=True)
    }
    with _fake_network(redirects, body) as fake:
        assert http_client.fetch(chain[0], timeout=timeout) == body
    final = urllib.parse.urljoin(chain[-1], redirects[chain[-1]])
    assert [r.full_url for r in fake.https_requests] == [*chain, final]
    for req in fake.https_requests:
        assert req.get_header("User-agent") == http_client.USER_AGENT
        assert req.timeout == timeout
    assert fake.downgraded == []
