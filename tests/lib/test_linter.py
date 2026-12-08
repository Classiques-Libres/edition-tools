# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests of project loading and the Linter entry point."""

from pathlib import Path

import pytest

from edition_tools.lib import linter
from edition_tools.lib.errors import BuildError

CONTAINER = (
    '<?xml version="1.0"?><container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
    '<rootfile full-path="epub/content.opf" '
    'media-type="application/oebps-package+xml"/></rootfiles></container>'
)
OPF = (
    '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0">'
    "<metadata><dc:language>fr-CA</dc:language></metadata>"
    '<manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>'
    '</manifest><spine><itemref idref="a"/></spine></package>'
)


def _project(root: Path) -> Path:
    """Write a minimal project with one broken XHTML file and one CSS file."""
    (root / "src" / "META-INF").mkdir(parents=True)
    (root / "src" / "META-INF" / "container.xml").write_text(CONTAINER, "utf-8")
    (root / "src" / "epub").mkdir()
    (root / "src" / "epub" / "content.opf").write_text(OPF, "utf-8")
    (root / "src" / "epub" / "a.xhtml").write_text("<html><p></html>", "utf-8")
    (root / "src" / "epub" / "b.xhtml").write_text("<html/>", "utf-8")
    (root / "src" / "epub" / "s.css").write_text(".x, p.y-z { a: b }", "utf-8")
    return root


def test_load_collects_f009_and_shared_inputs(tmp_path: Path) -> None:
    """A broken file gives f-009 and is left out of trees; inputs are filled."""
    loaded, messages = linter.load(_project(tmp_path))
    assert [m.code for m in messages] == ["f-009"]
    assert [p.name for p in loaded.trees] == ["b.xhtml"]
    assert loaded.book_language == "fr"
    assert loaded.css_classes == {"x", "y-z"}
    assert [idref for idref, _ in loaded.spine] == ["a"]


def test_lint_project_does_not_write_and_known_codes(tmp_path: Path) -> None:
    """The project is unchanged and i-001..i-004 are known codes."""
    root = _project(tmp_path)
    before = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert "f-009" in {m.code for m in linter.lint_project(root)}
    assert before == {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert {"i-001", "i-002", "i-003", "i-004"} <= linter.known_codes()


def test_unloadable_project_raises_build_error(tmp_path: Path) -> None:
    """A project without a Container_File raises BuildError."""
    with pytest.raises(BuildError):
        linter.lint_project(tmp_path)


# --- Task 2.12: loading errors, comparison checks, metadata and Ignore_File ---

_NS = (
    'xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="fr"'
)
_PAGE = (
    f"<html {_NS}><head><title>T</title></head><body>"
    '<section id="c" epub:type="chapter"><h2>Un</h2><p>x</p></section></body></html>'
)
_NAV = (
    f"<html {_NS}><head><title>Toc</title></head><body>"
    '<nav epub:type="toc"><ol/></nav><nav epub:type="landmarks"><ol/></nav>'
    "</body></html>"
)


def _opf(manifest: str, metadata: str = "", spine: str = '<itemref idref="a"/>') -> str:
    """Return a Metadata_File with the given manifest, metadata and spine."""
    return (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0">'
        f"<metadata><dc:language>fr</dc:language>{metadata}</metadata>"
        f"<manifest>{manifest}</manifest><spine>{spine}</spine></package>"
    )


_GOOD_MANIFEST = (
    '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="toc" href="toc.xhtml" media-type="application/xhtml+xml" '
    'properties="nav"/>'
)


def _make(root: Path, opf: str | None = None, **files: str | bytes) -> Path:
    """Write a project; ``files`` are Content_Files (``a__xhtml`` is ``a.xhtml``)."""
    (root / "src" / "META-INF").mkdir(parents=True)
    (root / "src" / "META-INF" / "container.xml").write_text(CONTAINER, "utf-8")
    content = root / "src" / "epub"
    content.mkdir()
    (content / "content.opf").write_text(opf or _opf(_GOOD_MANIFEST), "utf-8")
    defaults: dict[str, str | bytes] = {"a__xhtml": _PAGE, "toc__xhtml": _NAV}
    for name, data in {**defaults, **files}.items():
        path = content / name.replace("__", ".")
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(data, "utf-8")
    return root


def _run(root: Path, function):
    """Load ``root`` and run one check function."""
    loaded, _messages = linter.load(root)
    return function(loaded)


def _codes_and_text(messages) -> list[tuple[str, str]]:
    """Return ``(code, text)`` pairs."""
    return [(m.code, m.text) for m in messages]


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(b"\xff\xfe<container/>", id="container-not-utf8"),
        pytest.param(b"<container>", id="container-not-well-formed"),
        pytest.param(None, id="container-missing"),
    ],
)
def test_container_errors_raise(tmp_path: Path, bad: bytes | None) -> None:
    """Req 3.2: a missing, ill-formed or non UTF-8 Container_File is a BuildError."""
    root = _make(tmp_path)
    container = root / "src" / "META-INF" / "container.xml"
    if bad is None:
        container.unlink()
    else:
        container.write_bytes(bad)
    with pytest.raises(BuildError, match=r"container\.xml"):
        linter.load(root)


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param(b"\xff\xfe<package/>", id="not-utf8"),
        pytest.param(b"<package>", id="not-well-formed"),
        pytest.param(b'<package xmlns="urn:other"/>', id="wrong-namespace"),
        pytest.param(b'<root xmlns="http://www.idpf.org/2007/opf"/>', id="wrong-root"),
        pytest.param(None, id="missing"),
    ],
)
def test_metadata_errors_raise(tmp_path: Path, bad: bytes | None) -> None:
    """Req 3.2: an unusable Metadata_File is a BuildError naming the file."""
    root = _make(tmp_path)
    opf = root / "src" / "epub" / "content.opf"
    if bad is None:
        opf.unlink()
    else:
        opf.write_bytes(bad)
    with pytest.raises(BuildError, match=r"content\.opf"):
        linter.load(root)


@pytest.mark.parametrize(
    ("name", "data"),
    [
        ("p.svg", b"\xff\xfe<svg/>"),
        ("p.xml", b"<a><b></a>"),
        ("toc.xhtml", b"<html><body>"),
    ],
)
def test_f009_for_each_read_type(tmp_path: Path, name: str, data: bytes) -> None:
    """Req 3.3, 5.9: svg, xml and Toc_File that cannot be read give f-009 only."""
    manifest = _GOOD_MANIFEST + (
        '<item id="p" href="p.svg" media-type="image/svg+xml"/>'
        if name.endswith("svg")
        else ""
    )
    root = _make(tmp_path, _opf(manifest))
    (root / "src" / "epub" / name).write_bytes(data)
    loaded, messages = linter.load(root)
    assert all(m.path is not None for m in messages)
    assert [
        (m.code, m.severity, m.path.name if m.path else None) for m in messages
    ] == [("f-009", "error", name)]
    assert name in messages[0].text
    assert root / "src" / "epub" / name not in loaded.trees


def test_f009_does_not_cascade_to_f005_or_f011(tmp_path: Path) -> None:
    """Req 3.3: the other checks skip a file the loader could not read."""
    from edition_tools.lib.lint_checks.filesystem import f_005, f_011

    root = _make(tmp_path, a__xhtml=b"<html><p>")
    loaded, messages = linter.load(root)
    assert [m.code for m in messages] == ["f-009"]
    assert f_005(loaded) == []
    assert "a.xhtml" not in {m.path.name if m.path else None for m in f_011(loaded)}


def test_f005_clean_manifest_has_no_message(tmp_path: Path) -> None:
    """Req 5.5: a manifest equal to the generated one gives nothing."""
    from edition_tools.lib.lint_checks.filesystem import f_005

    assert _run(_make(tmp_path), f_005) == []


def test_f005_one_message_per_difference(tmp_path: Path) -> None:
    """Req 5.5: missing, extra, media-type and properties differences."""
    from edition_tools.lib.lint_checks.filesystem import f_005

    manifest = (
        '<item id="a" href="a.xhtml" media-type="text/html"/>'
        '<item id="toc" href="toc.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="g" href="gone.xhtml" media-type="application/xhtml+xml"/>'
    )
    root = _make(tmp_path, _opf(manifest), extra__css=".x { a: b }\n")
    messages = _run(root, f_005)
    assert all(m.code == "f-005" and m.severity == "error" for m in messages)
    assert all(m.path is not None and m.path.name == "content.opf" for m in messages)
    texts = " | ".join(m.text for m in messages)
    assert len(messages) == 4
    assert "extra.css" in texts  # missing from the manifest
    assert "gone.xhtml" in texts  # extra in the manifest
    assert '"text/html"' in texts  # media-type difference on a.xhtml
    assert "toc.xhtml" in texts  # nav property missing


def test_f010_matching_toc_is_silent_and_differing_is_review(tmp_path: Path) -> None:
    """Req 5.10: a differing Toc_File gives one Manual Review message."""
    from edition_tools.lib.lint_checks.filesystem import f_010

    root = _make(tmp_path)
    toc = root / "src" / "epub" / "toc.xhtml"
    messages = _run(root, f_010)
    assert [
        (m.code, m.severity, m.path.name if m.path else None) for m in messages
    ] == [("f-010", "review", "toc.xhtml")]
    # Write the generated ToC entries into the nav, then expect silence.
    from edition_tools.lib import opf_project, toc_generator
    from edition_tools.lib.template_strings import load_strings

    project = opf_project.load_project(root, ns="lint")
    items, landmarks = toc_generator.generate_toc(
        project,
        toc_generator.load_spine(project),
        load_strings(toc_generator.book_language(project)),
    )
    li = "".join(
        f'<li><a href="{i.href}">{"".join(i.entry.itertext()).strip()}</a></li>'
        for i in items
    )
    lm = "".join(f'<li><a href="{m.href}">{m.title}</a></li>' for m in landmarks)
    toc.write_text(
        _NAV.replace("<ol/></nav><nav", f"<ol>{li}</ol></nav><nav").replace(
            "<ol/></nav></body>", f"<ol>{lm}</ol></nav></body>"
        ),
        "utf-8",
    )
    assert _run(root, f_010) == []


def test_f011_reports_first_differing_line(tmp_path: Path) -> None:
    """Req 5.11: an unformatted file gives f-011 with an excerpt of the line."""
    from edition_tools.lib.cleaner import format_text
    from edition_tools.lib.lint_checks.filesystem import f_011

    root = _make(tmp_path)
    content = root / "src" / "epub"
    page = content / "a.xhtml"
    messages = _run(root, f_011)
    assert "a.xhtml" in {m.path.name if m.path else None for m in messages}
    for name in ("a.xhtml", "toc.xhtml", "content.opf"):
        path = content / name
        # newline="\n": no CRLF translation on Windows.
        path.write_text(
            format_text(path, path.read_text("utf-8")), "utf-8", newline="\n"
        )
    assert _run(root, f_011) == []
    formatted = page.read_text("utf-8")
    page.write_text(formatted.replace("<h2>", "  <h2>", 1), "utf-8", newline="\n")
    (message,) = _run(root, f_011)
    assert message.path is not None
    assert (message.code, message.severity, message.path.name) == (
        "f-011",
        "error",
        "a.xhtml",
    )
    assert message.line is not None
    assert [e.text for e in message.excerpts] == [
        formatted.replace("<h2>", "  <h2>", 1).split("\n")[message.line - 1]
    ]


def test_m008_and_m009_are_manual_review(tmp_path: Path) -> None:
    """Req 6.8, 6.9: missing role and file-as refinements, and refined ones."""
    from edition_tools.lib.lint_checks.metadata import m_008, m_009

    bare = (
        '<dc:title id="t">Titre</dc:title>'
        '<dc:creator id="c">Hugo</dc:creator>'
        '<dc:contributor id="k">Autre</dc:contributor>'
    )
    root = _make(tmp_path, _opf(_GOOD_MANIFEST, bare))
    m8, m9 = _run(root, m_008), _run(root, m_009)
    assert [(m.code, m.severity) for m in m8] == [("m-008", "review")] * 2
    assert "dc:creator" in m8[0].text
    assert "dc:contributor" in m8[1].text
    assert [(m.code, m.severity) for m in m9] == [("m-009", "review")]
    refined = (
        bare + '<meta refines="#t" property="file-as">T</meta>'
        '<meta refines="#c" property="role">aut</meta>'
        '<meta refines="#k" property="role">trl</meta>'
    )
    root2 = _make(tmp_path / "b", _opf(_GOOD_MANIFEST, refined))
    assert _run(root2, m_008) == []
    assert _run(root2, m_009) == []


_UNKNOWN_CODE_XML = (
    "<lint-ignore><file path='a'><ignore><code>zz</code></ignore></file></lint-ignore>"
)


@pytest.mark.parametrize(
    ("xml", "cause"),
    [
        ("<lint-ignore>", None),
        ("<other/>", "lint-ignore"),
        (_UNKNOWN_CODE_XML, "known lint code"),
    ],
)
def test_i002_names_file_and_cause_and_applies_no_rule(
    tmp_path: Path, xml: str, cause: str | None
) -> None:
    """Req 4.4: i-002 is an Error naming the Ignore_File; no rule is applied."""
    from edition_tools.lib.lint_ignore import load_ignore_file

    (tmp_path / "lint-ignore.xml").write_text(xml, "utf-8")
    rules, (message,) = load_ignore_file(tmp_path, known_codes={"f-001"})
    assert rules == []
    assert (message.code, message.severity) == ("i-002", "error")
    assert "lint-ignore.xml" in message.text
    if cause:
        assert cause in message.text


def test_i003_keeps_rules_of_other_file_elements(tmp_path: Path) -> None:
    """Req 4.5: only the element with path ``*`` or empty loses its rules."""
    from edition_tools.lib.lint_ignore import load_ignore_file

    (tmp_path / "lint-ignore.xml").write_text(
        '<lint-ignore><file path="*"><ignore><code>f-001</code></ignore></file>'
        '<file path="a.xhtml"><ignore><code>f-001</code></ignore></file></lint-ignore>',
        "utf-8",
    )
    rules, messages = load_ignore_file(tmp_path, known_codes={"f-001"})
    assert [r.file_pattern for r in rules] == ["a.xhtml"]
    assert [(m.code, m.severity) for m in messages] == [("i-003", "error")]


def test_i001_unused_rule_and_allow_and_i004(tmp_path: Path) -> None:
    """Req 4.6, 4.7: unused rule gives i-001 unless allowed; empty file gives i-004."""
    from edition_tools.lib.lint_ignore import (
        IgnoreRule,
        apply_ignore_rules,
        load_ignore_file,
    )

    rule = IgnoreRule("a.xhtml", "f-001", tmp_path / "lint-ignore.xml")
    _kept, unused = apply_ignore_rules([], [rule], allow=set())
    assert [(m.code, m.severity) for m in unused] == [("i-001", "error")]
    assert "f-001" in unused[0].text
    assert "a.xhtml" in unused[0].text
    assert apply_ignore_rules([], [rule], allow={"f-001"})[1] == []
    (tmp_path / "lint-ignore.xml").write_text("<lint-ignore/>", "utf-8")
    _rules, (message,) = load_ignore_file(tmp_path, known_codes={"f-001"})
    assert (message.code, message.severity) == ("i-004", "error")
    assert "delete" in message.text
