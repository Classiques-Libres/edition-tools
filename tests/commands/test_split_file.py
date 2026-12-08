# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the split-file command (CLI layer)."""

import json
import logging
import re
from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from edition_tools.commands import split_file as module
from edition_tools.commands.clef_command import CMD_REGISTRY
from edition_tools.commands.split_file import SplitFile
from edition_tools.i18n import I18n

RunCli = Callable[..., CompletedProcess[str]]

MARKER = "<!--file-split-->"
FR_ROOT = '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="fr" lang="fr">'
TWO_CHAPTERS = f"{FR_ROOT}\n<p>Un</p>\n{MARKER}\n<p>Deux</p>\n</html>\n"
SRC = Path(module.__file__)
LIB_SRC = SRC.parent.parent / "lib" / "chapter_splitter.py"
LOCALES_DIR = SRC.parent.parent / "locales"


def _parse(argv: list[str]) -> Namespace:
    """Parse ``argv`` with the real split-file parser."""
    return SplitFile().build_parser(ArgumentParser()).parse_args(argv)


def _main(argv: list[str]) -> int:
    """Run the command in-process and return its exit status (0 on success)."""
    try:
        SplitFile().main(_parse(argv))
    except SystemExit as exc:
        assert isinstance(exc.code, int)
        return exc.code
    return 0


def _source(tmp_path: Path, content: str | bytes = TWO_CHAPTERS) -> Path:
    """Write ``content`` as the source file and return its path."""
    path = tmp_path / "book.xhtml"
    if isinstance(content, str):
        content = content.encode("utf-8")
    path.write_bytes(content)
    return path


def _out(tmp_path: Path) -> Path:
    """Return the (not yet created) output directory of a test."""
    return tmp_path / "out"


def _fails(argv: list[str], out: Path, caplog: pytest.LogCaptureFixture) -> str:
    """Assert the run exits 1 and writes nothing; return the logged errors."""
    with caplog.at_level(logging.INFO):
        assert _main(argv) == 1
    assert not out.exists() or list(out.iterdir()) == []
    return " ".join(r.getMessage() for r in caplog.records if r.levelname == "ERROR")


# --- Command line interface ---------------------------------------------------


def test_registered_name() -> None:
    """The command is registered as ``split-file``."""
    assert CMD_REGISTRY["split-file"] is SplitFile


def test_help_lists_options(run_cli: RunCli) -> None:
    """``split-file -h`` exits 0 and lists every option."""
    result = run_cli("split-file", "-h")
    assert result.returncode == 0
    for option in (
        "--filename-format",
        "--start-at",
        "--template-file",
        "--language",
        "--output-dir",
        "--force",
    ):
        assert option in result.stdout


def test_defaults(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Options default to the documented values; output dir is the cwd."""
    monkeypatch.chdir(tmp_path)
    args = _parse(["book.xhtml"])
    assert args.filename == "book.xhtml"
    assert args.filename_format == "chapter-%n.xhtml"
    assert args.start_at == "1"
    assert args.template_file is None
    assert args.language is None
    assert args.output_dir == tmp_path
    assert args.force is False


@pytest.mark.parametrize("extra", [[], ["a.xhtml", "b.xhtml"]])
def test_positional_count_is_usage_error(
    run_cli: RunCli, tmp_path: Path, extra: list[str]
) -> None:
    """A missing or extra positional argument exits 2 and writes nothing."""
    out = _out(tmp_path)
    result = run_cli("split-file", "-o", str(out), *extra)
    assert result.returncode == 2
    assert "usage" in result.stderr.lower()
    assert not out.exists()


@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5", "٣"])
def test_bad_start_at(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, value: str
) -> None:
    """A non-positive or non-decimal ``--start-at`` exits 1 naming the option."""
    out = _out(tmp_path)
    argv = [str(_source(tmp_path)), "-o", str(out), f"--start-at={value}"]
    assert "--start-at" in _fails(argv, out, caplog)


@pytest.mark.parametrize(
    ("value", "reason"),
    [("chapter.xhtml", "%n"), ("sub/chapter-%n.xhtml", "/"), ("a\\%n.xhtml", "\\")],
)
def test_bad_filename_format(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, value: str, reason: str
) -> None:
    """A format without ``%n`` or with a separator exits 1 naming the option."""
    out = _out(tmp_path)
    argv = [str(_source(tmp_path)), "-o", str(out), "-f", value]
    message = _fails(argv, out, caplog)
    assert "--filename-format" in message
    assert reason in message


def test_missing_source(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A missing source file exits 1 naming the path."""
    out = _out(tmp_path)
    missing = tmp_path / "nope.xhtml"
    assert str(missing) in _fails([str(missing), "-o", str(out)], out, caplog)


def test_source_is_directory(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A source that is not a regular file exits 1 naming the path."""
    out = _out(tmp_path)
    folder = tmp_path / "folder"
    folder.mkdir()
    assert str(folder) in _fails([str(folder), "-o", str(out)], out, caplog)


def test_missing_template(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A missing ``--template-file`` exits 1 naming the option."""
    out = _out(tmp_path)
    argv = [str(_source(tmp_path)), "-o", str(out), "-t", str(tmp_path / "no.xhtml")]
    assert "--template-file" in _fails(argv, out, caplog)


# --- Reading inputs -----------------------------------------------------------


def test_single_bom_stripped_second_kept(tmp_path: Path) -> None:
    """One leading BOM is removed from source and template; a second one is kept."""
    out = _out(tmp_path)
    source = _source(tmp_path, "\ufeff\ufeff" + FR_ROOT + "<p>x</p></html>")
    template = tmp_path / "tpl.xhtml"
    template.write_text("\ufeff[{{TEXT}}]", encoding="utf-8")
    assert _main([str(source), "-o", str(out), "-t", str(template)]) == 0
    written = (out / "chapter-1.xhtml").read_text(encoding="utf-8")
    assert written == "[\ufeff" + FR_ROOT + "<p>x</p></html>]"


def test_custom_template_used(tmp_path: Path) -> None:
    """``--template-file`` replaces the packaged template."""
    out = _out(tmp_path)
    template = tmp_path / "tpl.xhtml"
    template.write_text("{{LANGUAGE}}|{{ID}}|{{NUMBER}}|{{NUMERAL}}", encoding="utf-8")
    assert _main([str(_source(tmp_path)), "-o", str(out), "-t", str(template)]) == 0
    assert (out / "chapter-2.xhtml").read_text(encoding="utf-8") == "fr|chapter-2|2|II"


def test_default_template_used(tmp_path: Path) -> None:
    """Without ``--template-file`` the packaged chapter template is used."""
    out = _out(tmp_path)
    assert _main([str(_source(tmp_path)), "-o", str(out)]) == 0
    written = (out / "chapter-1.xhtml").read_text(encoding="utf-8")
    assert 'epub:type="bodymatter chapter"' in written
    assert '<section id="chapter-1"' in written
    assert "<title>I</title>" in written
    assert "{{" not in written


def test_invalid_utf8_source(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A source that is not valid UTF-8 exits 1 naming the file."""
    out = _out(tmp_path)
    source = _source(tmp_path, b"<html lang='fr'>\xff</html>")
    message = _fails([str(source), "-o", str(out)], out, caplog)
    assert str(source) in message
    assert "UTF-8" in message


def test_invalid_utf8_template(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A template that is not valid UTF-8 exits 1 naming the option."""
    out = _out(tmp_path)
    template = tmp_path / "tpl.xhtml"
    template.write_bytes(b"\xff{{TEXT}}")
    argv = [str(_source(tmp_path)), "-o", str(out), "-t", str(template)]
    message = _fails(argv, out, caplog)
    assert "--template-file" in message
    assert "UTF-8" in message


@pytest.mark.parametrize("content", ["", " \n\t\r\n", "\ufeff  \n"])
def test_empty_source(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, content: str
) -> None:
    """An empty or whitespace-only source exits 1 naming the file."""
    out = _out(tmp_path)
    source = _source(tmp_path, content)
    assert str(source) in _fails([str(source), "-o", str(out)], out, caplog)


# --- Language -----------------------------------------------------------------


def test_invalid_language_despite_root(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A malformed ``--language`` fails even if the root declares a valid one."""
    out = _out(tmp_path)
    argv = [str(_source(tmp_path)), "-o", str(out), "-l", "not a tag"]
    assert "not a tag" in _fails(argv, out, caplog)


def test_language_option_used_verbatim(tmp_path: Path) -> None:
    """A valid ``--language`` overrides the root attribute, unchanged."""
    out = _out(tmp_path)
    assert _main([str(_source(tmp_path)), "-o", str(out), "-l", "en-GB"]) == 0
    written = (out / "chapter-1.xhtml").read_text(encoding="utf-8")
    assert 'xml:lang="en-GB" lang="en-GB"' in written


def test_language_required(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Without ``--language`` or a root attribute, the run fails naming the option."""
    out = _out(tmp_path)
    source = _source(tmp_path, "<html><p>x</p></html>")
    assert "--language" in _fails([str(source), "-o", str(out)], out, caplog)


def test_language_error_leaves_existing_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A language error leaves a pre-existing output file unchanged."""
    out = _out(tmp_path)
    out.mkdir()
    existing = out / "chapter-1.xhtml"
    existing.write_bytes(b"old")
    source = _source(tmp_path, "<html><p>x</p></html>")
    with caplog.at_level(logging.INFO):
        assert _main([str(source), "-o", str(out), "--force"]) == 1
    assert [p.name for p in out.iterdir()] == ["chapter-1.xhtml"]
    assert existing.read_bytes() == b"old"


# --- Successful run, warnings, render errors ----------------------------------


def test_success_writes_chapters_in_order(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Chapters are written in order, with one info line per file, exit 0."""
    out = _out(tmp_path) / "nested"
    source = _source(tmp_path, f"{FR_ROOT}\n<p>1</p>\n{MARKER}\n<p>2</p>\n{MARKER}\n3")
    with caplog.at_level(logging.INFO):
        assert _main([str(source), "-o", str(out), "-s", "7"]) == 0
    names = ["chapter-7.xhtml", "chapter-8.xhtml", "chapter-9.xhtml"]
    assert sorted(p.name for p in out.iterdir()) == names
    infos = [r.getMessage() for r in caplog.records if r.levelname == "INFO"]
    assert len(infos) == 3
    for info, name in zip(infos, names, strict=True):
        assert info.endswith(name)
    assert "<p>2</p>\n" in (out / "chapter-8.xhtml").read_text(encoding="utf-8")


def test_no_marker_warns_once(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """A source without marker logs one warning and writes one chapter."""
    out = _out(tmp_path)
    source = _source(tmp_path, f"{FR_ROOT}<p>x</p></html>")
    with caplog.at_level(logging.INFO):
        assert _main([str(source), "-o", str(out)]) == 0
    warnings = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert len(warnings) == 1
    assert str(source) in warnings[0]
    assert [p.name for p in out.iterdir()] == ["chapter-1.xhtml"]


def test_render_error_writes_nothing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A chapter number above 3999 exits 1 naming it and writes nothing."""
    out = _out(tmp_path)
    argv = [str(_source(tmp_path)), "-o", str(out), "-s", "3999"]
    assert "4000" in _fails(argv, out, caplog)


def test_library_error_logs_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A library error (consecutive markers) logs exactly one error and exits 1."""
    out = _out(tmp_path)
    source = _source(tmp_path, f"{FR_ROOT}\na\n{MARKER}\n  \n{MARKER}\nb")
    _fails([str(source), "-o", str(out)], out, caplog)
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert len(errors) == 1
    assert "line 5" in errors[0].getMessage()


# --- Internationalization and output channel ----------------------------------


def _used_keys() -> set[str]:
    """Return every ``_("...")`` key used by the command and its library."""
    pattern = re.compile(r"""\b_\(\s*["']([^"']+)["']""")
    text = SRC.read_text(encoding="utf-8") + LIB_SRC.read_text(encoding="utf-8")
    return set(pattern.findall(text))


@pytest.mark.parametrize("lang", ["en", "fr"])
def test_every_key_in_locale(lang: str) -> None:
    """Every key used through ``_()`` has a non-empty text in both locales."""
    data = json.loads((LOCALES_DIR / f"{lang}.json").read_text(encoding="utf-8"))
    namespace = data["split-file"]
    keys = _used_keys()
    assert {"description.short", "force.help", "info.file-written"} <= keys
    for key in keys:
        assert namespace.get(key), f"{lang}: {key}"


def test_unknown_locale_falls_back_to_en() -> None:
    """An unknown user locale uses the English text."""
    en = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
    text = I18n("split-file", "xx").gettranslation("description.short")
    assert text == en["split-file"]["description.short"]


def test_no_print_call() -> None:
    """The command and its library never call ``print``."""
    for path in (SRC, LIB_SRC):
        assert "print(" not in path.read_text(encoding="utf-8")
