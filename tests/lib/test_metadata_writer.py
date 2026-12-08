# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for ``lib.metadata_writer``."""

import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree

from edition_tools.lib import metadata_writer
from edition_tools.lib.cleaner import format_text
from edition_tools.lib.errors import DraftBuilderError
from edition_tools.lib.metadata_writer import (
    DraftMetadata,
    write_body,
    write_container,
    write_metadata_files,
    write_mimetype,
)
from edition_tools.lib.xhtml import XML_LANG
from edition_tools.lib.xml_writer import parse_xml

FILES = (
    "content.opf",
    "toc.xhtml",
    "text/titlepage.xhtml",
    "text/colophon.xhtml",
    "text/imprint.xhtml",
    "text/uncopyright.xhtml",
)


def _all_text(epub: Path) -> str:
    """Return the concatenated content of every written file."""
    return "".join((epub / f).read_text(encoding="utf-8") for f in FILES)


def test_full_metadata_with_special_chars(tmp_path: Path) -> None:
    """Every field is filled, specials are escaped, no placeholder survives."""
    md = DraftMetadata(
        ["A & B", "C <D>"],
        'T "x" & <y>',
        "fr-CA",
        "Tr & Co",
        "Ill <i>",
        "a@b.c",
        "https://x.org/?a=1&b=2",
    )
    write_metadata_files(tmp_path, md)
    write_body(tmp_path, md, "<p>Salut &amp; bonjour</p>")
    assert (tmp_path / "css" / "core.css").is_file()
    for f in (*FILES, "text/body.xhtml"):
        data = (tmp_path / f).read_bytes()
        assert b"{{" not in data
        assert b"\r" not in data
        parse_xml(data)
    opf = parse_xml((tmp_path / "content.opf").read_bytes())
    ns = {"d": "http://purl.org/dc/elements/1.1/"}
    assert [e.text for e in opf.xpath("//d:creator", namespaces=ns)] == [
        "A & B",
        "C <D>",
    ]
    assert opf.xpath("//d:creator/@id", namespaces=ns) == ["author-1", "author-2"]
    assert opf.xpath("//d:source", namespaces=ns)[0].text == "https://x.org/?a=1&b=2"
    ns["o"] = "http://www.idpf.org/2007/opf"
    assert opf.xpath("//d:title/text()", namespaces=ns) == ['T "x" & <y>']
    author_roles = opf.xpath(
        "//o:meta[@property='role' and text()='aut']/@refines", namespaces=ns
    )
    assert author_roles == [
        "#author-1",
        "#author-2",
    ]
    assert opf.xpath("//d:contributor[@id='translator']/text()", namespaces=ns) == [
        "Tr & Co"
    ]
    assert opf.xpath("//d:contributor[@id='illustrator']/text()", namespaces=ns) == [
        "Ill <i>"
    ]
    assert not opf.xpath(
        "//*[@id='cover.xhtml' or @idref='cover.xhtml' or @name='cover']"
    )
    ids = set(opf.xpath("//@id"))
    assert all(ref[1:] in ids for ref in opf.xpath("//@refines"))
    assert not opf.xpath(
        "//*[@id='contributor-src' or @id='contributor-prod' or @id='contributor-art']"
    )
    toc = parse_xml((tmp_path / "toc.xhtml").read_bytes())
    assert toc.get(XML_LANG) == "fr-CA"
    body = parse_xml((tmp_path / "text" / "body.xhtml").read_bytes())
    assert "Salut & bonjour" in "".join(body.itertext())


def test_optional_elements_removed(tmp_path: Path) -> None:
    """Absent optional fields leave no trace in the output."""
    write_metadata_files(tmp_path, DraftMetadata(["Hugo"], "Titre", "fr"))
    write_body(tmp_path, DraftMetadata(["Hugo"], "Titre", "fr"))
    text = _all_text(tmp_path)
    for needle in ("translator", "illustrator", 'id="source"', "mailto", "<dc:source"):
        assert needle not in text
    body = etree.parse(str(tmp_path / "text" / "body.xhtml")).getroot()
    assert [etree.QName(c).localname for c in body[1][0]] == ["h2"]  # stub section


def test_mimetype_and_container(tmp_path: Path) -> None:
    """Helper files are written as expected."""
    write_mimetype(tmp_path)
    write_container(tmp_path / "META-INF")
    assert (tmp_path / "mimetype").read_bytes() == b"application/epub+zip"
    assert b"epub/content.opf" in (tmp_path / "META-INF" / "container.xml").read_bytes()


def test_body_template_without_body_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A malformed body template reports an error instead of failing implicitly."""

    def parse_template(_name: str):
        return etree.fromstring("<html/>")

    monkeypatch.setattr(metadata_writer, "_parse_template", parse_template)
    with pytest.raises(DraftBuilderError, match="Body template has no body element"):
        write_body(tmp_path, DraftMetadata(["Hugo"], "Titre", "fr"), "<p>text</p>")


XHTML_FILES = tuple(f for f in FILES if f.endswith(".xhtml"))
_name = st.from_regex(r"[A-Z][a-z]{3,10}", fullmatch=True)


# Feature: create-draft-command, Property 8: Optional metadata appears if and only if provided  # noqa: E501
@settings(max_examples=100, deadline=None)
@given(
    translator=st.none() | _name.map(lambda n: f"Tr{n}"),
    illustrator=st.none() | _name.map(lambda n: f"Il{n}"),
)
def test_optional_metadata_iff_provided(
    translator: str | None, illustrator: str | None
) -> None:
    """Translator and illustrator names appear if and only if provided.

    **Validates: Requirements 2.4, 3.3**
    """
    with tempfile.TemporaryDirectory() as d:
        epub = Path(d)
        md = DraftMetadata(
            ["Hugo"], "Titre", "fr", translator=translator, illustrator=illustrator
        )
        write_metadata_files(epub, md)
        text = _all_text(epub)
    for name, role in ((translator, "translator"), (illustrator, "illustrator")):
        assert (name is not None and name in text) is (name is not None)
        assert (f'id="{role}"' in text) is (name is not None)


def test_language_attributes_on_every_xhtml_root(tmp_path: Path) -> None:
    """Every XHTML root carries both ``xml:lang`` and ``lang``.

    **Validates: Requirements 3.3**
    """
    write_metadata_files(tmp_path, DraftMetadata(["Hugo"], "Titre", "fr-CA"))
    for f in XHTML_FILES:
        root = parse_xml((tmp_path / f).read_bytes())
        assert root.get(XML_LANG) == "fr-CA", f
        assert root.get("lang") == "fr-CA", f
    opf = parse_xml((tmp_path / "content.opf").read_bytes())
    ns = {"d": "http://purl.org/dc/elements/1.1/"}
    assert opf.xpath("//d:language", namespaces=ns)[0].text == "fr-CA"


def test_special_characters_still_parse(tmp_path: Path) -> None:
    """Values containing ``& < > "`` yield well-formed files.

    **Validates: Requirements 3.6**
    """
    md = DraftMetadata(
        ['A&<>"B'], 'T&<>"', "fr", 'Tr&<>"', 'Il&<>"', 'a&<>"@b.c', "https://x/?a=1&b=2"
    )
    write_metadata_files(tmp_path, md)
    for f in FILES:
        parse_xml((tmp_path / f).read_bytes())


def test_written_files_are_clean_fixed_points(tmp_path: Path) -> None:
    """Every written file is ``clean``'s formatted output, without template comments.

    **Validates: Requirements 2.3, 3.5**
    """
    md = DraftMetadata(["Hugo"], "Les Misérables", "fr", source_url="https://x/?a=1")
    epub = tmp_path / "epub"
    write_metadata_files(epub, md)
    write_body(epub, md, "<p>Salut &amp; <i>bonjour</i></p>")
    write_container(tmp_path / "META-INF")
    paths = [*(epub / f for f in (*FILES, "text/body.xhtml", "css/core.css"))]
    paths.append(tmp_path / "META-INF" / "container.xml")
    for path in paths:
        text = path.read_bytes().decode("utf-8")
        assert format_text(path, text) == text, path
        assert "Placeholders:" not in text, path
