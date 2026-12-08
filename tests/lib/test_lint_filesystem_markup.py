# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests of the filesystem (f-) and markup (x-) lint checks."""

import os
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote

from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib import (
    lint_checks,  # pyright: ignore[reportUnusedImport]  # noqa: F401
    linter,
)
from edition_tools.lib.lint_checks.markup import resolve_reference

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
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml"{nav}/>'
    '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>'
    '<item id="css" href="style.css" media-type="text/css"/>'
    '</manifest><spine><itemref idref="a"/>{spine}</spine></package>'
)
PAGE = (
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title>'
    '<link rel="stylesheet" href="style.css"/>{head}</head><body>'
    '<section id="top"><p class="known"><a href="nav.xhtml#top">go</a></p>'
    "{body}</section></body></html>"
)
MIMETYPE = b"application/epub+zip"

COVERED = (
    *(f"f-00{n}" for n in (1, 2, 3, 4, 6, 7, 8)),
    *(f"x-00{n}" for n in range(2, 9)),
)
CHECKS = {linter.CHECK_CODES[f.__name__]: f for f in linter.CHECKS}


def _write(root: Path, relative: str, data: bytes | str) -> None:
    """Write a file under ``root``, creating parents."""
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))


def _build(root: Path, options: dict[str, Any]) -> linter.LoadedProject:
    """Write the baseline project with ``options`` applied and load it."""
    nav = ' properties="nav"' if options.get("nav", True) else ""
    if options.get("mimetype", MIMETYPE) is not None:
        _write(root, "mimetype", options.get("mimetype", MIMETYPE))
    _write(root, "src/META-INF/container.xml", CONTAINER)
    _write(
        root,
        "src/epub/content.opf",
        OPF.format(nav=nav, spine=options.get("spine", "")),
    )
    page = PAGE.format(head=options.get("head", ""), body=options.get("body", ""))
    _write(root, "src/epub/a.xhtml", page)
    _write(root, "src/epub/nav.xhtml", PAGE.format(head="", body=""))
    _write(root, "src/epub/style.css", ".known { color: red }")
    for relative, data in options.get("files", {}).items():
        _write(root, relative, data)
    loaded, _messages = linter.load(root)
    return loaded


def _fired(options: dict[str, Any]) -> list[str]:
    """Return the codes of every covered check on a project built from options."""
    with tempfile.TemporaryDirectory() as tmp:
        loaded = _build(Path(tmp), options)
        return [m.code for code in COVERED for m in CHECKS[code](loaded)]


EXTRA_PAGE = PAGE.format(head="", body="")
IDS = st.from_regex(r"[a-z][a-z0-9]{0,7}", fullmatch=True).filter(lambda s: s != "top")
DEFECTS = st.one_of(
    st.sampled_from([".hidden", "Thumbs.db", "desktop.ini", "n.bak", "t~"]).map(
        lambda n: ("f-001", {"files": {f"src/{n}": b""}})
    ),
    st.just(("f-002", {"mimetype": None})),
    st.binary(max_size=30)
    .filter(lambda b: b != MIMETYPE)
    .map(lambda b: ("f-003", {"mimetype": b})),
    st.just(("f-004", {"nav": False, "spine": '<itemref idref="nav"/>'})),
    IDS.map(lambda i: ("f-006", {"spine": f'<itemref idref="z{i}"/>'})),
    IDS.map(lambda i: ("f-007", {"files": {f"src/epub/x{i}.xhtml": EXTRA_PAGE}})),
    st.from_regex(r"[A-Z ][a-z]{0,5}", fullmatch=True).map(
        lambda n: ("f-008", {"files": {f"src/epub/{n}.png": b""}})
    ),
    IDS.map(lambda i: ("x-002", {"body": f'<p style="{i}">x</p>'})),
    st.sampled_from(["meta", "script", "style", "base"]).map(
        lambda n: ("x-003", {"head": f"<{n}/>"})
    ),
    IDS.map(lambda i: ("x-004", {"body": f'<p class="u{i}">x</p>'})),
    IDS.map(lambda i: ("x-005", {"body": f'<p id="{i}">x</p><p id="{i}">y</p>'})),
    st.sampled_from(["1a", "a b", "a:b", "-x", "a#", "é!"]).map(
        lambda i: ("x-006", {"body": f'<p id="{i}">x</p>'})
    ),
    st.one_of(
        IDS.map(lambda i: f"gone-{i}.xhtml"), IDS.map(lambda i: f"nav.xhtml#{i}")
    ).map(lambda r: ("x-007", {"body": f'<p><a href="{r}">x</a></p>'})),
    IDS.map(lambda i: ("x-008", {"body": f"<p><a>{i}</a></p>"})),
)


# Feature: lint-and-build-commands, Property 7: Structural checks fire on defect
@settings(max_examples=100, deadline=None)
@given(defect=DEFECTS)
def test_defect_fires_exactly_its_check(defect: tuple[str, dict[str, Any]]) -> None:
    """Each defect fires exactly its check.

    **Validates: Requirements 5.1-5.4, 5.6-5.8, 7.2-7.8**
    """
    code, options = defect
    assert _fired(options) == [code]


def test_baseline_fires_nothing() -> None:
    """The defect-free fixture returns none of the covered codes."""
    assert _fired({}) == []


SEGMENT = st.text(
    st.characters(
        blacklist_categories=("Cs",),
        blacklist_characters="/\x00" + ("\\" if os.name == "nt" else ""),
    ),
    min_size=1,
    max_size=8,
).filter(lambda s: s not in {".", ".."})


# Feature: lint-and-build-commands, Property 11: Reference round trip
@settings(max_examples=100, deadline=None)
@given(
    segments=st.lists(SEGMENT, min_size=1, max_size=4),
    fragment=st.text(st.characters(blacklist_categories=("Cs",)), max_size=8),
)
def test_resolve_reference_round_trip(segments: list[str], fragment: str) -> None:
    """Quoted path and fragment are recovered.

    **Validates: Requirements 7.7, 7.9**
    """
    source = Path("/proj/src/epub/dir/file.xhtml")
    reference = "/".join(quote(s, safe="") for s in segments)
    if fragment:
        reference += "#" + quote(fragment, safe="")
    assert resolve_reference(source, reference) == (
        source.parent.joinpath(*segments),
        fragment,
    )
    if fragment:
        assert resolve_reference(source, "#" + quote(fragment, safe="")) == (
            source,
            fragment,
        )


def test_resolve_reference_external_is_none() -> None:
    """References with a scheme or an authority are not local."""
    source = Path("/p/a.xhtml")
    assert resolve_reference(source, "https://example.org/x") is None
    assert resolve_reference(source, "mailto:a@b.c") is None
    assert resolve_reference(source, "//example.org/x") is None
