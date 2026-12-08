# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Metadata checks ``m-001`` to ``m-009`` (Requirement 6).

Adapted from the metadata checks of ``se/se_epub_lint.py`` of Standard Ebooks
tools. Every message is about the Metadata_File, except ``m-007`` which also
scans the Content_Files read as text.
"""

import logging
import re
from datetime import datetime

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib.language_tag import is_valid_language_tag
from edition_tools.lib.linter import (
    Excerpt,
    LintMessage,
    LoadedProject,
    check,
)
from edition_tools.lib.xhtml import (
    DC_NAMESPACE,
    OPF_NAMESPACE,
    children,
    localname,
)

_logger = logging.getLogger(__name__)
t = I18n("lint", None)
_ = t.gettranslation

_PLACEHOLDER_RE = re.compile(r"\{\{[^{}]+\}\}")
_MODIFIED_RE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
_REQUIRED = ("identifier", "title", "language", "rights", "creator")


def _metadata(loaded: LoadedProject) -> LxmlElement | None:
    """Return the ``metadata`` element of the package, if any."""
    root = loaded.project.metadata_tree.getroot()
    for child in children(root):
        if localname(child) == "metadata":
            return child
    return None


def _items(loaded: LoadedProject) -> list[LxmlElement]:
    """Return the element children of ``metadata`` (empty when it is absent)."""
    metadata = _metadata(loaded)
    return children(metadata) if metadata is not None else []


def _dc(loaded: LoadedProject, name: str) -> list[LxmlElement]:
    """Return the ``dc:<name>`` children of ``metadata``."""
    return [e for e in _items(loaded) if e.tag == f"{{{DC_NAMESPACE}}}{name}"]


def _metas(loaded: LoadedProject, prop: str) -> list[LxmlElement]:
    """Return the ``meta`` children of ``metadata`` with ``property=prop``."""
    return [
        e
        for e in _items(loaded)
        if e.tag == f"{{{OPF_NAMESPACE}}}meta" and e.get("property") == prop
    ]


def _name(element: LxmlElement) -> str:
    """Return the display name of an element: ``dc:title``, ``meta``, ..."""
    local = localname(element)
    return f"dc:{local}" if etree.QName(element).namespace == DC_NAMESPACE else local


def _message(
    loaded: LoadedProject,
    code: str,
    severity: str,
    element: LxmlElement | None = None,
    **values: str,
) -> LintMessage:
    """Build a message about the Metadata_File, with a translated text."""
    return LintMessage(
        code,
        severity,  # type: ignore[arg-type]
        loaded.project.metadata_path,
        element.sourceline if element is not None else None,
        _(code, loaded.ns).format(**values),
    )


def _refined(loaded: LoadedProject, prop: str) -> set[str]:
    """Return the ``refines`` targets (with ``#``) of ``meta property=prop``."""
    return {m.get("refines", "") for m in _metas(loaded, prop)}


@check("m-001")
def m_001(loaded: LoadedProject) -> list[LintMessage]:
    """Report each required metadata element that is missing."""
    missing = [f"dc:{n}" for n in _REQUIRED if not _dc(loaded, n)]
    if not _metas(loaded, "dcterms:modified"):
        missing.append("meta dcterms:modified")
    return [_message(loaded, "m-001", "error", name=n) for n in missing]


@check("m-002")
def m_002(loaded: LoadedProject) -> list[LintMessage]:
    """Report a missing or dangling ``unique-identifier``."""
    root = loaded.project.metadata_tree.getroot()
    value = root.get("unique-identifier")
    if value and any(e.get("id") == value for e in _dc(loaded, "identifier")):
        return []
    return [_message(loaded, "m-002", "error", root)]


@check("m-003")
def m_003(loaded: LoadedProject) -> list[LintMessage]:
    """Report each empty metadata element."""
    return [
        _message(loaded, "m-003", "error", e, name=_name(e))
        for e in _items(loaded)
        if not (e.text or "").strip() and not len(e) and e.get("href") is None
    ]


@check("m-004")
def m_004(loaded: LoadedProject) -> list[LintMessage]:
    """Report each ``refines`` value that does not point at an ``id``."""
    root = loaded.project.metadata_tree.getroot()
    ids = {e.get("id") for e in root.iter() if isinstance(e.tag, str) and e.get("id")}
    return [
        _message(loaded, "m-004", "error", e, value=refines)
        for e in root.iter()
        if isinstance(e.tag, str)
        and (refines := e.get("refines")) is not None
        and not (refines.startswith("#") and refines[1:] in ids)
    ]


@check("m-005")
def m_005(loaded: LoadedProject) -> list[LintMessage]:
    """Report each ``dc:language`` that is not shaped like a language tag."""
    return [
        _message(loaded, "m-005", "error", e, value=(e.text or "").strip())
        for e in _dc(loaded, "language")
        if not is_valid_language_tag((e.text or "").strip())
    ]


def _valid_timestamp(value: str) -> bool:
    """Return True for a real ``YYYY-MM-DDThh:mm:ssZ`` date and time."""
    if not _MODIFIED_RE.fullmatch(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True


@check("m-006")
def m_006(loaded: LoadedProject) -> list[LintMessage]:
    """Report each ``dcterms:modified`` that is not a real timestamp."""
    return [
        _message(loaded, "m-006", "error", e, value=(e.text or "").strip())
        for e in _metas(loaded, "dcterms:modified")
        if not _valid_timestamp((e.text or "").strip())
    ]


@check("m-007")
def m_007(loaded: LoadedProject) -> list[LintMessage]:
    """Report each text file that still holds a ``{{placeholder}}``."""
    messages: list[LintMessage] = []
    for path in sorted(loaded.texts):
        excerpts = tuple(
            Excerpt(m.group(), loaded.texts[path].count("\n", 0, m.start()) + 1)
            for m in _PLACEHOLDER_RE.finditer(loaded.texts[path])
        )
        if excerpts:
            messages.append(
                LintMessage(
                    "m-007",
                    "error",
                    path,
                    text=_("m-007", loaded.ns),
                    excerpts=excerpts,
                )
            )
    return messages


def _unrefined(loaded: LoadedProject, names: tuple[str, ...], prop: str):
    """Yield the ``dc:`` elements of ``names`` that no ``meta prop`` refines."""
    refined = _refined(loaded, prop)
    for name in names:
        for element in _dc(loaded, name):
            if f"#{element.get('id')}" not in refined or not element.get("id"):
                yield element


@check("m-008")
def m_008(loaded: LoadedProject) -> list[LintMessage]:
    """Report each creator or contributor without a ``role``."""
    return [
        _message(loaded, "m-008", "review", e, name=_name(e))
        for e in _unrefined(loaded, ("creator", "contributor"), "role")
    ]


@check("m-009")
def m_009(loaded: LoadedProject) -> list[LintMessage]:
    """Report each title without a ``file-as``."""
    return [
        _message(loaded, "m-009", "review", e)
        for e in _unrefined(loaded, ("title",), "file-as")
    ]
