# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Markup and reference checks ``x-001`` to ``x-008`` (Requirement 7).

Adapted from ``se/se_epub_lint.py`` of Standard Ebooks tools.
"""

import logging
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib.linter import (
    Excerpt,
    LintMessage,
    LoadedProject,
    check,
)
from edition_tools.lib.xhtml import XHTML_NAMESPACE, localname, split_tokens

_logger = logging.getLogger(__name__)
t = I18n("lint", None)
_ = t.gettranslation

_DECLARATION = re.compile(
    r"""\A\ufeff?\s*<\?xml[^>]*?\bencoding\s*=\s*["']([^"']*)["']"""
)
_HTML = f"{{{XHTML_NAMESPACE}}}"


def _xhtml_trees(project: LoadedProject) -> list[tuple[Path, LxmlElementTree]]:
    """Return the parsed XHTML files in ascending path order."""
    return sorted(
        (p, tree) for p, tree in project.trees.items() if p.suffix.lower() == ".xhtml"
    )


def _html_elements(tree: LxmlElementTree, name: str):
    """Yield the XHTML elements called ``name`` of a tree."""
    return tree.getroot().iter(_HTML + name)


def _message(
    project: LoadedProject,
    code: str,
    path: Path,
    element: LxmlElement | None = None,
    excerpt: str | None = None,
    **fields: str,
) -> LintMessage:
    """Build an error message with its translated text."""
    line = element.sourceline if element is not None else None
    text = _(code, project.ns).format(path=path.name, **fields)
    excerpts = (Excerpt(excerpt, line),) if excerpt is not None else ()
    return LintMessage(code, "error", path, line, text, excerpts)


def _start_tag(element: LxmlElement) -> str:
    """Return an approximate start tag of an element, for excerpts."""
    attributes = "".join(
        f' {etree.QName(key).localname}="{value}"' for key, value in element.items()
    )
    return f"<{localname(element)}{attributes}>"


def resolve_reference(source: Path, reference: str) -> tuple[Path | None, str] | None:
    """Resolve a ``href``/``src`` reference against the file that holds it.

    Percent-escapes are decoded and the path is joined to the directory of
    ``source``.

    Args:
        source: The file that holds the reference.
        reference: The attribute value.

    Returns:
        ``(target, fragment)``, where ``target`` is the referenced file (the
        source itself for a fragment-only reference), or ``None`` when the
        reference is external (it has a scheme or an authority) or empty.
    """
    parts = urlsplit(reference)
    if parts.scheme or parts.netloc or not (parts.path or parts.fragment):
        return None
    path = unquote(parts.path)
    fragment = unquote(parts.fragment)
    if not path:
        return source, fragment
    return Path(os.path.normpath(source.parent / path)), fragment


@check("x-001")
def x_001(project: LoadedProject) -> list[LintMessage]:
    """Flag an XML declaration whose encoding is ``utf-8`` in another case."""
    messages: list[LintMessage] = []
    for path, text in sorted(project.texts.items()):
        if path.suffix.lower() not in {".xhtml", ".svg", ".opf"} and (
            path != project.project.metadata_path
        ):
            continue
        found = _DECLARATION.match(text)
        if found and found[1].lower() == "utf-8" and found[1] != "utf-8":
            messages.append(_message(project, "x-001", path, encoding=found[1]))
    return messages


@check("x-002")
def x_002(project: LoadedProject) -> list[LintMessage]:
    """Flag every element with a ``style`` attribute."""
    return [
        _message(project, "x-002", path, element, _start_tag(element))
        for path, tree in _xhtml_trees(project)
        for element in tree.getroot().iter("*")
        if element.get("style") is not None
    ]


@check("x-003")
def x_003(project: LoadedProject) -> list[LintMessage]:
    """Flag a ``head`` child that is not ``title`` or a stylesheet ``link``."""
    messages: list[LintMessage] = []
    for path, tree in _xhtml_trees(project):
        for head in _html_elements(tree, "head"):
            for child in head:
                if not isinstance(child.tag, str):
                    continue
                name = localname(child)
                stylesheet = "stylesheet" in split_tokens(child.get("rel") or "")
                if child.tag == _HTML + "title" or (
                    child.tag == _HTML + "link" and stylesheet
                ):
                    continue
                messages.append(_message(project, "x-003", path, child, name=name))
    return messages


@check("x-004")
def x_004(project: LoadedProject) -> list[LintMessage]:
    """Flag a class token that no CSS file selects (once per class and file)."""
    messages: list[LintMessage] = []
    for path, tree in _xhtml_trees(project):
        reported: set[str] = set()
        for element in tree.getroot().iter("*"):
            for token in split_tokens(element.get("class") or ""):
                if token not in project.css_classes and token not in reported:
                    reported.add(token)
                    messages.append(
                        _message(project, "x-004", path, element, **{"class": token})
                    )
    return messages


@check("x-005")
def x_005(project: LoadedProject) -> list[LintMessage]:
    """Flag each repeated ``id`` after its first occurrence in a file."""
    messages: list[LintMessage] = []
    for path, tree in _xhtml_trees(project):
        seen: set[str] = set()
        for element in tree.getroot().iter("*"):
            value = element.get("id")
            if value is None:
                continue
            if value in seen:
                messages.append(_message(project, "x-005", path, element, id=value))
            seen.add(value)
    return messages


def _is_ncname(value: str) -> bool:
    """Return whether ``value`` is a valid XML NCName."""
    if not value or ":" in value or "{" in value or "}" in value:
        return False
    try:
        etree.QName(value)
    except ValueError:
        return False
    return True


@check("x-006")
def x_006(project: LoadedProject) -> list[LintMessage]:
    """Flag an ``id`` that is not a valid NCName."""
    return [
        _message(project, "x-006", path, element, id=value)
        for path, tree in _xhtml_trees(project)
        for element in tree.getroot().iter("*")
        if (value := element.get("id")) is not None and not _is_ncname(value)
    ]


@check("x-007")
def x_007(project: LoadedProject) -> list[LintMessage]:
    """Flag a local ``href``/``src`` whose file or fragment does not exist."""
    files = set(project.files)
    ids: dict[Path, set[str]] = {}
    messages: list[LintMessage] = []
    for path, tree in _xhtml_trees(project):
        for name, attribute in (("a", "href"), ("img", "src"), ("link", "href")):
            for element in _html_elements(tree, name):
                reference = element.get(attribute)
                if reference is None:
                    continue
                resolved = resolve_reference(path, reference)
                if resolved is None:
                    continue
                target, fragment = resolved
                if target not in files:
                    broken = True
                elif fragment and target in project.trees and target.suffix == ".xhtml":
                    if target not in ids:
                        ids[target] = {
                            value
                            for e in project.trees[target].getroot().iter("*")
                            if (value := e.get("id")) is not None
                        }
                    broken = fragment not in ids[target]
                else:
                    broken = False
                if broken:
                    messages.append(
                        _message(project, "x-007", path, element, reference=reference)
                    )
    return messages


@check("x-008")
def x_008(project: LoadedProject) -> list[LintMessage]:
    """Flag an ``a`` element with no ``href``."""
    return [
        _message(project, "x-008", path, element, _start_tag(element))
        for path, tree in _xhtml_trees(project)
        for element in _html_elements(tree, "a")
        if element.get("href") is None
    ]
