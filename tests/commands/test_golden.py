# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Golden-output preservation test of every command (code-quality-refactor).

Each scenario runs ``cli.main()`` in process one or more times and records, per
run, the exit code, stdout, stderr and the log records (level and message, in
order), then the sha256 of every file left under the scenario directory. The
record was captured on the unrefactored code; scenarios are updated only when
their output intentionally changes. ``CLT_WRITE_GOLDEN=1 uv run pytest
tests/commands/test_golden.py`` (serially) writes ``golden.json`` instead of
comparing.

Only public, stable names are patched (``os.replace``, ``sys.argv``,
``sys.stdin``, ``metadata_writer.uuid``/``datetime``), so moving helpers between
modules needs no edit here.

Feature: code-quality-refactor, Property 7: Preservation - Byte-identical
command behavior.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.11**
"""

import errno
import hashlib
import io
import json
import locale
import logging
import os
import re
import sys
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import TypedDict, cast

import pytest

from edition_tools.lib import metadata_writer
from edition_tools.version import get_version_string

# ``cli`` builds its ``I18n`` at import time: pin English whatever the machine
# locale (the golden record is English), as ``conftest`` does for the commands.
_real_getlocale = locale.getlocale


def _english_locale(category: int = locale.LC_CTYPE) -> tuple[str, str]:
    return "en_US", "UTF-8"


locale.getlocale = _english_locale
try:
    from edition_tools import cli
finally:
    locale.getlocale = _real_getlocale

GOLDEN = Path(__file__).with_name("golden.json")
WRITE = os.environ.get("CLT_WRITE_GOLDEN") == "1"

XHTML_NS = 'xmlns="http://www.w3.org/1999/xhtml"'
EPUB_NS = 'xmlns:epub="http://www.idpf.org/2007/ops"'
DECL = '<?xml version="1.0" encoding="utf-8"?>\n'


def _xhtml(body: str, lang: str | None = "fr", head: str = "<title>T</title>") -> str:
    """Return an XHTML document with ``body`` (``lang`` None: no language)."""
    attrs = f' xml:lang="{lang}" lang="{lang}"' if lang is not None else ""
    return (
        f"{DECL}<html {XHTML_NS} {EPUB_NS}{attrs}>\n<head>{head}</head>\n"
        f"<body>{body}</body>\n</html>\n"
    )


class RunRecord(TypedDict):
    """Recorded output from one command invocation."""

    argv: list[str]
    exit: object
    stdout: str
    stderr: str
    records: list[list[str]]


class ScenarioRecord(TypedDict):
    """Recorded runs and files for one scenario."""

    runs: list[RunRecord]
    files: dict[str, str]


def _mask_columns(run: RunRecord) -> str:
    """Return ``run`` as JSON without lxml's ``column N``.

    The column counts the generated entity doctype, whose length depends on the
    Python version's ``html5`` table.
    """
    return re.sub(r"column \d+", "column N", json.dumps(run, sort_keys=True))


class Ctx:
    """One scenario: its directory and a runner recording each CLI run."""

    def __init__(
        self,
        tmp: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        caplog: pytest.LogCaptureFixture,
    ):
        """Keep the fixtures used by :meth:`run`."""
        self.tmp = tmp
        self.mp = monkeypatch
        self.capsys = capsys
        self.caplog = caplog
        self.runs: list[RunRecord] = []

    def write(self, name: str, content: str | bytes) -> Path:
        """Write ``content`` (UTF-8 if text, no newline translation) at ``name``."""
        path = self.tmp / name
        path.parent.mkdir(parents=True, exist_ok=True)
        data = content.encode("utf-8") if isinstance(content, str) else content
        path.write_bytes(data)
        return path

    def p(self, name: str = "") -> str:
        """Return the absolute path of ``name`` under the scenario directory."""
        return str(self.tmp / name) if name else str(self.tmp)

    def fail_replace(self, call: int) -> None:
        """Make the ``call``-th ``os.replace`` (1-based) fail with EACCES."""
        original = os.replace
        count = {"n": 0}

        def replace(
            src: str | bytes | os.PathLike[str] | os.PathLike[bytes],
            dst: str | bytes | os.PathLike[str] | os.PathLike[bytes],
            *,
            src_dir_fd: int | None = None,
            dst_dir_fd: int | None = None,
        ) -> None:
            """Fail on the chosen call, delegate otherwise."""
            count["n"] += 1
            if count["n"] == call:
                raise OSError(errno.EACCES, "Permission denied", str(dst))
            return original(src, dst, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

        self.mp.setattr(os, "replace", replace)
        self._replace = original

    def restore_replace(self) -> None:
        """Undo :meth:`fail_replace` (monkeypatch restores it at teardown anyway)."""
        os.replace = self._replace

    def run(self, *argv: str, stdin: str | None = None) -> None:
        """Run ``clet *argv`` in process and record the result."""
        self.mp.setattr(sys, "argv", ["clet", *argv])
        if stdin is not None:
            self.mp.setattr(sys, "stdin", io.StringIO(stdin))
        logging.getLogger().setLevel(logging.INFO)
        self.capsys.readouterr()
        self.caplog.clear()
        try:
            cli.main()
            code = 0
        except SystemExit as exc:
            code = 0 if exc.code is None else exc.code
        out, err = self.capsys.readouterr()
        self.runs.append(
            {
                "argv": [self.norm(a) for a in argv],
                "exit": code,
                "stdout": self.norm(out),
                "stderr": self.norm(err),
                "records": [
                    [r.levelname, self.norm(r.getMessage())]
                    for r in self.caplog.records
                ],
            }
        )

    def norm(self, text: str) -> str:
        """Replace the scenario directory and the version with placeholders."""
        text = text.replace(str(self.tmp), "<tmp>")
        # Windows separators after the placeholder become POSIX ones.
        text = re.sub(r"<tmp>[^\s'\"]*", lambda m: m.group().replace("\\", "/"), text)
        return text.replace(get_version_string(), "<version>")

    def files(self) -> dict[str, str]:
        """Return the sha256 of every file under the scenario directory."""
        return {
            p.relative_to(self.tmp).as_posix(): hashlib.sha256(
                p.read_bytes()
            ).hexdigest()
            for p in sorted(self.tmp.rglob("*"))
            if p.is_file()
        }


Scenario = Callable[[Ctx], None]
SCENARIOS: dict[str, Scenario] = {}


def scenario(func: Scenario) -> Scenario:
    """Register ``func`` as a scenario under its name without the leading ``s_``."""
    SCENARIOS[func.__name__.removeprefix("s_")] = func
    return func


# --- clean --------------------------------------------------------------------

ENTITIES = _xhtml(
    "<!-- &nbsp; in a comment -->\n"
    '<p title="caf&eacute;">A&nbsp;b &eacute;t&eacute; &amp; c&#160;d &#x26; e</p>\n'
    "<p><![CDATA[x &nbsp; y]]></p>\n"
)
PLAIN = _xhtml("<p>Only &amp; and &#160; here.</p>\n<p>  spaced   text </p>")
SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
    "<style>rect{fill:red}  circle { stroke : blue }</style>"
    '<rect x="0" y="0" width="1" height="1"/></svg>'
)
OPF_CLEAN = (
    '<?xml version="1.0" encoding="utf-8"?><package xmlns="http://www.idpf.org/2007/opf"'
    ' xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0"><metadata>'
    "<dc:title>T</dc:title><dc:language>fr</dc:language></metadata><manifest>"
    '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/></manifest>'
    '<spine><itemref idref="a"/></spine></package>'
)
CSS = (
    '@charset "utf-8";\np{margin:0;text-indent:1em}\n\n\nh1 , h2{font-weight:bold}'
    "\n/* comment */\n@media print{p{color:black}}\n"
)


@scenario
def s_clean_ok(ctx: Ctx) -> None:
    """Clean a mix of valid supported files (entities, BOM, CRLF, svg, opf, css)."""
    ctx.write("book/entities.xhtml", ENTITIES)
    ctx.write("book/plain.xhtml", PLAIN)
    ctx.write("book/bom.xhtml", b"\xef\xbb\xbf" + PLAIN.encode())
    ctx.write("book/crlf.xhtml", PLAIN.replace("\n", "\r\n"))
    ctx.write("book/image.svg", SVG)
    ctx.write("book/content.opf", OPF_CLEAN)
    ctx.write("book/core.css", CSS)
    ctx.write("book/notes.txt", "ignored")
    ctx.write("book/.hidden/skip.xhtml", "<broken")
    ctx.run("clean", ctx.p("book"))
    ctx.run("clean", ctx.p("book"))


@scenario
def s_clean_verbose(ctx: Ctx) -> None:
    """Clean with the global ``-v`` flag."""
    ctx.write("a.xhtml", PLAIN)
    ctx.write("b.css", CSS)
    ctx.run("-v", "clean", ctx.p())


@scenario
def s_clean_quiet(ctx: Ctx) -> None:
    """Clean with the global ``-q`` flag."""
    ctx.write("a.xhtml", PLAIN)
    ctx.run("-q", "clean", ctx.p())


@scenario
def s_clean_undefined_entity(ctx: Ctx) -> None:
    """An undefined named entity fails the whole batch."""
    ctx.write("a.xhtml", PLAIN)
    ctx.write("b.xhtml", _xhtml("<p>x &foo; y</p>"))
    ctx.run("clean", ctx.p())


@scenario
def s_clean_malformed(ctx: Ctx) -> None:
    """A malformed file fails the batch."""
    ctx.write("a.xhtml", _xhtml("<p>open <b>never closed</p>"))
    ctx.run("clean", ctx.p("a.xhtml"))


@scenario
def s_clean_empty(ctx: Ctx) -> None:
    """An empty xhtml file fails."""
    ctx.write("a.xhtml", b"")
    ctx.run("clean", ctx.p("a.xhtml"))


@scenario
def s_clean_invalid_utf8(ctx: Ctx) -> None:
    """A file that is not valid UTF-8 fails."""
    ctx.write("a.xhtml", b"<html>\xff\xfe</html>")
    ctx.run("clean", ctx.p("a.xhtml"))


@scenario
def s_clean_missing_target(ctx: Ctx) -> None:
    """A missing target is reported."""
    ctx.write("a.xhtml", PLAIN)
    ctx.run("clean", ctx.p("missing.xhtml"), ctx.p("a.xhtml"))


@scenario
def s_clean_unsupported_file(ctx: Ctx) -> None:
    """An explicitly named unsupported file is reported."""
    ctx.write("a.txt", "x")
    ctx.run("clean", ctx.p("a.txt"))


@scenario
def s_clean_read_error_after_format_error(ctx: Ctx) -> None:
    """Every file is read before any is formatted: the later read error wins."""
    ctx.write("a.xhtml", _xhtml("<p>broken"))
    ctx.write("b.xhtml", b"\xff")
    ctx.run("clean", ctx.p())


@scenario
def s_clean_write_failure(ctx: Ctx) -> None:
    """The second atomic replace fails: the first file stays rewritten."""
    ctx.write("a.xhtml", PLAIN)
    ctx.write("b.xhtml", PLAIN)
    ctx.write("c.xhtml", PLAIN)
    ctx.fail_replace(2)
    ctx.run("clean", ctx.p())


# --- typogrify ----------------------------------------------------------------

TYPO_FR = _xhtml(
    '<section><p>"Bonjour", dit-il ; l\'homme : oui ! Vraiment ? « Non »...</p>\n'
    "<p>Il a dit -- puis --- rien. 1/2 et 10 000 francs...</p>\n"
    '<p>Voir https://example.org/a--b?x="y" et <code>"a" -- b</code></p>\n'
    "<pre>\"pre\" -- 'kept'</pre>\n"
    '<p>Un <span xml:lang="en" lang="en">"English" -- it\'s</span> mot.</p>\n'
    '<p><img src="x.png" alt="l\'image \'citée\'"/> "a "b" c</p>\n'
    '<p>Note<a href="#n1" epub:type="noteref">1</a> ; M<sup>me</sup> X.</p>'
    "</section>"
)
TYPO_EN = _xhtml(
    "<p>\"Hello,\" he said -- it's 'fine'... Isn't it? 1/2 of '90s.</p>\n"
    '<p><img src="y.png" alt="a \'b\'"/> odd "quote</p>',
    lang="en",
)
TYPO_DE = _xhtml('<p>"Hallo" -- sagte er.</p>', lang="de")


@scenario
def s_typogrify_ok(ctx: Ctx) -> None:
    """Typogrify French, English, German and mixed-language files, then rerun."""
    ctx.write("t/fr.xhtml", TYPO_FR)
    ctx.write("t/en.xhtml", TYPO_EN)
    ctx.write("t/de.xhtml", TYPO_DE)
    ctx.run("-v", "typogrify", ctx.p("t"))
    ctx.run("typogrify", ctx.p("t"))


@scenario
def s_typogrify_no_quotes(ctx: Ctx) -> None:
    """Typogrify with ``-n``: quotes and apostrophes left alone."""
    ctx.write("fr.xhtml", TYPO_FR)
    ctx.write("en.xhtml", TYPO_EN)
    ctx.run("typogrify", "-n", ctx.p())


@scenario
def s_typogrify_errors(ctx: Ctx) -> None:
    """Missing target, then a malformed file."""
    ctx.run("typogrify", ctx.p("nope"))
    ctx.write("a.xhtml", TYPO_FR)
    ctx.write("b.xhtml", "<html><p>broken")
    ctx.run("typogrify", ctx.p())


@scenario
def s_typogrify_write_failure(ctx: Ctx) -> None:
    """The second replace fails."""
    ctx.write("a.xhtml", TYPO_FR)
    ctx.write("b.xhtml", TYPO_EN)
    ctx.write("c.xhtml", TYPO_FR)
    ctx.fail_replace(2)
    ctx.run("typogrify", ctx.p())


# --- semanticate --------------------------------------------------------------

SEM_FR = _xhtml(
    "<section><p>M. Dupont et Mme Durand, au XIXe siècle, sous Louis XIV, "
    "ont fait 5 km et 12 kg, etc. Ensuite MM. Martin et Mlle Rose.</p>\n"
    "<p>Le <abbr>Dr</abbr> X et <i>M. Y</i> au chapitre IV ; <code>M. Z</code>.</p>\n"
    "<p>Voir https://example.org/M. et 3 cm.</p></section>"
)
SEM_EN = _xhtml(
    "<p>Mr. Smith and Dr. Jones met Mrs. Brown in Chapter IV, 10 mm away, "
    "e.g. here, i.e. there, etc. Then Louis XVI left. Also Co. and St. Paul.</p>",
    lang="en",
)
SEM_DE = _xhtml("<p>Herr Dr. Müller, Kapitel IV, 5 km.</p>", lang="de")
SEM_IGNORED = _xhtml('<nav epub:type="toc"><p>M. Dupont</p></nav>')
SEM_NO_EPUB = (
    f'{DECL}<html {XHTML_NS} xml:lang="fr" lang="fr"><head><title>T</title></head>'
    "<body><p>M. Dupont au XIXe siècle, etc.</p></body></html>\n"
)
LONG = " ".join(
    f"M. A{i} et Mme B{i}, etc. Puis Dr. C{i} etc. et Louis XIV, 5 km."
    for i in range(150)
)


@scenario
def s_semanticate_ok(ctx: Ctx) -> None:
    """Semanticate fr, en, de, an Ignored_File and a file without xmlns:epub."""
    ctx.write("s/fr.xhtml", SEM_FR)
    ctx.write("s/en.xhtml", SEM_EN)
    ctx.write("s/de.xhtml", SEM_DE)
    ctx.write("s/toc.xhtml", SEM_IGNORED)
    ctx.write("s/noepub.xhtml", SEM_NO_EPUB)
    ctx.run("-v", "semanticate", ctx.p("s"))
    ctx.run("semanticate", ctx.p("s"))


@scenario
def s_semanticate_long(ctx: Ctx) -> None:
    """A long paragraph with many abbreviations and end-of-clause cases."""
    ctx.write(
        "long.xhtml", _xhtml(f"<p>{LONG}</p>\n<p>{LONG.replace('M.', 'Mr.')}</p>")
    )
    ctx.write(
        "long-en.xhtml",
        _xhtml(f"<p>{LONG.replace('M.', 'Mr.').replace('Mme', 'Mrs.')}</p>", "en"),
    )
    ctx.run("semanticate", ctx.p())


@scenario
def s_semanticate_epub_prefix_error(ctx: Ctx) -> None:
    """``epub`` bound to a wrong namespace fails the batch."""
    ctx.write("a.xhtml", SEM_FR)
    ctx.write(
        "b.xhtml",
        f'{DECL}<html {XHTML_NS} xmlns:epub="http://wrong.example/" xml:lang="fr">'
        "<head><title>T</title></head><body><p>M. X</p></body></html>\n",
    )
    ctx.run("semanticate", ctx.p())


@scenario
def s_semanticate_write_failure(ctx: Ctx) -> None:
    """The second replace fails."""
    ctx.write("a.xhtml", SEM_FR)
    ctx.write("b.xhtml", SEM_EN)
    ctx.fail_replace(2)
    ctx.run("semanticate", ctx.p())


# --- build-title --------------------------------------------------------------

TITLE_FILES = {
    "fr-hgroup.xhtml": _xhtml(
        '<section epub:type="part"><hgroup><h2 epub:type="title">Livre</h2>'
        '<p epub:type="subtitle">Le début</p></hgroup></section>'
    ),
    "en-hgroup.xhtml": _xhtml(
        '<section epub:type="part"><hgroup><h2>Book</h2><p>The <i>start</i></p>'
        "</hgroup></section>",
        "en",
    ),
    "de-hgroup.xhtml": _xhtml(
        '<section epub:type="part"><hgroup><h2>Buch</h2><p>Anfang</p></hgroup>'
        "</section>",
        "de",
    ),
    "nolang-hgroup.xhtml": _xhtml(
        '<section epub:type="part"><hgroup><h2>A</h2><p>B</p></hgroup></section>',
        None,
    ),
    "halftitle.xhtml": _xhtml(
        '<section epub:type="halftitlepage"><hgroup><h2 epub:type="fulltitle">'
        'Livre</h2><p epub:type="subtitle">Sous</p></hgroup></section>'
    ),
    "chapter.xhtml": _xhtml(
        '<section epub:type="chapter"><h2>Chapitre I<a href="#n" '
        'epub:type="noteref">1</a></h2><p>x</p></section>'
    ),
    "dedication-fr.xhtml": _xhtml(
        '<section epub:type="dedication"><p>À X</p></section>'
    ),
    "dedication-en.xhtml": _xhtml(
        '<section epub:type="dedication"><p>To X</p></section>', "en"
    ),
    "unknown-fr.xhtml": _xhtml('<section epub:type="foo-bar-baz"><p>x</p></section>'),
    "unknown-en.xhtml": _xhtml(
        '<section epub:type="foo-bar-baz"><p>x</p></section>', "en"
    ),
    "unknown-de.xhtml": _xhtml('<section epub:type="foo-bar"><p>x</p></section>', "de"),
    "titlepage.xhtml": _xhtml(
        '<section epub:type="titlepage"><h1>Titre</h1></section>'
    ),
    "frontispiece.xhtml": _xhtml(
        '<section epub:type="z3998:frontispiece"><p>x</p></section>'
    ),
    "none.xhtml": _xhtml("<p>Rien.</p>"),
    "no-title-element.xhtml": _xhtml(
        '<section epub:type="chapter"><h2>Seul</h2></section>', head=""
    ),
}


@scenario
def s_build_title_ok(ctx: Ctx) -> None:
    """Deduce titles in every language and rule; rerun changes nothing."""
    for name, content in TITLE_FILES.items():
        ctx.write(f"text/{name}", content)
    ctx.run("-v", "build-title", ctx.p("text"))
    ctx.run("build-title", ctx.p("text"))


@scenario
def s_build_title_stdout(ctx: Ctx) -> None:
    """``-s``, ``-s -n``, ``-n`` alone (exit 2), ``-s`` with two files (exit 2)."""
    a = ctx.write("a.xhtml", TITLE_FILES["fr-hgroup.xhtml"])
    b = ctx.write("b.xhtml", TITLE_FILES["en-hgroup.xhtml"])
    ctx.run("build-title", "-s", str(a))
    ctx.run("build-title", "-s", "-n", str(b))
    ctx.run("build-title", "-n", str(a))
    ctx.run("build-title", "-s", str(a), str(b))
    ctx.run("build-title", ctx.p("missing.xhtml"))


@scenario
def s_build_title_errors(ctx: Ctx) -> None:
    """Hgroup errors alone, then the compute-error-after-change quirk."""
    ctx.write("one/a.xhtml", _xhtml("<nav><hgroup><h2>X</h2></hgroup></nav>"))
    ctx.run("build-title", ctx.p("one"))
    ctx.write(
        "two/a.xhtml",
        _xhtml('<section epub:type="chapter"><hgroup/></section>'),
    )
    ctx.run("build-title", ctx.p("two"))
    ctx.write("three/a.xhtml", TITLE_FILES["fr-hgroup.xhtml"])
    ctx.write("three/b.xhtml", _xhtml("<nav><hgroup><h2>X</h2></hgroup></nav>"))
    ctx.run("build-title", ctx.p("three"))


@scenario
def s_build_title_write_failure(ctx: Ctx) -> None:
    """The second replace fails."""
    for name in ("a", "b", "c"):
        ctx.write(f"{name}.xhtml", TITLE_FILES["fr-hgroup.xhtml"])
    ctx.fail_replace(2)
    ctx.run("build-title", ctx.p())


# --- create-draft and the project build commands ------------------------------


@pytest.fixture
def frozen_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make create-draft deterministic: fixed UUID and modification date."""

    class FixedDatetime:
        """Stand-in for ``datetime`` with a fixed ``now``."""

        @staticmethod
        def now(tz: tzinfo | None = None) -> datetime:
            """Return 2026-01-02T03:04:05Z."""
            return datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)

    monkeypatch.setattr(metadata_writer.uuid, "uuid4", lambda: uuid.UUID(int=1))
    monkeypatch.setattr(metadata_writer, "datetime", FixedDatetime)


def _draft(ctx: Ctx, *options: str) -> Path:
    """Run create-draft into the scenario directory and return the project."""
    ctx.run("create-draft", *options, "--output-dir", ctx.p())
    (project,) = (p for p in ctx.tmp.iterdir() if p.is_dir())
    return project


def _build_all(ctx: Ctx, project: Path) -> None:
    """Run the four build commands on a project, twice."""
    for _round in range(2):
        ctx.run("build-title", str(project / "src" / "epub" / "text"))
        ctx.run("build-manifest", str(project))
        ctx.run("build-spine", str(project))
        ctx.run("build-toc", str(project))


@scenario
def s_draft_fr(ctx: Ctx) -> None:
    """French draft, then the build commands."""
    project = _draft(
        ctx,
        "--author",
        "Victor Hugo",
        "--title",
        "Les Misérables : roman",
        "--language",
        "fr",
    )
    _build_all(ctx, project)
    ctx.run("build-manifest", "-s", str(project))
    ctx.run("build-spine", "-s", str(project))
    ctx.run("build-toc", "-s", str(project))


@scenario
def s_draft_en(ctx: Ctx) -> None:
    """English draft with every option, then the build commands."""
    project = _draft(
        ctx,
        "--author",
        "Mary Shelley",
        "--author",
        "Percy Shelley",
        "--title",
        "Frankenstein; or, the Modern Prometheus",
        "--language",
        "en-GB",
        "--translator",
        "Nobody",
        "--illustrator",
        "Somebody",
        "--email",
        "editor@example.org",
        "--license",
        "cc-by-4.0",
    )
    _build_all(ctx, project)


@scenario
def s_draft_errors(ctx: Ctx) -> None:
    """Missing options, bad language, bad license, existing directory."""
    ctx.run("create-draft", "--title", "T", "--output-dir", ctx.p())
    ctx.run(
        "create-draft",
        "--author",
        "A",
        "--title",
        "T",
        "--language",
        "x_1",
        "--output-dir",
        ctx.p(),
    )
    ctx.run(
        "create-draft",
        "--author",
        "A",
        "--title",
        "T",
        "--language",
        "fr",
        "--license",
        "gpl",
        "--output-dir",
        ctx.p(),
    )
    ctx.run(
        "create-draft",
        "--author",
        "A",
        "--title",
        "T",
        "--language",
        "de",
        "--output-dir",
        ctx.p(),
    )
    ctx.run(
        "create-draft",
        "--author",
        "A",
        "--title",
        "T",
        "--language",
        "de",
        "--output-dir",
        ctx.p(),
    )


CONTAINER = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
    '<rootfiles><rootfile full-path="epub/content.opf" '
    'media-type="application/oebps-package+xml"/></rootfiles></container>\n'
)
PROJECT_OPF = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<package xmlns="http://www.idpf.org/2007/opf" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0" '
    'unique-identifier="uid" xml:lang="fr"><metadata>'
    '<dc:identifier id="uid">urn:uuid:0</dc:identifier>'
    "<dc:title>Livre</dc:title><dc:language>fr</dc:language></metadata>"
    "<manifest>"
    '<item id="toc.xhtml" href="toc.xhtml" properties="nav" '
    'media-type="application/xhtml+xml"/></manifest>'
    "<spine/></package>\n"
)
PROJECT_TOC = _xhtml(
    '<nav id="toc" epub:type="toc"><h2 epub:type="title">Table des matières</h2>'
    "<ol/></nav>"
    '<nav id="landmarks" epub:type="landmarks"><h2 epub:type="title">Repères</h2>'
    "<ol/></nav>",
    head="<title>Table des matières</title>",
)
PROJECT_TEXT = {
    "halftitlepage.xhtml": (
        "frontmatter",
        (
            '<section id="halftitlepage" epub:type="halftitlepage"><hgroup>'
            '<h2 epub:type="title">Livre</h2><p epub:type="subtitle">Une histoire'
            "</p></hgroup></section>"
        ),
    ),
    "dedication.xhtml": (
        "frontmatter",
        ('<section id="dedication" epub:type="dedication"><p>À X.</p></section>'),
    ),
    "part-1.xhtml": (
        "bodymatter z3998:fiction",
        (
            '<section id="part-1" epub:type="part"><hgroup><h2>'
            '<span epub:type="label">Partie</span> '
            '<span epub:type="ordinal z3998:roman">I</span></h2>'
            '<p epub:type="title">Le début</p></hgroup></section>'
        ),
    ),
    "chapter-1.xhtml": (
        "bodymatter z3998:fiction",
        (
            '<section id="part-1" epub:type="part"><section id="chapter-1" '
            'epub:type="chapter"><hgroup><h3><span epub:type="label">Chapitre</span> '
            '<span epub:type="ordinal z3998:roman">I</span></h3>'
            '<p epub:type="title">Arrivée</p></hgroup>'
            '<p>Texte<a href="endnotes.xhtml#n-1" id="noteref-1" '
            'epub:type="noteref">1</a>.</p>'
            '<section id="chapter-1-1" epub:type="subchapter"><h4>Suite</h4><p>y</p>'
            "</section></section></section>"
        ),
    ),
    "chapter-2.xhtml": (
        "bodymatter z3998:fiction",
        (
            '<section id="part-1" epub:type="part"><section id="chapter-2" '
            'epub:type="chapter"><h3 epub:type="ordinal z3998:roman">II</h3><p>z</p>'
            "</section></section>"
        ),
    ),
    "endnotes.xhtml": (
        "backmatter",
        (
            '<section id="endnotes" epub:type="endnotes"><h2 epub:type="title">Notes'
            '</h2><ol><li id="n-1" epub:type="endnote"><p>Note. <a '
            'href="chapter-1.xhtml#noteref-1" epub:type="backlink">↩</a></p></li></ol>'
            "</section>"
        ),
    ),
    "colophon.xhtml": (
        "backmatter",
        (
            '<section id="colophon" epub:type="colophon"><h2 epub:type="title">'
            "Colophon</h2><p>x</p></section>"
        ),
    ),
}


def _project(ctx: Ctx, name: str) -> Path:
    """Write the hand-written project under ``name`` and return its directory."""
    ctx.write(f"{name}/src/META-INF/container.xml", CONTAINER)
    ctx.write(f"{name}/src/epub/content.opf", PROJECT_OPF)
    ctx.write(f"{name}/src/epub/toc.xhtml", PROJECT_TOC)
    ctx.write(f"{name}/src/epub/css/core.css", CSS)
    ctx.write(f"{name}/src/epub/images/logo.svg", SVG)
    for file, (matter, body) in PROJECT_TEXT.items():
        ctx.write(
            f"{name}/src/epub/text/{file}",
            _xhtml(body).replace("<body>", f'<body epub:type="{matter}">'),
        )
    return ctx.tmp / name


@scenario
def s_project_build(ctx: Ctx) -> None:
    """Hand-written project: --stdout first, then manifest, spine, toc, twice."""
    project = str(_project(ctx, "book"))
    ctx.run("build-manifest", "-s", project)
    ctx.run("build-spine", "--stdout", project)
    for _round in range(2):
        ctx.run("build-manifest", project)
        ctx.run("build-spine", project)
        ctx.run("build-toc", project)
    ctx.run("build-toc", "-s", project)
    ctx.run("build-title", str(Path(project) / "src" / "epub" / "text"))


@scenario
def s_project_build_toc_verbose_quiet(ctx: Ctx) -> None:
    """build-toc with ``-v``, then ``-q`` on a fresh copy."""
    one = str(_project(ctx, "one"))
    two = str(_project(ctx, "two"))
    for project in (one, two):
        ctx.run("build-manifest", project)
        ctx.run("build-spine", project)
    ctx.run("-v", "build-toc", one)
    ctx.run("-q", "build-toc", two)


@scenario
def s_project_directories(ctx: Ctx) -> None:
    """Two directories with --stdout, missing and duplicated directories."""
    one = str(_project(ctx, "one"))
    two = str(_project(ctx, "two"))
    for name in ("build-manifest", "build-spine", "build-toc"):
        ctx.run(name, "-s", one, two)
        ctx.run(name, one, ctx.p("missing"), ctx.p("gone"))
        ctx.run(name, one, one, two)


@scenario
def s_project_errors(ctx: Ctx) -> None:
    """A broken container and a broken chapter."""
    one = _project(ctx, "one")
    ctx.write("one/src/META-INF/container.xml", "<container>")
    for name in ("build-manifest", "build-spine", "build-toc"):
        ctx.run(name, str(one))
    two = _project(ctx, "two")
    ctx.write("two/src/epub/text/chapter-2.xhtml", "<html><p>broken")
    ctx.run("build-manifest", str(two))
    ctx.run("build-spine", str(two))
    ctx.run("build-toc", str(two))


@scenario
def s_project_write_failure(ctx: Ctx) -> None:
    """The second replace fails for each project command."""
    prepare = {
        "build-manifest": (),
        "build-spine": ("build-manifest",),
        "build-toc": ("build-manifest", "build-spine"),
    }
    for name, steps in prepare.items():
        dirs = [str(_project(ctx, f"{name}-{i}")) for i in range(3)]
        for directory in dirs:
            for step in steps:
                ctx.run(step, directory)
        ctx.fail_replace(2)
        ctx.run(name, *dirs)
        ctx.restore_replace()


# --- split-file ---------------------------------------------------------------

SPLIT_SOURCE = (
    f'<html {XHTML_NS} xml:lang="fr" lang="fr">\n<body>\n'
    "<h2>Chapitre I</h2><p>Un</p>\n<!--file-split-->\n"
    "<h2>Chapitre II</h2><p>Deux &amp; trois</p>\n<!--file-split-->\n"
    "<p>Trois</p>\n</body></html>\n"
)


@scenario
def s_split_file(ctx: Ctx) -> None:
    """Split at markers, refuse to overwrite, then force with options."""
    source = str(ctx.write("source.xhtml", SPLIT_SOURCE))
    ctx.run("split-file", source, "-o", ctx.p("out"))
    ctx.run("split-file", source, "-o", ctx.p("out"))
    ctx.run(
        "split-file",
        source,
        "-o",
        ctx.p("out"),
        "--force",
        "-s",
        "3",
        "-f",
        "part-%n.xhtml",
        "-l",
        "en",
    )
    nomarker = str(
        ctx.write("nomarker.xhtml", SPLIT_SOURCE.replace("<!--file-split-->", ""))
    )
    ctx.run("split-file", nomarker, "-o", ctx.p("one"))
    ctx.run("split-file", ctx.p("missing.xhtml"), "-o", ctx.p("x"))
    ctx.run("split-file", source, "-o", ctx.p("x"), "-s", "0")


# --- interactive-replace ------------------------------------------------------

IR_A = "<p>chat chat</p>\r\n<p>chat</p>\n"
IR_B = "<p>chat noir</p>\n"


@scenario
def s_interactive_answers(ctx: Ctx) -> None:
    """Answers y n a on the first file, q on the second."""
    ctx.write("ir/a.xhtml", b"\xef\xbb\xbf" + IR_A.encode())
    ctx.write("ir/b.xhtml", IR_B + IR_B)
    ctx.write("ir/c.xhtml", IR_B)
    ctx.run(
        "interactive-replace", "ch(at)", r"dog\1", ctx.p("ir"), stdin="y\nn\na\ny\nq\n"
    )
    ctx.run("interactive-replace", "absent", "x", ctx.p("ir"), stdin="")
    ctx.run(
        "interactive-replace", "-i", "DOG", "cat", ctx.p("ir"), "-m", stdin="x\nr\n"
    )


@scenario
def s_interactive_end_of_input(ctx: Ctx) -> None:
    """End of input saves the current file and stops."""
    ctx.write("a.xhtml", IR_A)
    ctx.write("b.xhtml", IR_B)
    ctx.run("-v", "interactive-replace", "chat", "cat", ctx.p(), stdin="y\n")
    ctx.run("interactive-replace", "(", "x", ctx.p(), stdin="")


@scenario
def s_interactive_write_failure(ctx: Ctx) -> None:
    """The second file's write fails."""
    ctx.write("a.xhtml", IR_B)
    ctx.write("b.xhtml", IR_B)
    ctx.write("c.xhtml", IR_B)
    ctx.fail_replace(2)
    ctx.run("interactive-replace", "chat", "cat", ctx.p(), stdin="a\na\na\n")


# --- global flags -------------------------------------------------------------


@scenario
def s_global_flags(ctx: Ctx) -> None:
    """``-V``, ``-h``, no command, and an unknown command."""
    ctx.run("-V")
    ctx.run("-h")
    ctx.run()
    ctx.run("no-such-command")


# --- the test -----------------------------------------------------------------


# Feature: code-quality-refactor, Property 7: Byte-identical command behavior
@pytest.mark.usefixtures("frozen_draft")
@pytest.mark.parametrize("name", list(SCENARIOS))
def test_golden(
    name: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Every scenario reproduces its recorded exit codes, output, logs and files."""
    monkeypatch.setenv("COLUMNS", "100")
    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.delenv("FORCE_COLOR", raising=False)
    monkeypatch.delenv("PYTHON_COLORS", raising=False)
    root = tmp_path / "s"
    root.mkdir()
    ctx = Ctx(root, monkeypatch, capsys, caplog)
    SCENARIOS[name](ctx)
    result: ScenarioRecord = {"runs": ctx.runs, "files": ctx.files()}
    if WRITE:
        golden = (
            cast(dict[str, ScenarioRecord], json.loads(GOLDEN.read_text("utf-8")))
            if GOLDEN.exists()
            else {}
        )
        golden[name] = result
        GOLDEN.write_text(
            json.dumps(dict(sorted(golden.items())), indent=1, ensure_ascii=False)
            + "\n",
            "utf-8",
        )
        return
    golden = cast(dict[str, ScenarioRecord], json.loads(GOLDEN.read_text("utf-8")))
    assert name in golden, f"no golden record for {name}"
    expected = golden[name]
    assert len(result["runs"]) == len(expected["runs"])
    for got, want in zip(result["runs"], expected["runs"], strict=True):
        assert _mask_columns(got) == _mask_columns(want), want["argv"]
    assert result["files"] == expected["files"]
