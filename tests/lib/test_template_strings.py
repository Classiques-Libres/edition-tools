# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for ``lib.template_strings`` and its use by ``lib.metadata_writer``."""

import json
import logging
import re
import tempfile
from importlib import resources
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from classiques_libres_tools.lib.language_tag import (
    LANGUAGE_TAG_RE,
    primary_subtag,
)
from classiques_libres_tools.lib.metadata_writer import (
    DraftMetadata,
    write_metadata_files,
)
from classiques_libres_tools.lib.template_strings import load_strings
from classiques_libres_tools.lib.typography.registry import apply_typography
from classiques_libres_tools.lib.xml_writer import parse_xml

_DATA = resources.files("classiques_libres_tools") / "data" / "templates"
_SUPPORTED = {
    p.name.removesuffix(".json")
    for p in (_DATA / "strings").iterdir()
    if p.name.endswith(".json")
}
_XHTML = "{http://www.w3.org/1999/xhtml}"
_TEXT_FILES = ("titlepage", "colophon", "imprint", "uncopyright")


def _raw(lang: str) -> dict[str, str]:
    """Return the parsed ``strings/<lang>.json`` file."""
    return json.loads((_DATA / "strings" / f"{lang}.json").read_text(encoding="utf-8"))


def _h2(epub: Path, name: str) -> str:
    """Return the heading text of ``text/<name>.xhtml``."""
    root = parse_xml((epub / "text" / f"{name}.xhtml").read_bytes())
    return "".join(root.find(f".//{_XHTML}h2").itertext())


def _write(epub: Path, tag: str, **kwargs: object) -> None:
    """Write the metadata files for language ``tag``."""
    write_metadata_files(epub, DraftMetadata(["Auteur"], "Titre", tag, **kwargs))


_tags = st.one_of(
    st.sampled_from(["fr", "en", "FR", "fr-CA", "en-US", "de", "zh-Hant", "xyz"]),
    st.from_regex(LANGUAGE_TAG_RE, fullmatch=True),
)
# No braces, no control/unassigned/surrogate chars (not XML-safe).
_values = st.text(
    st.characters(blacklist_characters="{}", blacklist_categories=("Cc", "Cs", "Cn")),
    min_size=1,
    max_size=20,
)


# Feature: create-draft-command, Property 25: Template strings follow the book language
@settings(max_examples=100, deadline=None)
@given(
    tag=_tags,
    title=_values,
    authors=st.lists(_values, min_size=1, max_size=3),
    translator=st.one_of(st.none(), _values),
)
def test_property_template_strings_follow_language(
    tag: str, title: str, authors: list[str], translator: str | None
) -> None:
    """Generated files hold no placeholder and use the language's strings.

    **Validates: Requirements 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8**
    """
    supported = primary_subtag(tag) in _SUPPORTED
    with tempfile.TemporaryDirectory() as tmp:
        epub = Path(tmp) / "epub"
        write_metadata_files(
            epub, DraftMetadata(authors, title, tag, translator=translator)
        )
        for f in ("content.opf", "toc.xhtml"):
            assert "{{" not in (epub / f).read_text(encoding="utf-8")
        for name in _TEXT_FILES:
            assert "{{" not in (epub / "text" / f"{name}.xhtml").read_text(
                encoding="utf-8"
            )
        lang = primary_subtag(tag) if supported else "en"
        raw = _raw(lang)
        for name in ("imprint", "uncopyright"):
            expected = apply_typography(tag, raw[f"{name}-heading"])
            assert _h2(epub, name) == expected
        if not supported:
            assert load_strings(tag) == _raw("en")


def test_fr_and_en_differ() -> None:
    """French and English strings are different and reach the output."""
    assert load_strings("fr") != load_strings("en")
    with tempfile.TemporaryDirectory() as tmp:
        fr, en = Path(tmp) / "fr", Path(tmp) / "en"
        _write(fr, "fr")
        _write(en, "en")
        assert _h2(fr, "imprint") == apply_typography(
            "fr", _raw("fr")["imprint-heading"]
        )
        assert _h2(en, "imprint") == apply_typography(
            "en", _raw("en")["imprint-heading"]
        )
        assert _h2(fr, "uncopyright") != _h2(en, "uncopyright")


def test_unsupported_language_gives_english_and_logs_each_call(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unsupported language returns English and logs info on every call."""
    assert "qq" not in _SUPPORTED
    with caplog.at_level(logging.INFO):
        for expected in (1, 2):
            assert load_strings("qq-XX") == _raw("en")
            msgs = [r for r in caplog.records if r.levelno == logging.INFO]
            assert len(msgs) == expected
            assert "qq" in msgs[-1].getMessage()


def test_supported_language_does_not_log(caplog: pytest.LogCaptureFixture) -> None:
    """A supported language produces no info message."""
    with caplog.at_level(logging.INFO):
        load_strings("fr-CA")
    assert not caplog.records


def test_fr_keys_subset_of_en_keys() -> None:
    """Every other language only defines keys that English defines."""
    en = set(_raw("en"))
    for lang in _SUPPORTED:
        assert set(_raw(lang)) <= en, lang


def test_template_keys_exist_in_en() -> None:
    """Every ``{{T:key}}`` used by a template exists in en.json."""
    en = set(_raw("en"))
    used: set[str] = set()
    for p in _DATA.iterdir():
        if p.name.endswith((".xhtml", ".opf", ".xml")):
            used |= set(re.findall(r"\{\{T:([^{}]+)\}\}", p.read_text("utf-8")))
    assert used
    assert used <= en


def test_leading_trailing_spaces_preserved() -> None:
    """Values keep their spaces, in load_strings and in the written files."""
    en = _raw("en")
    padded = {k for k, v in en.items() if v != v.strip()}
    assert padded
    strings = load_strings("en")
    for key in padded:
        assert strings[key] == en[key]
    with tempfile.TemporaryDirectory() as tmp:
        epub = Path(tmp)
        _write(epub, "en")
        root = parse_xml((epub / "text" / "colophon.xhtml").read_bytes())
        author = root.xpath("//*[@id='author']")[0]
        before = apply_typography("en", en["colophon-author-before"])
        assert author.getprevious().tail.endswith(before)


@pytest.mark.parametrize(
    "tag", ["../fr", "..-x", "fr/../en", "en\\..", "/etc/passwd", "f\x00r", "fr.json"]
)
def test_path_traversal_tags_not_opened(
    tag: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Tags shaped like paths fall back to English without opening files."""
    with caplog.at_level(logging.INFO):
        assert load_strings(tag) == _raw("en")
    assert any(r.levelno == logging.INFO for r in caplog.records)
