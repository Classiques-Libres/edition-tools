# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the chapter template and edition_tools.lib.chapter_splitter."""

import errno
import os
import re
import xml.etree.ElementTree as ET
from importlib.resources import files
from itertools import pairwise
from pathlib import Path

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from edition_tools.lib import chapter_splitter
from edition_tools.lib.chapter_splitter import (
    SPLIT_MARKER,
    Chapter,
    detect_language,
    plan_chapters,
    render_chapter,
    split_into_chapters,
    to_roman,
    write_chapters,
)
from edition_tools.lib.errors import SplitFileError
from edition_tools.lib.language_tag import is_valid_language_tag

XHTML = "{http://www.w3.org/1999/xhtml}"
EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

# Read once: file I/O inside property tests trips Hypothesis deadlines on /mnt/c.
_TEMPLATE = (
    files("edition_tools")
    .joinpath("data/templates/chapter.xhtml")
    .read_text(encoding="utf-8")
)


# --- Packaged template (Req 2.6) ---


def test_packaged_chapter_template_is_well_formed_with_required_placeholders():
    """chapter.xhtml parses as XML and carries the placeholders Req 2.6 requires."""
    text = _TEMPLATE
    root = ET.fromstring(text.encode("utf-8"))  # raises ParseError if malformed

    assert root.tag == f"{XHTML}html"
    assert root.get(XML_LANG) == "{{LANGUAGE}}"
    assert root.get("lang") == "{{LANGUAGE}}"

    body = root.find(f"{XHTML}body")
    assert body is not None
    assert body.get(EPUB_TYPE) == "bodymatter chapter"

    section = root.find(f".//{XHTML}section")
    assert section is not None
    assert section.get("id") == "{{ID}}"

    assert text.count("{{TEXT}}") == 1
    assert section.text is not None
    assert section.text.strip() == "{{TEXT}}"
    assert len(section) == 0


# --- Splitting (Req 4) ---

# Pieces mixing blanks, CRLF/LF, non-ASCII and marker-like fragments with random text.
_PIECES = st.one_of(
    st.sampled_from([" ", "\t", "\n", "\r\n", "\u00a0", "é", "«", "»", "<!--", "-->"]),
    st.text(min_size=1, max_size=5),
)
_SEGMENTS = (
    st.lists(_PIECES, min_size=1, max_size=10)
    .map("".join)
    .filter(lambda s: s.strip() and SPLIT_MARKER not in s)
)


def _marker_alone_on_line(before: str, after: str) -> bool:
    """Return True if a marker between ``before`` and ``after`` is alone on its line."""
    return bool(re.search(r"\n[ \t]*\Z", before) and re.match(r"[ \t]*\r?\n", after))


# Feature: split-file-command, Property 1: Segment round trip
@settings(max_examples=100, deadline=None)
@given(st.lists(_SEGMENTS, min_size=1, max_size=50))
def test_split_round_trips_segments_joined_by_markers(segments: list[str]):
    """Joining non-blank segments with markers and splitting gives them back.

    **Validates: Requirements 4.1, 4.2, 4.3, 4.9, 8.2**
    """
    # A marker alone on its line takes its line break with it (Req 4.6).
    assume(not any(_marker_alone_on_line(a, b) for a, b in pairwise(segments)))
    assert split_into_chapters(SPLIT_MARKER.join(segments)) == segments


# --- Splitting edge cases (Req 4.2-4.8) ---

M = SPLIT_MARKER


def test_leading_marker_after_whitespace_gives_no_empty_first_chapter():
    """A marker preceded only by whitespace yields no empty first chapter."""
    assert split_into_chapters(f"  \n{M}\n<p>Un</p>\n") == ["<p>Un</p>\n"]


def test_trailing_marker_followed_by_whitespace_gives_no_last_chapter():
    """Whitespace after the last marker yields no chapter."""
    assert split_into_chapters(f"<p>Un</p>\n{M}\n  \n") == ["<p>Un</p>\n"]


def test_consecutive_markers_raise_naming_source_and_second_marker_line():
    """Two markers separated by blanks raise, naming the second marker's line."""
    text = f"<p>Un</p>\n{M}\n\n{M}\n<p>Deux</p>\n"
    with pytest.raises(SplitFileError) as excinfo:
        split_into_chapters(text, source="livre.xhtml")
    message = str(excinfo.value)
    assert "livre.xhtml" in message
    assert "line 4" in message


def test_several_markers_on_one_line_each_split():
    """Every marker on one line is a boundary; surrounding text is kept."""
    assert split_into_chapters(f"a{M}b{M}c") == ["a", "b", "c"]


def test_consecutive_markers_on_one_line_raise_with_that_line():
    """Blank text between two markers on the same line raises (Req 4.5)."""
    with pytest.raises(SplitFileError) as excinfo:
        split_into_chapters(f"x\na{M} {M}b", source="s.html")
    assert "s.html" in str(excinfo.value)
    assert "line 2" in str(excinfo.value)


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_lone_marker_line_drops_its_line_break(eol: str):
    """A marker alone on its line is removed with its LF or CRLF line break."""
    text = f"<p>Un</p>{eol}{M}{eol}<p>Deux</p>{eol}"
    assert split_into_chapters(text) == [f"<p>Un</p>{eol}", f"<p>Deux</p>{eol}"]


def test_no_marker_gives_one_segment_with_whole_text():
    """Without any marker the whole text is one chapter, verbatim."""
    text = "\n<p>Tout le livre</p>\r\n"
    assert split_into_chapters(text) == [text]


@pytest.mark.parametrize("text", ["", "  \n\t\r\n"])
def test_whitespace_only_input_raises_naming_source(text: str):
    """Empty or whitespace-only input without markers raises naming the source."""
    with pytest.raises(SplitFileError, match=r"vide\.html"):
        split_into_chapters(text, source="vide.html")


# --- Roman numerals (Req 5.5) ---

_ROMAN_VALUES = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}


def _parse_roman(numeral: str) -> int:
    """Reference parser: subtract a symbol's value when the next one is larger."""
    values = [_ROMAN_VALUES[c] for c in numeral]
    return sum(-v if v < nxt else v for v, nxt in pairwise([*values, 0]))


# Feature: split-file-command, Property 5: Roman numeral round trip
@settings(max_examples=100, deadline=None)
@given(st.integers(min_value=1, max_value=3999))
def test_to_roman_round_trips_through_reference_parser(number: int):
    """to_roman uses only IVXLCDM and parses back to the same integer.

    **Validates: Requirements 5.5, 8.3, 8.6**
    """
    numeral = to_roman(number)
    assert numeral
    assert set(numeral) <= set("IVXLCDM")
    assert _parse_roman(numeral) == number


# --- Numbering and file names (Req 5.1, 5.2) ---

# Literal pieces have no "%", so joining them with "%n" creates no accidental "%n".
_FORMAT_PIECES = st.lists(
    st.text(st.characters(exclude_characters="%/\\"), max_size=8),
    min_size=2,
    max_size=4,
)


@st.composite
def _plan_inputs(draw: st.DrawFn) -> tuple[int, list[str], list[str], str]:
    """Draw (start, segments, pieces, suffix) with start + N - 1 <= 3999."""
    start = draw(st.integers(min_value=1, max_value=3999))
    segments = draw(st.lists(st.text(max_size=10), max_size=min(20, 4000 - start)))
    pieces = draw(_FORMAT_PIECES)
    suffix = draw(st.sampled_from(["", ".xhtml"]))
    return start, segments, pieces, suffix


# Feature: split-file-command, Property 3: Numbering and filename formatting
@settings(max_examples=100, deadline=None)
@given(_plan_inputs())
def test_plan_chapters_numbers_in_order_and_formats_filenames(
    inputs: tuple[int, list[str], list[str], str],
):
    """Numbers run from start by 1, and every %n becomes the decimal number.

    **Validates: Requirements 5.1, 5.2, 8.6**
    """
    start, segments, pieces, suffix = inputs
    chapters = plan_chapters(segments, start, "%n".join(pieces) + suffix)

    assert [c.number for c in chapters] == list(range(start, start + len(segments)))
    assert [c.text for c in chapters] == segments
    for chapter in chapters:
        expected = str(chapter.number).join(pieces) + suffix
        assert chapter.filename == expected
        assert chapter.chapter_id == expected.removesuffix(".xhtml")


# --- Language in rendered chapters (Req 3.1) ---

_ASCII_LETTERS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _language_tag(primary: str, subtags: list[str]) -> str:
    return "-".join([primary, *subtags])


# Mixed-case primary subtag plus optional subtags (region, script, variant...).
_LANGUAGE_TAGS = st.builds(
    _language_tag,
    st.text(st.sampled_from(_ASCII_LETTERS), min_size=2, max_size=3),
    st.lists(
        st.text(st.sampled_from(_ASCII_LETTERS + "0123456789"), min_size=1, max_size=8),
        max_size=3,
    ),
).filter(is_valid_language_tag)
_SIMPLE_SEGMENTS = st.text(min_size=1, max_size=20).filter(
    lambda s: s.strip() and "{{" not in s
)


# Feature: split-file-command, Property 2: Language used verbatim in every chapter
@settings(max_examples=100, deadline=None)
@given(_LANGUAGE_TAGS, st.lists(_SIMPLE_SEGMENTS, min_size=1, max_size=10))
def test_rendered_chapters_carry_language_tag_verbatim(tag: str, segments: list[str]):
    """Every chapter rendered with the packaged template carries the exact tag.

    **Validates: Requirements 3.1, 8.6**
    """
    for chapter in plan_chapters(segments, 1, "chapter-%n.xhtml"):
        rendered = render_chapter(_TEMPLATE, chapter, tag)
        assert f'xml:lang="{tag}"' in rendered
        assert f' lang="{tag}"' in rendered


# --- Single-pass rendering (Req 5.3, 5.7, 5.8) ---

_PLACEHOLDER_PIECES = st.one_of(
    st.sampled_from(
        ["{{ID}}", "{{TEXT}}", "{{NUMBER}}", "{{NUMERAL}}", "{{LANGUAGE}}", "{{FOO}}"]
    ),
    st.sampled_from(["\\1", "\\g<0>", "\\g<1>", "\\\\", "{{", "}}", "$1"]),
    st.text(min_size=1, max_size=5),
)
_PLACEHOLDER_TEXTS = (
    st.lists(_PLACEHOLDER_PIECES, min_size=1, max_size=10)
    .map("".join)
    .filter(str.strip)
)


# Feature: split-file-command, Property 4: Single-pass rendering preserves chapter text
@settings(max_examples=100, deadline=None)
@given(_PLACEHOLDER_TEXTS)
def test_render_chapter_keeps_placeholder_like_text_unchanged(text: str):
    """Placeholder-like tokens in the chapter text survive rendering verbatim.

    **Validates: Requirements 5.3, 5.7, 5.8, 8.4, 8.6**
    """
    (chapter,) = plan_chapters([text], 1, "chapter-%n.xhtml")
    rendered = render_chapter(_TEMPLATE, chapter, "fr")

    assert text in rendered
    for token in ("{{ID}}", "{{TEXT}}"):
        assert rendered.count(token) >= text.count(token)


# --- Rendering values (Req 5.4, 5.7) ---


def test_render_chapter_fills_every_placeholder():
    """LANGUAGE, ID, NUMBER, NUMERAL and TEXT land in their places."""
    chapter = Chapter(12, "chapter-12", "chapter-12.xhtml", "<p>Texte</p>")
    template = "{{LANGUAGE}}|{{ID}}|{{NUMBER}}|{{NUMERAL}}|{{TEXT}}"
    rendered = render_chapter(template, chapter, "fr-FR")
    assert rendered == "fr-FR|chapter-12|12|XII|<p>Texte</p>"


def test_render_chapter_keeps_unknown_placeholder():
    """A ``{{NAME}}`` token with an unsupported name is left unchanged."""
    chapter = Chapter(1, "c1", "c1.xhtml", "x")
    assert render_chapter("{{FOO}} {{ID}} {{id}}", chapter, "fr") == "{{FOO}} c1 {{id}}"


# --- Roman numerals: known values and range (Req 5.5, 5.6) ---


@pytest.mark.parametrize(
    ("number", "numeral"),
    [(1, "I"), (4, "IV"), (9, "IX"), (1994, "MCMXCIV"), (3999, "MMMCMXCIX")],
)
def test_to_roman_known_values(number: int, numeral: str):
    """Standard subtractive numerals for reference values."""
    assert to_roman(number) == numeral


def test_to_roman_accepts_4999():
    """The cap is the upstream Roman_Numeral limit, 4999."""
    assert to_roman(4999) == "MMMMCMXCIX"


@pytest.mark.parametrize("number", [0, 5000])
def test_to_roman_out_of_range_raises_naming_number(number: int):
    """Numbers outside 1..4999 raise, naming the number."""
    with pytest.raises(SplitFileError, match=str(number)):
        to_roman(number)


def test_plan_chapters_past_3999_raises_naming_4000():
    """Starting at 3999 with two segments raises, naming 4000."""
    with pytest.raises(SplitFileError, match="4000"):
        plan_chapters(["a", "b"], 3999, "chapter-%n.xhtml")


# --- Language detection (Req 3.3, 3.4) ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('<html xml:lang="fr" lang="en"><body/></html>', "fr"),
        ('<html xml:lang="fr-CA"><body/></html>', "fr-CA"),
        ('<html lang="en-GB"><body/></html>', "en-GB"),
        ('<html xml:lang="not a tag!" lang="fr"><body/></html>', "fr"),
        ('<html xml:lang="" lang="de"><body/></html>', "de"),
        ("<html><body/></html>", None),
        ('<html lang="bad tag"><body/></html>', None),
        ('<html><body lang="fr"><p lang="en">x</p></body></html>', None),
        (
            (
                '<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE html>\n'
                '<!-- note --><html xml:lang="fr"><body/></html>'
            ),
            "fr",
        ),
        ("", None),
    ],
)
def test_detect_language(text: str, expected: str | None):
    """Root xml:lang wins over lang; malformed or child values are ignored."""
    assert detect_language(text) == expected


# --- All-or-nothing writer (Req 6) ---

_RENDERED = [("chapter-1.xhtml", "<p>Un</p>\n"), ("chapter-2.xhtml", "<p>Deux</p>\n")]


def _snapshot(directory: Path) -> dict[str, bytes]:
    """Return every file under ``directory`` (relative name -> bytes)."""
    return {
        str(p.relative_to(directory)): p.read_bytes()
        for p in directory.rglob("*")
        if p.is_file()
    }


def _fail_on_call(monkeypatch: pytest.MonkeyPatch, call: int) -> None:
    """Make ``Path.write_bytes`` raise ``OSError`` on its ``call``-th invocation."""
    original = Path.write_bytes
    calls: list[Path] = []

    def write_bytes(self: Path, data: bytes) -> int:
        calls.append(self)
        if len(calls) == call:
            raise OSError(errno.EIO, "simulated I/O error")
        return original(self, data)

    monkeypatch.setattr(Path, "write_bytes", write_bytes)


def test_write_chapters_writes_utf8_lf_without_bom(tmp_path: Path):
    """CRLF and lone CR become LF; the files are UTF-8 with no BOM (Req 6.1)."""
    rendered = [("a.xhtml", "<p>é</p>\r\n<p>«»</p>\r"), ("b.xhtml", "x\ry\r\nz")]
    paths = write_chapters(tmp_path, rendered, force=False)

    assert paths == [tmp_path / "a.xhtml", tmp_path / "b.xhtml"]
    assert paths[0].read_bytes() == "<p>é</p>\n<p>«»</p>\n".encode()
    assert paths[1].read_bytes() == b"x\ny\nz"
    for path in paths:
        data = path.read_bytes()
        assert b"\r" not in data
        assert not data.startswith(b"\xef\xbb\xbf")


def test_write_chapters_creates_nested_output_dir(tmp_path: Path):
    """Missing output directories are created with their parents (Req 6.2)."""
    out = tmp_path / "a" / "b" / "c"
    write_chapters(out, _RENDERED, force=False)
    assert sorted(_snapshot(out)) == ["chapter-1.xhtml", "chapter-2.xhtml"]


def test_write_chapters_output_dir_is_a_file_raises(tmp_path: Path):
    """An output path that is a regular file raises, naming it (Req 6.3)."""
    out = tmp_path / "out"
    out.write_bytes(b"not a dir")
    with pytest.raises(SplitFileError, match="out"):
        write_chapters(out, _RENDERED, force=False)
    assert _snapshot(tmp_path) == {"out": b"not a dir"}


def test_write_chapters_existing_target_without_force_changes_nothing(tmp_path: Path):
    """Without force, the first existing target in chapter order is named (Req 6.4)."""
    (tmp_path / "chapter-2.xhtml").write_bytes(b"old 2")
    (tmp_path / "chapter-3.xhtml").write_bytes(b"old 3")
    rendered = [*_RENDERED, ("chapter-3.xhtml", "<p>Trois</p>")]
    before = _snapshot(tmp_path)

    with pytest.raises(SplitFileError) as excinfo:
        write_chapters(tmp_path, rendered, force=False)

    assert "chapter-2.xhtml" in str(excinfo.value)
    assert "chapter-3.xhtml" not in str(excinfo.value)
    assert _snapshot(tmp_path) == before


def test_write_chapters_force_overwrites_and_leaves_no_backup(tmp_path: Path):
    """With force, existing targets are overwritten and backups removed (Req 6.5)."""
    (tmp_path / "chapter-1.xhtml").write_bytes(b"old")
    write_chapters(tmp_path, _RENDERED, force=True)
    assert _snapshot(tmp_path) == {
        "chapter-1.xhtml": b"<p>Un</p>\n",
        "chapter-2.xhtml": b"<p>Deux</p>\n",
    }


@pytest.mark.parametrize("force", [False, True])
def test_write_chapters_rejects_source_as_target(tmp_path: Path, force: bool):
    """The source file is never a target, with or without force (Req 6.11)."""
    source = tmp_path / "chapter-2.xhtml"
    source.write_bytes(b"source")
    with pytest.raises(SplitFileError, match="chapter-2"):
        write_chapters(tmp_path, _RENDERED, force=force, source=source)
    assert _snapshot(tmp_path) == {"chapter-2.xhtml": b"source"}


def test_write_failure_removes_created_files_and_new_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A failed write removes the files and directory created this run (Req 6.8)."""
    out = tmp_path / "out"
    _fail_on_call(monkeypatch, 2)
    with pytest.raises(SplitFileError) as excinfo:
        write_chapters(out, _RENDERED, force=False)
    assert "chapter-2.xhtml" in str(excinfo.value)
    assert "simulated I/O error" in str(excinfo.value)
    assert not out.exists()


def test_write_failure_with_force_restores_backups(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A failed forced write restores the overwritten files (Req 6.8)."""
    (tmp_path / "chapter-1.xhtml").write_bytes(b"old 1")
    (tmp_path / "keep.txt").write_bytes(b"keep")
    before = _snapshot(tmp_path)
    _fail_on_call(monkeypatch, 2)

    with pytest.raises(SplitFileError) as excinfo:
        write_chapters(tmp_path, _RENDERED, force=True)

    assert "could not be restored" not in str(excinfo.value)
    assert _snapshot(tmp_path) == before


def test_write_failure_reports_unrestorable_backup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """A backup that cannot be moved back is named in the error (Req 6.9)."""
    target = tmp_path / "chapter-1.xhtml"
    target.write_bytes(b"old 1")
    _fail_on_call(monkeypatch, 2)
    original_replace = os.replace

    def replace(
        src: str | bytes | os.PathLike[str] | os.PathLike[bytes],
        dst: str | bytes | os.PathLike[str] | os.PathLike[bytes],
    ):
        if str(src).endswith(".split-file-backup"):
            raise OSError(errno.EACCES, "simulated restore error")
        return original_replace(src, dst)

    monkeypatch.setattr(chapter_splitter.os, "replace", replace)

    with pytest.raises(SplitFileError) as excinfo:
        write_chapters(tmp_path, _RENDERED, force=True)

    message = str(excinfo.value)
    assert "could not be restored" in message
    assert str(target) in message
    # The created files are gone; only the unrestored backup remains.
    assert _snapshot(tmp_path) == {".chapter-1.xhtml.split-file-backup": b"old 1"}
