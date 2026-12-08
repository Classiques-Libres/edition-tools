# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Title_Generator: deduce the title of an XHTML file from its body.

Adapted from ``generate_title`` of Standard Ebooks tools (``se/formatting.py``).
"""

import copy
import logging
from pathlib import Path

from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib.cleaner import format_tree, parse_markup
from edition_tools.lib.errors import BuildError
from edition_tools.lib.language_tag import primary_subtag
from edition_tools.lib.template_strings import load_strings
from edition_tools.lib.typography.registry import (
    subtitle_separator,
    title_case,
)
from edition_tools.lib.xhtml import (
    XML_LANG,
    XML_WS,
    children,
    epub_types,
    localname,
    strip_noterefs,
)

_command_logger = logging.getLogger("edition_tools.commands.build_title")
NS = "build-title"
t = I18n(NS, None)
_ = t.gettranslation

_SECTIONS = {"section", "article"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_DIVISIONS = {"part", "division", "volume"}


def _text(element: LxmlElement) -> str:
    """Return the text content of an element, without comment text."""
    return str(element.xpath("string()"))


def _is_title_hgroup(hgroup: LxmlElement) -> bool:
    """Tell whether no ancestor of an hgroup already carries a heading (Req 4.2)."""
    for ancestor in hgroup.iterancestors():
        for kid in children(ancestor):
            if localname(kid) in _HEADINGS:
                return False
            if localname(kid) == "header" and not any(
                localname(k) == "hgroup" for k in children(kid)
            ):
                return False
    return True


def _title_from_hgroup(hgroup: LxmlElement, lang: str) -> str:
    """Build the title of a Title_Hgroup (Req 4.3 to 4.8)."""
    section = next(
        (a for a in hgroup.iterancestors() if localname(a) in _SECTIONS), None
    )
    if section is None:
        raise BuildError(_("error.hgroup-no-section"))
    work = copy.deepcopy(hgroup)
    strip_noterefs(work)
    kids = children(work)
    if not kids:
        raise BuildError(_("error.hgroup-empty"))
    tokens = set(epub_types(section))
    if not tokens & _DIVISIONS and (
        "halftitlepage" in tokens or "title" in epub_types(kids[0])
    ):
        kids = [k for k in kids if "subtitle" not in epub_types(k)]
    if not kids:
        return ""
    title = _text(kids[0])
    if len(kids) > 1:
        title += subtitle_separator(lang) + _text(kids[1])
    return title


def _title_for_token(token: str, strings: dict[str, str], lang: str) -> str:
    """Return the title of a front/back matter type token (Req 4.11)."""
    key = f"title-type-{token}"
    if key in strings:
        return strings[key]
    words = token.replace("-", " ")
    if title_case(lang):
        return " ".join(w[:1].upper() + w[1:] for w in words.split(" "))
    return words[:1].upper() + words[1:]


def _normalize(text: str, lang: str) -> str:
    """Normalize whitespace, U+2060 and NBSP of a title (Req 4.13)."""
    text = text.replace("\u2060", "")
    if lang != "fr":
        text = text.replace("\u00a0", " ")
    return XML_WS.sub(" ", text).strip(" ")


def _from_root_section(section: LxmlElement, lang: str) -> str | None:
    """Return the title found in the root section (hgroup, then heading), if any."""
    hgroups = (h for h in section.iter() if localname(h) == "hgroup")
    hgroup = next((h for h in hgroups if _is_title_hgroup(h)), None)
    if hgroup is not None:
        return _title_from_hgroup(hgroup, lang)
    heading = next((h for h in section.iter() if localname(h) in _HEADINGS), None)
    if heading is None:
        return None
    work = copy.deepcopy(heading)
    strip_noterefs(work)
    return _text(work)


def _from_only_child(body: LxmlElement, strings: dict[str, str], lang: str) -> str:
    """Return the title from the deepest section that is an only child, or ""."""
    only_children = [
        s
        for s in body.iter()
        if localname(s) in _SECTIONS
        and (parent := s.getparent()) is not None
        and len(children(parent)) == 1
    ]
    if not only_children:
        return ""
    tokens = epub_types(only_children[-1])
    if "z3998:frontispiece" in tokens:
        return strings["title-frontispiece"]
    token = next((t for t in tokens if ":" not in t), None)
    return _title_for_token(token, strings, lang) if token is not None else ""


def _deduce(root: LxmlElement, strings: dict[str, str], lang: str) -> str:
    """Apply the ordered title rules and return the raw, unnormalized title."""
    body = next((c for c in root if localname(c) == "body"), None)
    if body is None:
        return ""
    if any(
        "titlepage" in epub_types(s) for s in body.iter() if localname(s) in _SECTIONS
    ):
        return strings["title-titlepage"]
    root_section = next(
        (c for c in children(body) if localname(c) in _SECTIONS | {"nav"}), None
    )
    if root_section is not None:
        title = _from_root_section(root_section, lang)
        if title is not None:
            return title
    return _from_only_child(body, strings, lang)


def deduce_title(root: LxmlElement, strings: dict[str, str], lang: str) -> str:
    """Deduce the title of one XHTML file's body (Requirement 4).

    Args:
        root: The root element of the XHTML file.
        strings: The Book_Strings table, English fallback already applied.
        lang: The primary subtag of the Book_Language (may be empty).

    Returns:
        The normalized title, or "" if no rule applies.

    Raises:
        BuildError: A Title_Hgroup has no ancestor section or article, or no child
            element. The caller adds the file name.
    """
    return _normalize(_deduce(root, strings, lang), lang)


def _title_elements(root: LxmlElement) -> list[LxmlElement]:
    """Return every ``head/title`` element of the root (Title_Element)."""
    return root.xpath("*[local-name()='head']/*[local-name()='title']")  # type: ignore[return-value]


def process_title(
    path: Path, text: str, data: bytes, *, stdout: bool
) -> tuple[str, bytes | None]:
    """Deduce the title of one file and compute its new content in memory.

    Args:
        path: The ``.xhtml`` file.
        text: Its decoded text.
        data: Its bytes on disk.
        stdout: Whether the title is only printed (the file is not rewritten).

    Returns:
        ``(title, new bytes or None if unchanged)``.

    Raises:
        DraftBuilderError: The file cannot be parsed, or has no title source.
    """
    tree = parse_markup(text, path=path, ns=NS)
    root = tree.getroot()
    lang = primary_subtag(root.get(XML_LANG) or root.get("lang") or "")
    try:
        title = deduce_title(root, load_strings(lang), lang)
    except BuildError as error:
        raise BuildError(_("error.in-file").format(path=path, reason=error)) from error
    if not title:
        _command_logger.warning(_("warning.title-not-found").format(path=path))
        return title, None
    elements = _title_elements(root)
    if not elements:
        _command_logger.warning(_("warning.no-title-element").format(path=path))
    if stdout or not elements:
        return title, None
    for element in elements:
        for child in list(element):
            element.remove(child)
        element.text = title
    output = format_tree(tree, path=path, ns=NS).encode("utf-8")
    return title, (output if output != data else None)
