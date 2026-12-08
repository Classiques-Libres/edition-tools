# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the Gutenberg and Wikibooks importers."""

import json

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib import gutenberg_importer as g
from edition_tools.lib import http_client
from edition_tools.lib import wikibooks_importer as w
from edition_tools.lib.errors import ImporterError, UnsupportedSourceError
from edition_tools.lib.html_cleaner import strip_gutenberg_banner

TXT = b"head\n*** START OF X\nHello\n\nWorld\n*** END OF X\nfoot"


def test_parse_gutenberg_id() -> None:
    """Ebook and files URLs yield their number; others yield None."""
    assert g.parse_gutenberg_id("https://www.gutenberg.org/ebooks/1234567") == 1234567
    assert g.parse_gutenberg_id("http://www.gutenberg.org/files/42/42-h/42-h.htm") == 42
    assert g.parse_gutenberg_id("https://www.gutenberg.org/ebooks/12345678") is None
    assert g.parse_gutenberg_id("https://www.gutenberg.org/ebooks/abc") is None


def test_plain_text_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing HTML edition falls back to the plain text edition."""

    def fake(url: str, **_: object) -> bytes:
        if url.endswith(".txt"):
            return TXT
        raise ImporterError("404")

    monkeypatch.setattr(http_client, "fetch", fake)
    result = g.import_gutenberg("https://www.gutenberg.org/ebooks/12")
    assert result.body_xhtml == "<p>Hello</p>\n<p>World</p>"
    assert result.author is None


def test_bodyless_html_falls_back_to_plain_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An HTML edition without a body falls back rather than crashing."""

    def fake(url: str, **_: object) -> bytes:
        if url.endswith(".html"):
            return b"<html><head><title>Title</title></head></html>"
        if url.endswith(".txt"):
            return TXT
        raise ImporterError("404")

    monkeypatch.setattr(http_client, "fetch", fake)
    assert g.import_gutenberg("https://www.gutenberg.org/ebooks/12").body_xhtml == (
        "<p>Hello</p>\n<p>World</p>"
    )


def test_wikibooks_bodyless_html_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """An HTML document without a body becomes a user-facing importer error."""
    data = {"parse": {"text": "<html><head><title>Title</title></head></html>"}}

    def fake(*_args: object, **_kwargs: object) -> bytes:
        return json.dumps(data).encode()

    monkeypatch.setattr(http_client, "fetch", fake)
    with pytest.raises(ImporterError, match="HTML document has no body"):
        w.import_wikibooks("https://fr.wikibooks.org/wiki/A")


def test_gutenberg_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """No edition at all raises ImporterError."""

    def fake(url: str, **_: object) -> bytes:
        raise ImporterError("404")

    monkeypatch.setattr(http_client, "fetch", fake)
    with pytest.raises(ImporterError):
        g.import_gutenberg("https://www.gutenberg.org/ebooks/12")


def test_wikibooks(monkeypatch: pytest.MonkeyPatch) -> None:
    """The API JSON is parsed and cleaned; errors raise ImporterError."""
    seen: list[str] = []
    payload = {"parse": {"text": "<div><p>Hi</p><script>x</script></div>"}}

    def fake(url: str, **_: object) -> bytes:
        seen.append(url)
        return json.dumps(payload).encode()

    monkeypatch.setattr(http_client, "fetch", fake)
    result = w.import_wikibooks("https://fr.wikibooks.org/wiki/A_b")
    assert "<p>Hi</p>" in result.body_xhtml
    assert "script" not in result.body_xhtml
    assert len(seen) == 1 and seen[0].startswith("https://fr.wikibooks.org/w/api.php")
    payload.clear()
    payload["error"] = {"info": "missing"}
    with pytest.raises(ImporterError):
        w.import_wikibooks("https://fr.wikibooks.org/wiki/A_b")


def test_select_importer() -> None:
    """Dispatch is by host; bad hosts and malformed URLs raise before any fetch."""
    assert g.select_importer("https://www.gutenberg.org/ebooks/5") is g.import_gutenberg
    assert g.select_importer("https://en.wikibooks.org/wiki/X") is w.import_wikibooks
    for bad in (
        "https://example.org/a",
        "https://www.gutenberg.org/ebooks/x",
        "https://en.wikibooks.org/",
        "https://wikibooks.org/wiki/X",
    ):
        with pytest.raises(UnsupportedSourceError):
            g.select_importer(bad)


RDF = (
    b'<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
    b'xmlns:dcterms="http://purl.org/dc/terms/" '
    b'xmlns:pgterms="http://www.gutenberg.org/2009/pgterms/">'
    b"<pgterms:ebook><dcterms:title>Le Titre</dcterms:title>"
    b"<dcterms:creator><pgterms:agent><pgterms:name>Hugo, Victor</pgterms:name>"
    b"</pgterms:agent></dcterms:creator></pgterms:ebook></rdf:RDF>"
)
_LINE = st.text(alphabet="abcdefghij XYZ.,", max_size=20)


# Feature: create-draft-command, Property 15: Gutenberg URL/number round-trip
@settings(max_examples=100)
@given(
    n=st.integers(min_value=0, max_value=9_999_999),
    form=st.sampled_from(
        [
            "https://www.gutenberg.org/ebooks/{}",
            "http://www.gutenberg.org/files/{}/x-h/x.htm",
        ]
    ),
)
def test_property_gutenberg_round_trip(n: int, form: str) -> None:
    """Any 1-7 digit number embedded in an ebooks/files URL is recovered.

    **Validates: Requirements 4.1, 4.2**
    """
    url = form.format(n)
    assert g.parse_gutenberg_id(url) == n
    assert g.select_importer(url) is g.import_gutenberg


# Feature: create-draft-command, Property 16: banner stripping keeps exactly the body
@settings(max_examples=100)
@given(
    prefix=st.lists(_LINE, max_size=5),
    body=st.lists(_LINE, max_size=8),
    suffix=st.lists(_LINE, max_size=5),
)
def test_property_strip_banner(
    prefix: list[str], body: list[str], suffix: list[str]
) -> None:
    """Only the lines strictly between START and END markers are kept.

    **Validates: Requirements 4.5**
    """
    lines = [
        *prefix,
        "*** START OF THE BOOK ***",
        *body,
        "*** END OF THE BOOK ***",
        *suffix,
    ]
    assert strip_gutenberg_banner("\n".join(lines)) == "\n".join(body)


# Feature: create-draft-command, Property 20: unsupported sources rejected pre-network
@settings(max_examples=100)
@given(
    url=st.one_of(
        st.text(max_size=40),
        st.builds(
            "https://{}.example.org/{}".format,
            st.text("abc", min_size=1),
            st.text("xyz"),
        ),
        st.builds(
            "https://www.gutenberg.org/ebooks/{}".format,
            st.text("abcXYZ-_", min_size=1),
        ),
        st.builds(
            "https://www.gutenberg.org/ebooks/{}".format, st.integers(10**7, 10**12)
        ),
        st.sampled_from(
            [
                "https://xx.wikibooks.org/",
                "https://wikibooks.org/wiki/A",
                "ftp://fr.wikibooks.org/wiki/A",
            ]
        ),
    )
)
def test_property_unsupported_rejected_without_network(url: str) -> None:
    """Unsupported or malformed sources raise before any fetch.

    **Validates: Requirements 5.1, 5.7**
    """

    def boom(*_: object, **__: object) -> bytes:
        raise AssertionError("network used")

    original = http_client.fetch
    http_client.fetch = boom
    try:
        with pytest.raises(UnsupportedSourceError):
            g.select_importer(url)
    finally:
        http_client.fetch = original


def test_html_edition_success(monkeypatch: pytest.MonkeyPatch) -> None:
    """The HTML edition is used when available, without requesting plain text."""
    seen: list[str] = []

    def fake(url: str, **_: object) -> bytes:
        seen.append(url)
        if url.endswith(".html"):
            return b"<html><body><p>Bonjour</p></body></html>"
        raise ImporterError("404")

    monkeypatch.setattr(http_client, "fetch", fake)
    result = g.import_gutenberg("https://www.gutenberg.org/ebooks/7")
    assert "<p>Bonjour</p>" in result.body_xhtml
    assert not any(u.endswith(".txt") for u in seen)


def test_metadata_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Author and title come from the RDF when it is available."""

    def fake(url: str, **_: object) -> bytes:
        if url.endswith(".rdf"):
            return RDF
        if url.endswith(".txt"):
            return TXT
        raise ImporterError("404")

    monkeypatch.setattr(http_client, "fetch", fake)
    result = g.import_gutenberg("https://www.gutenberg.org/ebooks/7")
    assert (result.author, result.title) == ("Hugo, Victor", "Le Titre")


@pytest.mark.parametrize("error", ["404 not found", "timed out"])
def test_wikibooks_fetch_errors(monkeypatch: pytest.MonkeyPatch, error: str) -> None:
    """HTTP 404 and timeouts surface as ImporterError."""

    def fake(url: str, **_: object) -> bytes:
        raise ImporterError(error)

    monkeypatch.setattr(http_client, "fetch", fake)
    with pytest.raises(ImporterError):
        w.import_wikibooks("https://fr.wikibooks.org/wiki/A")


def test_wikibooks_empty_content(monkeypatch: pytest.MonkeyPatch) -> None:
    """A page with no usable content raises ImporterError."""
    data = json.dumps({"parse": {"text": ""}}).encode()

    def fake(_url: str, **_kwargs: object) -> bytes:
        return data

    monkeypatch.setattr(http_client, "fetch", fake)
    with pytest.raises(ImporterError):
        w.import_wikibooks("https://fr.wikibooks.org/wiki/A")
