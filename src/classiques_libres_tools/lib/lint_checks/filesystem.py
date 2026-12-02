# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Filesystem and package checks ``f-001`` to ``f-011`` (Requirement 5).

Adapted from the ``f-`` checks of ``se/se_epub_lint.py`` of Standard Ebooks tools
(https://github.com/standardebooks/tools). The comparisons reuse the generators
of ``build-manifest`` and ``build-toc`` and the formatters of ``clean``.
"""

import contextlib
import logging
import os
import re
from pathlib import Path
from urllib.parse import unquote

from lxml import etree

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import format_text
from classiques_libres_tools.lib.errors import BuildError, CleanError
from classiques_libres_tools.lib.files import read_text
from classiques_libres_tools.lib.linter import (
    Excerpt,
    LintMessage,
    LoadedProject,
    check,
)
from classiques_libres_tools.lib.manifest_generator import generate_manifest
from classiques_libres_tools.lib.opf_project import toc_path
from classiques_libres_tools.lib.template_strings import load_strings
from classiques_libres_tools.lib.toc_generator import (
    book_language,
    generate_toc,
    load_spine,
)
from classiques_libres_tools.lib.xhtml import (
    OPF_NAMESPACE,
    XHTML_NAMESPACE,
    XML_WS,
    split_tokens,
)

logger = logging.getLogger(__name__)
t = I18n("lint", None)
_ = t.gettranslation

_OPF = f"{{{OPF_NAMESPACE}}}"
_JUNK_NAMES = frozenset({"Thumbs.db", "desktop.ini", "__MACOSX", "Icon\r"})
_JUNK_SUFFIXES = ("~", ".bak", ".orig", ".swp", ".tmp")
_NAME_RE = re.compile(r"[a-z0-9._-]+")
_MIMETYPE = b"application/epub+zip"
_FORMATTED_SUFFIXES = frozenset({".xhtml", ".svg", ".opf", ".ncx", ".xml", ".css"})
_PARSED_SUFFIXES = frozenset({".xhtml", ".xml"})


def _error(
    key: str, loaded: LoadedProject, path: Path | None, **fields: object
) -> LintMessage:
    """Build an error message; ``key`` is the code, plus an optional ``.variant``."""
    code = key.split(".")[0]
    return LintMessage(code, "error", path, text=_(key, loaded.ns).format(**fields))


def _items(loaded: LoadedProject) -> list[etree._Element]:
    """Return the manifest ``item`` elements of the Metadata_File."""
    root = loaded.project.metadata_tree.getroot()
    return list(root.iterfind(f"{_OPF}manifest/{_OPF}item"))


def _item_file(loaded: LoadedProject, item: etree._Element) -> Path:
    """Resolve the ``href`` of a manifest item against the Content_Directory."""
    return (loaded.project.content_dir / unquote(item.get("href", ""))).resolve()


@check("f-001")
def f_001(loaded: LoadedProject) -> list[LintMessage]:
    """Report junk files and dot-named entries under ``src`` (``f-001``)."""
    return [
        _error("f-001", loaded, Path(root) / name, name=name)
        for root, dirnames, filenames in os.walk(loaded.project.directory / "src")
        for name in dirnames + filenames
        if name.startswith(".") or name in _JUNK_NAMES or name.endswith(_JUNK_SUFFIXES)
    ]


@check("f-002")
def f_002(loaded: LoadedProject) -> list[LintMessage]:
    """Report a missing ``mimetype`` file (``f-002``)."""
    path = loaded.project.directory / "mimetype"
    return [] if path.is_file() else [_error("f-002", loaded, path)]


@check("f-003")
def f_003(loaded: LoadedProject) -> list[LintMessage]:
    """Report a ``mimetype`` file whose bytes are not exact (``f-003``)."""
    path = loaded.project.directory / "mimetype"
    try:
        data = path.read_bytes()
    except OSError:  # missing is f-002; unreadable is not worth a message
        return []
    return [] if data == _MIMETYPE else [_error("f-003", loaded, path)]


@check("f-004")
def f_004(loaded: LoadedProject) -> list[LintMessage]:
    """Report a missing Toc_File or nav manifest item (``f-004``)."""
    try:
        toc = toc_path(loaded.project, ns=loaded.ns)
    except BuildError:
        return [_error("f-004", loaded, loaded.project.metadata_path)]
    return [] if toc.is_file() else [_error("f-004", loaded, toc)]


def _manifest_data(
    items: list[etree._Element], skipped: set[str]
) -> dict[str, tuple[str, frozenset[str]]]:
    """Map each decoded ``href`` of the items to (media type, properties)."""
    return {
        unquote(href): (
            item.get("media-type", ""),
            frozenset(split_tokens(item.get("properties", ""))),
        )
        for item in items
        if (href := item.get("href", "")) and unquote(href) not in skipped
    }


@check("f-005")
def f_005(loaded: LoadedProject) -> list[LintMessage]:
    """Report each difference with the generated manifest (``f-005``)."""
    project = loaded.project
    metadata = project.metadata_path
    # A parsed file that failed to read has an f-009 message; leave it out.
    unreadable = {
        path.relative_to(project.content_dir).as_posix()
        for path in loaded.files
        if path.suffix in _PARSED_SUFFIXES and path not in loaded.trees
    }
    files = [
        (path, loaded.trees.get(path))
        for path in loaded.files
        if path.relative_to(project.content_dir).as_posix() not in unreadable
    ]
    try:
        generated = generate_manifest(files, project.content_dir)
    except BuildError as error:
        return [_error("f-005.generated", loaded, metadata, reason=error)]
    expected = _manifest_data(list(generated), set())
    actual = _manifest_data(_items(loaded), unreadable)
    messages = []
    for href in sorted(expected.keys() | actual.keys()):
        if href not in actual:
            key, fields = "f-005.missing", {}
        elif href not in expected:
            key, fields = "f-005.extra", {}
        elif actual[href][0] != expected[href][0]:
            key, fields = (
                "f-005.media-type",
                {
                    "found": actual[href][0],
                    "expected": expected[href][0],
                },
            )
        elif actual[href][1] != expected[href][1]:
            key, fields = (
                "f-005.properties",
                {
                    "found": " ".join(sorted(actual[href][1])),
                    "expected": " ".join(sorted(expected[href][1])),
                },
            )
        else:
            continue
        messages.append(_error(key, loaded, metadata, href=href, **fields))
    return messages


@check("f-006")
def f_006(loaded: LoadedProject) -> list[LintMessage]:
    """Report spine ``itemref`` elements naming no manifest item (``f-006``)."""
    ids = {item.get("id") for item in _items(loaded)}
    root = loaded.project.metadata_tree.getroot()
    return [
        _error("f-006", loaded, loaded.project.metadata_path, idref=idref)
        for itemref in root.iterfind(f"{_OPF}spine/{_OPF}itemref")
        if (idref := itemref.get("idref", "")) not in ids
    ]


@check("f-007")
def f_007(loaded: LoadedProject) -> list[LintMessage]:
    """Report XHTML files that no spine ``itemref`` names (``f-007``)."""
    by_id = {item.get("id"): _item_file(loaded, item) for item in _items(loaded)}
    root = loaded.project.metadata_tree.getroot()
    spined = {
        by_id[idref]
        for itemref in root.iterfind(f"{_OPF}spine/{_OPF}itemref")
        if (idref := itemref.get("idref", "")) in by_id
    }
    with contextlib.suppress(BuildError):  # no Toc_File: f-004
        spined.add(toc_path(loaded.project, ns=loaded.ns))
    return [
        _error("f-007", loaded, path, name=path.name)
        for path in loaded.files
        if path.suffix == ".xhtml" and path not in spined
    ]


@check("f-008")
def f_008(loaded: LoadedProject) -> list[LintMessage]:
    """Report Content_File names with a disallowed character (``f-008``)."""
    return [
        _error("f-008", loaded, path, name=path.name)
        for path in loaded.files
        if not _NAME_RE.fullmatch(path.name)
    ]


@check("f-009")
def f_009(loaded: LoadedProject) -> list[LintMessage]:
    """Do nothing: ``linter.load`` emits ``f-009`` while reading the files."""
    return []


def _entries(root: etree._Element) -> list[tuple[str, str]]:
    """Return ``(text, href)`` of the ``a`` elements of the first two ``nav``."""
    navs = list(root.iter(f"{{{XHTML_NAMESPACE}}}nav"))[:2]
    return [
        (XML_WS.sub(" ", str(a.xpath("string()"))).strip(), a.get("href", ""))
        for nav in navs
        for a in nav.iter(f"{{{XHTML_NAMESPACE}}}a")
    ]


@check("f-010")
def f_010(loaded: LoadedProject) -> list[LintMessage]:
    """Report a Toc_File that differs from the generated ToC (``f-010``)."""
    try:
        toc = toc_path(loaded.project, ns=loaded.ns)
        if toc not in loaded.trees:
            return []
        spine = load_spine(loaded.project)
        strings = load_strings(book_language(loaded.project))
        items, landmarks = generate_toc(loaded.project, spine, strings)
    except BuildError:  # a project that cannot generate has other messages
        return []
    expected = [
        (XML_WS.sub(" ", str(item.entry.xpath("string()"))).strip(), item.href)
        for item in items
    ] + [(m.title, m.href) for m in landmarks]
    if _entries(loaded.trees[toc].getroot()) == expected:
        return []
    return [LintMessage("f-010", "review", toc, text=_("f-010", loaded.ns))]


@check("f-011")
def f_011(loaded: LoadedProject) -> list[LintMessage]:
    """Report files that differ from their Formatted_Output (``f-011``)."""
    messages = []
    paths = [loaded.project.metadata_path, *loaded.files]
    for path in paths:
        if path.suffix.lower() not in _FORMATTED_SUFFIXES:
            continue
        try:
            text = (
                loaded.texts[path]
                if path in loaded.texts
                else read_text(path, ns=loaded.ns)[0]
            )
            formatted = format_text(path, text)
        except CleanError:  # f-009 for the files the loader reads
            continue
        if formatted == text:
            continue
        actual, wanted = text.split("\n"), formatted.split("\n")
        number = next(
            (n for n, (a, w) in enumerate(zip(actual, wanted, strict=False)) if a != w),
            min(len(actual), len(wanted)),
        )
        line = actual[number] if number < len(actual) else ""
        messages.append(
            LintMessage(
                "f-011",
                "error",
                path,
                number + 1,
                _("f-011", loaded.ns),
                (Excerpt(line, number + 1),),
            )
        )
    return messages
