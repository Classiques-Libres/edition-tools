# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the build-toc command (CLI layer)."""

import logging
import os
from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.commands.build_toc import BuildToc
from edition_tools.lib import cleaner, files
from edition_tools.lib.opf_project import OPF_NAMESPACE
from edition_tools.lib.toc_generator import (
    _NAV,  # pyright: ignore[reportPrivateUsage]
    _OL,  # pyright: ignore[reportPrivateUsage]
    Landmark,
    TocItem,
    _landmark_list,  # pyright: ignore[reportPrivateUsage]
    _replace_ol,  # pyright: ignore[reportPrivateUsage]
    _toc_list,  # pyright: ignore[reportPrivateUsage]
)
from edition_tools.lib.xhtml import fix_epub_namespace

RunCli = Callable[..., CompletedProcess[str]]

CONTAINER = (
    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
    '<rootfiles><rootfile full-path="epub/content.opf"/></rootfiles></container>'
)
OPF = (
    f'<package xmlns="{OPF_NAMESPACE}" xmlns:dc="http://purl.org/dc/elements/1.1/">'
    "<metadata><dc:language>fr</dc:language><dc:title>Livre</dc:title></metadata>"
    "<manifest>"
    '<item id="toc.xhtml" href="toc.xhtml" properties="nav" '
    'media-type="application/xhtml+xml"/>'
    '<item id="c1.xhtml" href="text/c1.xhtml" media-type="application/xhtml+xml"/>'
    "</manifest>"
    '<spine><itemref idref="c1.xhtml"/></spine></package>'
)
OPF_EMPTY_SPINE = OPF.replace('<itemref idref="c1.xhtml"/>', "")
TOC = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<html xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="fr" lang="fr" '
    'class="keep">'
    "<head><title>Table</title></head><body>"
    '<nav epub:type="toc"><h2>Table</h2><ol><li><a href="old">old</a></li></ol></nav>'
    '<nav epub:type="landmarks"><h2>Repères</h2><ol/></nav></body></html>\n'
)
TOC_NO_BINDING = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
    "<body><nav><ol/></nav><nav><ol/></nav></body></html>\n"
)
TOC_ONE_NAV = TOC_NO_BINDING.replace("<nav><ol/></nav>", "", 1)
CHAPTER = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<html xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:epub="http://www.idpf.org/2007/ops">'
    "<head><title>C</title></head>"
    '<body epub:type="bodymatter">'
    '<section id="c1" epub:type="chapter"><h2>Premier</h2><p>x</p>'
    '<section id="c1-1" epub:type="subchapter"><h3>Sous</h3><p>y</p></section>'
    '</section><section id="c2" epub:type="chapter"><h2>Second</h2><p>z</p>'
    "</section></body></html>\n"
)


def _project(
    root: Path,
    opf: str = OPF,
    toc: str = TOC,
    container: str = CONTAINER,
) -> Path:
    """Create a project with one chapter and a Toc_File; return its directory."""
    meta = root / "src" / "META-INF"
    epub = root / "src" / "epub"
    meta.mkdir(parents=True)
    (epub / "text").mkdir(parents=True)
    (meta / "container.xml").write_text(container, "utf-8")
    (epub / "content.opf").write_text(opf, "utf-8")
    (epub / "toc.xhtml").write_text(toc, "utf-8")
    (epub / "text" / "c1.xhtml").write_text(CHAPTER, "utf-8")
    return root


def _opf(root: Path) -> Path:
    """Return the Metadata_File of a project made by ``_project``."""
    return (root / "src" / "epub" / "content.opf").resolve()


def _toc(root: Path) -> Path:
    """Return the Toc_File of a project made by ``_project``."""
    return (root / "src" / "epub" / "toc.xhtml").resolve()


def _snapshot(root: Path) -> dict[Path, bytes]:
    """Return the bytes of every file under ``root``."""
    return {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _main(argv: list[str]) -> int:
    """Run the command in-process and return its exit status (0 on success)."""
    args = BuildToc().build_parser(ArgumentParser()).parse_args(argv)
    try:
        BuildToc().main(args)
    except SystemExit as exc:
        assert isinstance(exc.code, int)
        return exc.code
    return 0


def _messages(caplog: pytest.LogCaptureFixture, level: str) -> list[str]:
    """Return the messages logged at ``level``."""
    return [r.getMessage() for r in caplog.records if r.levelname == level]


def _run(argv: list[str], caplog: pytest.LogCaptureFixture) -> int:
    """Run the command with DEBUG capture and return its exit status."""
    with caplog.at_level(logging.DEBUG):
        return _main(argv)


def test_no_directory_exits_2(run_cli: RunCli) -> None:
    """No directory is a usage error."""
    result = run_cli("build-toc")
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()


def test_unknown_option_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """An unknown option is a usage error and changes nothing."""
    before = _snapshot(_project(tmp_path))
    result = run_cli("build-toc", "--bogus", str(tmp_path))
    assert result.returncode == 2
    assert _snapshot(tmp_path) == before


def test_stdout_two_directories_exits_2(run_cli: RunCli, tmp_path: Path) -> None:
    """``-s`` with two directories is a usage error and changes nothing."""
    a = _project(tmp_path / "a")
    b = _project(tmp_path / "b")
    before = _snapshot(tmp_path)
    result = run_cli("build-toc", "-s", str(a), str(b))
    assert result.returncode == 2
    assert "only one directory" in result.stderr
    assert _snapshot(tmp_path) == before


def test_help(run_cli: RunCli) -> None:
    """``-h`` exits 0 and lists the options."""
    result = run_cli("build-toc", "-h")
    assert result.returncode == 0
    assert "directories" in result.stdout
    assert "--stdout" in result.stdout


def test_missing_directory_reported_first_nothing_written(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A missing directory is reported before anything is built."""
    good = _project(tmp_path / "good")
    before = _snapshot(tmp_path)
    missing = tmp_path / "nope"
    assert _run([str(good), str(missing)], caplog) == 1
    assert _messages(caplog, "ERROR") == [f"the directory does not exist: {missing}."]
    assert not _messages(caplog, "DEBUG")
    assert _snapshot(tmp_path) == before


def test_duplicate_directory_processed_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A directory given twice is built once."""
    project = _project(tmp_path)
    assert _run([str(project), str(project)], caplog) == 0
    assert _messages(caplog, "DEBUG") == [f"building {project}"]
    assert _messages(caplog, "INFO") == [f"file built: {_toc(project)}"]


@pytest.mark.parametrize("verbose", [True, False])
def test_verbose_debug_lines(run_cli: RunCli, tmp_path: Path, verbose: bool) -> None:
    """``-v`` logs one debug line per directory in order; without it, none."""
    a = _project(tmp_path / "a")
    b = _project(tmp_path / "b")
    flags = ["-v"] if verbose else []
    result = run_cli(*flags, "build-toc", str(b), str(a))
    assert result.returncode == 0
    lines = [x for x in result.stdout.splitlines() if x.startswith("DEBUG - building")]
    assert lines == (
        [f"DEBUG - building {b}", f"DEBUG - building {a}"] if verbose else []
    )


@pytest.mark.parametrize("broken", ["container", "opf"])
def test_broken_project_one_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, broken: str
) -> None:
    """A broken Container_File or Metadata_File exits 1 with one error."""
    good = _project(tmp_path / "good")
    bad = _project(tmp_path / "bad")
    if broken == "container":
        (bad / "src" / "META-INF" / "container.xml").write_text("<container", "utf-8")
    else:
        _opf(bad).write_text("<package", "utf-8")
    before = _snapshot(tmp_path)
    assert _run([str(good), str(bad)], caplog) == 1
    assert len(_messages(caplog, "ERROR")) == 1
    assert _snapshot(tmp_path) == before


def test_toc_file_with_one_nav_is_an_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A Toc_File with fewer than two ``nav`` exits 1 with one error."""
    before = _snapshot(_project(tmp_path, toc=TOC_ONE_NAV))
    assert _run([str(tmp_path)], caplog) == 1
    errors = _messages(caplog, "ERROR")
    assert len(errors) == 1
    assert "fewer than two nav" in errors[0]
    assert _snapshot(tmp_path) == before


def test_no_entries_is_an_error(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """An empty spine gives no entry: error.no-toc-items, nothing written."""
    before = _snapshot(_project(tmp_path, opf=OPF_EMPTY_SPINE))
    assert _run([str(tmp_path)], caplog) == 1
    assert _messages(caplog, "ERROR") == ["no table of contents entry was found."]
    assert _snapshot(tmp_path) == before


def test_stdout_prints_whole_file_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``-s`` prints the whole Toc_File and writes no file."""
    before = _snapshot(_project(tmp_path))
    assert _main(["-s", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("<?xml")
    assert out.endswith("</html>\n")
    assert "<head>" in out and "Premier" in out
    assert _snapshot(tmp_path) == before


def test_only_toc_file_written(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Only the Toc_File changes."""
    before = _snapshot(_project(tmp_path))
    assert _run([str(tmp_path)], caplog) == 0
    after = _snapshot(tmp_path)
    assert [p for p in after if after[p] != before[p]] == [_toc(tmp_path)]


def test_head_and_root_attributes_kept(tmp_path: Path) -> None:
    """The ``head`` and the root attributes survive the rebuild."""
    _project(tmp_path)
    assert _main([str(tmp_path)]) == 0
    text = _toc(tmp_path).read_text("utf-8")
    assert "<title>Table</title>" in text
    assert 'xml:lang="fr"' in text and 'lang="fr"' in text
    assert 'class="keep"' in text
    assert "<h2>Table</h2>" in text and "Repères" in text
    assert "old" not in text


def test_nested_lists(tmp_path: Path) -> None:
    """Items are written as nested ``ol``/``li`` according to their level."""
    _project(tmp_path)
    assert _main([str(tmp_path)]) == 0
    text = _toc(tmp_path).read_text("utf-8")
    first = text.index('href="text/c1.xhtml#c1"')
    nested = text.index('href="text/c1.xhtml#c1-1"')
    second = text.index('href="text/c1.xhtml#c2"')
    assert first < nested < second
    # the nested list opens inside the first li, before the second li
    assert text[first:nested].count("<ol") == 1
    assert text[nested:second].count("</ol>") == 1
    assert text.count("<ol") == text.count("</ol>") + text.count("<ol/>")


def test_epub_namespace_added_once(tmp_path: Path) -> None:
    """A Toc_File without ``xmlns:epub`` gets exactly one binding."""
    _project(tmp_path, toc=TOC_NO_BINDING)
    assert _main([str(tmp_path)]) == 0
    text = _toc(tmp_path).read_text("utf-8")
    assert text.count("xmlns:epub=") == 1
    assert 'xmlns:epub="http://www.idpf.org/2007/ops"' in text


def test_existing_epub_namespace_kept(tmp_path: Path) -> None:
    """An existing ``xmlns:epub`` binding is kept, not duplicated."""
    _project(tmp_path)
    assert _main([str(tmp_path)]) == 0
    text = _toc(tmp_path).read_text("utf-8")
    assert text.count("xmlns:epub=") == 1
    assert 'epub:type="toc"' in text


def test_second_run_byte_identical(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A second run changes nothing and says so."""
    _project(tmp_path)
    assert _main([str(tmp_path)]) == 0
    first = _snapshot(tmp_path)
    assert _run([str(tmp_path)], caplog) == 0
    assert _snapshot(tmp_path) == first
    assert _messages(caplog, "INFO") == ["no file needed changes."]


def test_write_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed replace exits 1 with one error and leaves no temp file."""
    before = _snapshot(_project(tmp_path))

    def replace(src: str, dst: str | Path) -> None:
        """Always fail."""
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(files.os, "replace", replace)
    assert _run([str(tmp_path)], caplog) == 1
    assert _messages(caplog, "ERROR") == [
        f"cannot write {_toc(tmp_path)}: No space left on device."
    ]
    assert _messages(caplog, "WARNING") == ["no file was rewritten."]
    assert _snapshot(tmp_path) == before
    assert os.path.exists(_toc(tmp_path))


_WORD = st.text(alphabet="abcdefgh", min_size=1, max_size=6)
_PLAIN = st.one_of(
    _WORD.map(lambda w: f"<p>{w}</p>"),
    _WORD.map(lambda w: f"<!--{w}-->"),
    _WORD.map(lambda w: f'<section id="{w}"><p>{w}</p></section>'),
)
_OLS = st.lists(
    _WORD.map(lambda w: f'<ol class="{w}"><li><a href="{w}">{w}</a></li></ol>'),
    max_size=2,
).map("".join)
_NAV_BODY = st.tuples(
    st.lists(_WORD.map(lambda w: f"<h2>{w}</h2>"), max_size=1),
    _OLS,
    st.lists(_WORD.map(lambda w: f"<p>{w}</p>"), max_size=2),
).map(lambda t: "".join(t[0]) + t[1] + "".join(t[2]))
_TOC_FILE = st.tuples(
    st.lists(_WORD, max_size=2),  # extra head meta
    st.lists(_WORD, max_size=2),  # extra root attributes
    st.lists(_PLAIN, max_size=2),
    _NAV_BODY,
    st.lists(_PLAIN, max_size=2),
    _NAV_BODY,
    st.lists(_PLAIN, max_size=2),
    _OLS,
).map(
    lambda t: (
        '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" lang="fr"'
        + "".join(f' data-{w}="{w}"' for w in dict.fromkeys(t[1]))
        + "><head><title>T</title>"
        + "".join(f'<meta name="{w}" content="{w}"/>' for w in t[0])
        + "</head><body>"
        + "".join(t[2])
        + f'<nav epub:type="toc">{t[3]}</nav>'
        + "".join(t[4])
        + f'<nav epub:type="landmarks">{t[5]}</nav>'
        + "".join(t[6])
        + f"<nav><ol><li>{'x'}</li></ol>{t[7]}</nav></body></html>"
    )
)
_LEVELS = st.lists(st.tuples(st.integers(1, 3), _WORD), min_size=1, max_size=6)
_LANDMARKS = st.lists(
    st.tuples(_WORD, st.sampled_from(["titlepage", "bodymatter", "backmatter index"])),
    min_size=1,
    max_size=4,
)


def _splice(
    tree: LxmlElementTree, levels: list[tuple[int, str]], marks: list[tuple[str, str]]
) -> None:
    """Splice freshly generated lists into the first two ``nav``, like ``main``."""
    items: list[TocItem] = []
    for level, word in levels:
        a = etree.Element("{http://www.w3.org/1999/xhtml}a")
        a.text = word
        items.append(TocItem(level, f"text/{word}.xhtml", a))
    landmarks = [Landmark(kind, f"text/{w}.xhtml", w) for w, kind in marks]
    navs = list(tree.getroot().iter(_NAV))[:2]
    _replace_ol(navs[0], _toc_list(items))
    _replace_ol(navs[1], _landmark_list(landmarks))
    fix_epub_namespace(tree)


def _stripped(tree: LxmlElementTree) -> bytes:
    """Serialize a copy of the tree without the ``ol`` of its first two ``nav``."""
    root = etree.fromstring(etree.tostring(tree.getroot()))
    for nav in list(root.iter(_NAV))[:2]:
        for ol in [c for c in nav if c.tag == _OL]:
            nav.remove(ol)
    return etree.tostring(root)


# Feature: build-commands, Property 17: ToC splice touches only its two nav ol children
@settings(max_examples=100, deadline=None)
@given(text=_TOC_FILE, levels=_LEVELS, marks=_LANDMARKS)
def test_property_toc_splice_touches_only_two_ol(
    text: str, levels: list[tuple[int, str]], marks: list[tuple[str, str]]
) -> None:
    """**Validates: Requirements 14.1, 14.4**.

    Only the ``ol`` children of the first two ``nav`` change, they hold exactly
    the generated entries, and a second splice changes nothing.
    """
    path = Path("toc.xhtml")
    tree = cleaner.parse_markup(text, path=path, ns="build-toc")
    before = _stripped(tree)
    _splice(tree, levels, marks)
    assert _stripped(tree) == before
    navs = list(tree.getroot().iter(_NAV))[:2]
    for nav, hrefs in zip(
        navs,
        (
            [f"text/{w}.xhtml" for _lv, w in levels],
            [f"text/{w}.xhtml" for w, _k in marks],
        ),
        strict=True,
    ):
        (ol,) = [c for c in nav if c.tag == _OL]
        assert [a.get("href") for a in ol.iter("{*}a")] == hrefs
    first = cleaner.format_tree(tree, path=path, ns="build-toc")
    again = cleaner.parse_markup(first, path=path, ns="build-toc")
    _splice(again, levels, marks)
    assert cleaner.format_tree(again, path=path, ns="build-toc") == first
