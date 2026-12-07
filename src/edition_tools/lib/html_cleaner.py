# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Clean imported Project Gutenberg / Wikibooks content into XHTML fragments.

Logic for the Gutenberg banner is adapted in spirit from Standard Ebooks tools
(https://github.com/standardebooks/tools). Output is always well-formed XML
serialized by ``lxml.etree.tostring(method="xml")``.
"""

import html
import logging
import re

from lxml import etree
from lxml import html as lxml_html

_logger = logging.getLogger(__name__)

_START_RE = re.compile(r"^\*\*\* ?START OF\b")
_END_RE = re.compile(r"^\*\*\* ?END OF\b")
_BLANK_RUN_RE = re.compile(r"\n\s*\n")
_NOISE_CLASSES = ("mw-editsection", "navbox", "toc")


def strip_gutenberg_banner(text: str) -> str:
    r"""Return the lines strictly between the ``*** START OF`` and ``*** END OF`` lines.

    The result is the lines joined with ``\\n`` (no trailing newline). If a
    marker is missing, the text is kept from the start / to the end respectively.

    Args:
        text: Full Project Gutenberg plain text.

    Returns:
        The body text without the Gutenberg header and footer.
    """
    lines = text.split("\n")
    start = next((i for i, ln in enumerate(lines) if _START_RE.match(ln)), -1)
    end = next(
        (i for i in range(len(lines) - 1, start, -1) if _END_RE.match(lines[i])),
        len(lines),
    )
    return "\n".join(lines[start + 1 : end])


def _inner_xml(element: lxml_html.HtmlElement) -> str:
    """Serialize the children of ``element`` as well-formed XML."""
    parts = [html.escape(element.text or "", quote=False)]
    parts += [
        etree.tostring(child, method="xml", encoding="unicode", with_tail=True)
        for child in element
    ]
    return "".join(parts).strip()


def _body(markup: str) -> lxml_html.HtmlElement:
    """Parse ``markup`` leniently and return its ``<body>`` element."""
    if not markup.strip():
        return lxml_html.fromstring("<body></body>")
    body = lxml_html.document_fromstring(markup).body
    if body is None:
        raise ValueError("HTML document has no body")
    return body


def _deepest_with(body: lxml_html.HtmlElement, pattern: re.Pattern[str], *, last: bool):
    """Find the deepest element whose own text/tail contains a line matching pattern."""
    found = None
    for el in body.iter():
        if not isinstance(el.tag, str):
            continue
        own = el.text or ""
        if any(pattern.match(ln.strip()) for ln in own.split("\n")):
            found = el
            if not last:
                return el
    return found


def _drop_before(el: lxml_html.HtmlElement, body: lxml_html.HtmlElement) -> None:
    """Remove ``el`` and everything preceding it in document order up to ``body``."""
    drop_self = True
    while el is not body:
        parent = el.getparent()
        if parent is None:
            raise ValueError("Element is not inside the body")
        for sib in list(parent)[: list(parent).index(el)]:
            parent.remove(sib)
        parent.text = None
        if drop_self:
            parent.remove(el)
        drop_self = False
        el = parent


def _drop_after(el: lxml_html.HtmlElement, body: lxml_html.HtmlElement) -> None:
    """Remove ``el`` and everything following it in document order up to ``body``."""
    drop_self = True
    while el is not body:
        parent = el.getparent()
        if parent is None:
            raise ValueError("Element is not inside the body")
        for sib in list(parent)[list(parent).index(el) + 1 :]:
            parent.remove(sib)
        el.tail = None
        if drop_self:
            parent.remove(el)
        drop_self = False
        el = parent


def clean_gutenberg_html(html_text: str) -> str:
    """Drop the Gutenberg header/footer and return the body as XHTML.

    Args:
        html_text: A Project Gutenberg HTML edition.

    Returns:
        The inner content of ``<body>`` serialized as well-formed XML.
    """
    body = _body(html_text)
    for el in body.xpath("//script|//style"):
        el.drop_tree()
    end = _deepest_with(body, _END_RE, last=True)
    if end is not None:
        _drop_after(end, body)
    start = _deepest_with(body, _START_RE, last=False)
    if start is not None:
        _drop_before(start, body)
    return _inner_xml(body)


def clean_wikibooks_html(html_text: str) -> str:
    """Remove edit links, navboxes, tables of contents and scripts; return XHTML.

    Args:
        html_text: HTML as returned by the MediaWiki parse API.

    Returns:
        The inner content of ``<body>`` serialized as well-formed XML.
    """
    body = _body(html_text)
    conditions = [
        f"contains(concat(' ', normalize-space(@class), ' '), ' {c} ')"
        for c in _NOISE_CLASSES
    ]
    for el in body.xpath(f"//script|//*[{' or '.join(conditions)}]"):
        if el.getparent() is not None:
            el.drop_tree()
    return _inner_xml(body)


def plain_text_to_xhtml_paragraphs(text: str) -> str:
    """Wrap each blank-line separated block of ``text`` in an escaped ``<p>``.

    Args:
        text: Plain text.

    Returns:
        Concatenated ``<p>`` elements, one per non-empty block, joined by newlines.
    """
    blocks = (b.strip() for b in _BLANK_RUN_RE.split(text.replace("\r\n", "\n")))
    return "\n".join(f"<p>{html.escape(b, quote=False)}</p>" for b in blocks if b)
