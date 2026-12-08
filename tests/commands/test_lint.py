# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the lint command."""

import contextlib
import io
import tempfile
from argparse import ArgumentParser
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.commands.lint import Lint
from edition_tools.i18n import I18n
from edition_tools.lib import lint_report, linter

RunCli = Callable[..., CompletedProcess[str]]

CONTAINER = (
    '<?xml version="1.0"?><container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
    '<rootfile full-path="epub/content.opf" '
    'media-type="application/oebps-package+xml"/></rootfiles></container>'
)
OPF = (
    '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0">'
    "<metadata><dc:language>fr</dc:language></metadata><manifest>"
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
    'properties="nav"/>'
    '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>'
    '</manifest><spine><itemref idref="a"/></spine></package>'
)
PAGE = (
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
    "<body><section>{body}</section></body></html>"
)
# An anchor without href: fires x-008 on a.xhtml.
DEFECT = "<p><a>x</a></p>"
IGNORE = (
    "<lint-ignore><file path='a.xhtml'><ignore><code>x-008</code></ignore>"
    "</file></lint-ignore>"
)


def _project(root: Path, body: str = "", ignore: str | None = None) -> Path:
    """Write a small project under ``root`` and return it."""
    files = {
        "mimetype": "application/epub+zip",
        "src/META-INF/container.xml": CONTAINER,
        "src/epub/content.opf": OPF,
        "src/epub/a.xhtml": PAGE.format(body=body),
        "src/epub/nav.xhtml": PAGE.format(body=""),
    }
    if ignore is not None:
        files["lint-ignore.xml"] = ignore
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, "utf-8")
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    """Return the bytes of every file under ``root``."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def _run_main(*argv: str) -> tuple[int, str]:
    """Run the command in process; return the exit status and stdout."""
    parser = Lint().build_parser(ArgumentParser())
    args = parser.parse_args(argv)
    out = io.StringIO()
    status = 0
    with contextlib.redirect_stdout(out):
        try:
            Lint().main(args)
        except SystemExit as exit_:
            assert exit_.code is None or isinstance(exit_.code, int)
            status = exit_.code or 0
    return status, out.getvalue()


def test_help(run_cli: RunCli) -> None:
    """``lint -h`` lists the options and exits 0."""
    proc = run_cli("lint", "-h")
    assert proc.returncode == 0, proc.stderr
    for option in ("--allow", "--skip-lint-ignore", "directories"):
        assert option in proc.stdout


def test_usage_errors(run_cli: RunCli, tmp_path: Path) -> None:
    """No directory, ``-a`` with ``-s`` and an unknown code exit 2."""
    assert run_cli("lint").returncode == 2
    both = run_cli("lint", "-a", "x-008", "-s", str(tmp_path))
    assert both.returncode == 2
    unknown = run_cli("lint", "-a", "z-999", str(tmp_path))
    assert unknown.returncode == 2
    assert "z-999" in unknown.stderr


def test_missing_directory_and_continue(run_cli: RunCli, tmp_path: Path) -> None:
    """A missing directory is logged, exit 1, and the others still run."""
    project = _project(tmp_path / "p", DEFECT)
    proc = run_cli("lint", str(tmp_path / "nope"), str(project))
    assert proc.returncode == 1
    assert "nope" in proc.stdout + proc.stderr
    assert "x-008" in proc.stdout


def test_clean_project_is_ok_with_verbose(run_cli: RunCli, tmp_path: Path) -> None:
    """A project without message exits 0; ``-v`` prints the path and OK."""
    draft = run_cli(
        "create-draft",
        *("--author", "Victor Hugo", "--title", "Les Miserables"),
        *("--language", "fr", "--output-dir", str(tmp_path)),
    )
    assert draft.returncode == 0, draft.stderr
    project = tmp_path / "victor-hugo_les-miserables"
    # The author line of the title page legitimately fires y-002 (manual review).
    (project / "lint-ignore.xml").write_text(
        "<lint-ignore><file path='text/titlepage.xhtml'><ignore><code>y-002</code>"
        "</ignore></file></lint-ignore>",
        "utf-8",
    )
    quiet = run_cli("lint", str(project))
    assert quiet.returncode == 0, quiet.stdout
    assert quiet.stdout == ""
    verbose = run_cli("-v", "lint", str(project))
    assert verbose.returncode == 0
    # -v also enables DEBUG log lines on stdout; the Report is the last two lines.
    assert verbose.stdout.splitlines()[-2:] == [str(project), "OK"]


def test_several_directories_are_labelled(run_cli: RunCli, tmp_path: Path) -> None:
    """With several directories, each one with messages is introduced by its path."""
    first = _project(tmp_path / "one", DEFECT)
    second = _project(tmp_path / "two", DEFECT)
    proc = run_cli("lint", str(first), str(second))
    assert proc.returncode == 1
    lines = proc.stdout.splitlines()
    assert lines.index(str(first)) < lines.index(str(second))


def test_ignore_file_allow_and_skip(tmp_path: Path) -> None:
    """The Ignore_File silences x-008; ``-a`` and ``-s`` bring it back."""
    project = _project(tmp_path / "p", DEFECT, IGNORE)
    assert "x-008" not in _run_main(str(project))[1]
    assert "x-008" in _run_main("-a", "x-008", str(project))[1]
    assert "x-008" in _run_main("-s", str(project))[1]


def test_second_run_identical_and_read_only(tmp_path: Path) -> None:
    """Two runs give the same Report and leave the project untouched."""
    project = _project(tmp_path / "p", DEFECT, IGNORE)
    before = _snapshot(project)
    assert _run_main(str(project)) == _run_main(str(project))
    assert _snapshot(project) == before


def test_locale_fallback_to_english() -> None:
    """A language without a locale file uses the English text; fr differs."""
    english = I18n("lint", "en").gettranslation("description.short")
    assert I18n("lint", "xx").gettranslation("description.short") == english
    assert I18n("lint", "fr").gettranslation("description.short") != english


# Feature: lint-and-build-commands, Property 1: Directories are processed once,
# in first-occurrence order
@settings(max_examples=100, deadline=None)
@given(order=st.lists(st.integers(0, 2), min_size=1, max_size=6))
def test_directories_once_in_first_occurrence_order(order: list[int]) -> None:
    """Repeated directories are linted once, in the order first given.

    **Validates: Requirements 1.2, 1.3**
    """
    with tempfile.TemporaryDirectory() as tmp:
        dirs = [_project(Path(tmp) / f"p{i}", DEFECT) for i in range(3)]
        _status, out = _run_main(*(str(dirs[i]) for i in order))
    expected = [f"p{i}" for i in dict.fromkeys(order)]
    labels = [Path(line).name for line in out.splitlines() if line.startswith(tmp)]
    if len(expected) > 1:
        assert labels == expected
    else:
        assert labels == []
    assert out.count("x-008") == len(expected)


# Feature: lint-and-build-commands, Property 5: Skipping the Ignore_File is the
# identity filter
@settings(max_examples=100, deadline=None)
@given(defect=st.booleans(), ignore=st.booleans())
def test_skip_lint_ignore_is_identity(defect: bool, ignore: bool) -> None:
    """With ``-s`` the Report is exactly the unfiltered Linter messages.

    **Validates: Requirements 4.2, 4.3**
    """
    with tempfile.TemporaryDirectory() as tmp:
        project = _project(
            Path(tmp) / "p", DEFECT if defect else "", IGNORE if ignore else None
        )
        messages = linter.lint_project(project, ns="lint")
        _status, out = _run_main("-s", str(project))
    assert out.strip() == lint_report.format_messages(messages).strip()


# Feature: lint-and-build-commands, Property 6: Lint never modifies the project
# directory
@settings(max_examples=100, deadline=None)
@given(
    defect=st.booleans(),
    ignore=st.booleans(),
    flags=st.sampled_from([[], ["-s"], ["-a", "x-008"]]),
)
def test_lint_never_modifies_project(
    defect: bool, ignore: bool, flags: list[str]
) -> None:
    """Every file keeps its bytes and no file appears or disappears.

    **Validates: Requirements 3.4, 3.5**
    """
    with tempfile.TemporaryDirectory() as tmp:
        project = _project(
            Path(tmp) / "p", DEFECT if defect else "", IGNORE if ignore else None
        )
        before = _snapshot(project)
        _run_main(*flags, str(project))
        assert _snapshot(project) == before
