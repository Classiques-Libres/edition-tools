# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Title_Generator: deduce the title of an XHTML file from its body.

Adapted from ``generate_title`` of Standard Ebooks tools (``se/formatting.py``).
"""

import copy
import re

from lxml import etree

from classiques_libres_tools.lib.errors import BuildError

_EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"
_SECTIONS = {"section", "article"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_DIVISIONS = {"part", "division", "volume"}
_XML_WHITESPACE = re.compile(r"[ \t\r\n]+")


def _name(element: etree._Element) -> str:
    """Return the local name of an element, or "" for comments and PIs."""
    tag = element.tag
    return etree.QName(tag).localname if isinstance(tag, str) else ""


def _tokens(element: etree._Element) -> list[str]:
    """Return the ``epub:type`` tokens of an element."""
    return (element.get(_EPUB_TYPE) or "").split()


def _children(element: etree._Element) -> list[etree._Element]:
    """Return the element children (no comments or PIs) of an element."""
    return [c for c in element if isinstance(c.tag, str)]


def _text(element: etree._Element) -> str:
    """Return the text content of an element, without comment text."""
    return str(element.xpath("string()"))


def _strip_noterefs(element: etree._Element) -> None:
    """Remove every ``noteref`` descendant, keeping the text that follows it."""
    for note in [e for e in element.iterdescendants() if "noteref" in _tokens(e)]:
        parent = note.getparent()
        if parent is None:
            continue
        if note.tail:
            previous = note.getprevious()
            if previous is not None:
                previous.tail = (previous.tail or "") + note.tail
            else:
                parent.text = (parent.text or "") + note.tail
        parent.remove(note)


def _is_title_hgroup(hgroup: etree._Element) -> bool:
    """Tell whether no ancestor of an hgroup already carries a heading (Req 4.2)."""
    for ancestor in hgroup.iterancestors():
        for kid in _children(ancestor):
            if _name(kid) in _HEADINGS:
                return False
            if _name(kid) == "header" and not any(
                _name(k) == "hgroup" for k in _children(kid)
            ):
                return False
    return True


def _title_from_hgroup(hgroup: etree._Element, lang: str) -> str:
    """Build the title of a Title_Hgroup (Req 4.3 to 4.8)."""
    section = next((a for a in hgroup.iterancestors() if _name(a) in _SECTIONS), None)
    if section is None:
        raise BuildError("title: the hgroup has no ancestor section or article")
    work = copy.deepcopy(hgroup)
    _strip_noterefs(work)
    kids = _children(work)
    if not kids:
        raise BuildError("title: no title found in the hgroup")
    tokens = set(_tokens(section))
    if not tokens & _DIVISIONS and (
        "halftitlepage" in tokens or "title" in _tokens(kids[0])
    ):
        kids = [k for k in kids if "subtitle" not in _tokens(k)]
    if not kids:
        return ""
    title = _text(kids[0])
    if len(kids) > 1:
        title += ("\u00a0: " if lang == "fr" else ": ") + _text(kids[1])
    return title


def _title_for_token(token: str, strings: dict[str, str], lang: str) -> str:
    """Return the title of a front/back matter type token (Req 4.11)."""
    key = f"title-type-{token}"
    if key in strings:
        return strings[key]
    words = token.replace("-", " ")
    if lang == "en":
        return " ".join(w[:1].upper() + w[1:] for w in words.split(" "))
    return words[:1].upper() + words[1:]


def _normalize(text: str, lang: str) -> str:
    """Normalize whitespace, U+2060 and NBSP of a title (Req 4.13)."""
    text = text.replace("\u2060", "")
    if lang != "fr":
        text = text.replace("\u00a0", " ")
    return _XML_WHITESPACE.sub(" ", text).strip(" ")


def _from_root_section(section: etree._Element, lang: str) -> str | None:
    """Return the title found in the root section (hgroup, then heading), if any."""
    hgroups = (h for h in section.iter() if _name(h) == "hgroup")
    hgroup = next((h for h in hgroups if _is_title_hgroup(h)), None)
    if hgroup is not None:
        return _title_from_hgroup(hgroup, lang)
    heading = next((h for h in section.iter() if _name(h) in _HEADINGS), None)
    if heading is None:
        return None
    work = copy.deepcopy(heading)
    _strip_noterefs(work)
    return _text(work)


def _from_only_child(body: etree._Element, strings: dict[str, str], lang: str) -> str:
    """Return the title from the deepest section that is an only child, or ""."""
    only_children = [
        s
        for s in body.iter()
        if _name(s) in _SECTIONS and len(_children(s.getparent())) == 1
    ]
    if not only_children:
        return ""
    tokens = _tokens(only_children[-1])
    if "z3998:frontispiece" in tokens:
        return strings["title-frontispiece"]
    token = next((t for t in tokens if ":" not in t), None)
    return _title_for_token(token, strings, lang) if token is not None else ""


def _deduce(root: etree._Element, strings: dict[str, str], lang: str) -> str:
    """Apply the ordered title rules and return the raw, unnormalized title."""
    body = next((c for c in root if _name(c) == "body"), None)
    if body is None:
        return ""
    if any("titlepage" in _tokens(s) for s in body.iter() if _name(s) in _SECTIONS):
        return strings["title-titlepage"]
    root_section = next(
        (c for c in _children(body) if _name(c) in _SECTIONS | {"nav"}), None
    )
    if root_section is not None:
        title = _from_root_section(root_section, lang)
        if title is not None:
            return title
    return _from_only_child(body, strings, lang)


def deduce_title(root: etree._Element, strings: dict[str, str], lang: str) -> str:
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
