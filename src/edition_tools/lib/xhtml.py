# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Namespaces and small DOM helpers shared by the XHTML/OPF modules.

One public definition of the XHTML, OPS, OPF, DC and XML namespaces, of the
XML_Whitespace pattern, and of the element helpers several modules need
(local name, ``epub:type`` tokens, element children, noteref removal, ``epub``
namespace binding).
"""

import re

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

XHTML_NAMESPACE = "http://www.w3.org/1999/xhtml"
OPS_NAMESPACE = "http://www.idpf.org/2007/ops"
OPF_NAMESPACE = "http://www.idpf.org/2007/opf"
DC_NAMESPACE = "http://purl.org/dc/elements/1.1/"
XML_NAMESPACE = "http://www.w3.org/XML/1998/namespace"
EPUB_TYPE = f"{{{OPS_NAMESPACE}}}type"
"""Clark name of the ``epub:type`` attribute."""
XML_LANG = f"{{{XML_NAMESPACE}}}lang"
"""Clark name of the ``xml:lang`` attribute."""
XML_WS = re.compile(r"[ \t\r\n]+")
"""A run of XML_Whitespace (space, tab, CR, LF)."""


def localname(element: LxmlElement) -> str:
    """Return the local name of an element, or "" for comments and PIs."""
    tag = element.tag
    return etree.QName(tag).localname if isinstance(tag, str) else ""


def split_tokens(value: str) -> list[str]:
    """Split an attribute value on runs of XML_Whitespace.

    Other whitespace, such as U+00A0, stays inside a token.

    Args:
        value: The attribute value.

    Returns:
        The non-empty tokens, in source order.
    """
    return [token for token in XML_WS.split(value) if token]


def epub_types(element: LxmlElement) -> list[str]:
    """Return the ``epub:type`` tokens of an element, split on XML_Whitespace."""
    return split_tokens(element.get(EPUB_TYPE) or "")


def children(element: LxmlElement) -> list[LxmlElement]:
    """Return the element children (no comments or PIs) of an element."""
    return [c for c in element if isinstance(c.tag, str)]


def strip_noterefs(element: LxmlElement) -> None:
    """Remove every ``noteref`` descendant, keeping the text that follows it."""
    for note in [e for e in element.iterdescendants() if "noteref" in epub_types(e)]:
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


def fix_epub_namespace(tree: LxmlElementTree) -> None:
    """Bind ``epub`` to the OPS_Namespace once, on the root (Req 3.9, 10.6).

    lxml declares a fresh prefix (``ns0``) on an element that gets an
    ``epub:type`` outside the scope of an ``epub`` binding. Only then,
    ``cleanup_namespaces`` moves one ``xmlns:epub`` to the root and renames those
    prefixes; every other declared prefix is kept, so unused declarations stay.
    """
    elements = list(tree.getroot().iter(etree.Element))
    if all(
        e.nsmap.get("epub") == OPS_NAMESPACE for e in elements if EPUB_TYPE in e.attrib
    ):
        return
    keep = {
        prefix
        for e in elements
        for prefix, uri in e.nsmap.items()
        if prefix is not None and (uri != OPS_NAMESPACE or prefix == "epub")
    }
    etree.cleanup_namespaces(
        tree, top_nsmap={"epub": OPS_NAMESPACE}, keep_ns_prefixes=sorted(keep)
    )
