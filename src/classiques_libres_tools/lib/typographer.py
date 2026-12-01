# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Apply the typography Rule_Sets to a parsed XHTML document (``typogrify``).

Adapted from ``se typogrify`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/typography.py``), with rules chosen
per element from the nearest declared ``xml:lang`` or ``lang``.
"""

import logging
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from lxml import etree

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import is_mixed
from classiques_libres_tools.lib.language_tag import primary_subtag
from classiques_libres_tools.lib.typography.registry import rule_key, rules_for
from classiques_libres_tools.lib.typography.tracked import (
    BR_SENTINEL,
    PROTECTED_SENTINEL,
    TrackedText,
)

logger = logging.getLogger(__name__)
t = I18n("typogrify", None)
_ = t.gettranslation

PROTECTED = frozenset(
    {"pre", "code", "kbd", "samp", "var", "script", "style", "math", "svg"}
)
"""Local names of Protected_Elements (any namespace)."""

_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_XML_WHITESPACE = " \t\r\n"

NodeKind = Literal["text", "tail"]


def localname(element: etree._Element) -> str:
    """Return the local name of an element, ignoring its namespace."""
    return etree.QName(element).localname


def is_protected(element: etree._Element) -> bool:
    """Tell whether an element is a Protected_Element root."""
    return localname(element) in PROTECTED


def language(element: etree._Element, inherited: str | None) -> str | None:
    """Return the Element_Language: own ``xml:lang``, else own ``lang``, else inherited.

    An empty or blank value is kept as is; ``registry.rule_key`` maps it to None,
    so the element's text is left unchanged (Req 3.2).
    """
    value = element.get(_XML_LANG)
    if value is None:
        value = element.get("lang")
    return inherited if value is None else value


def root_language(
    root: etree._Element, path: Path, *, ns: str = "typogrify"
) -> str | None:
    """Return the root's Element_Language, or None (after a warning) if it has none.

    Logs ``warning.no-language`` when neither attribute holds a non-blank value
    (Req 2.3), and ``warning.language-conflict`` when both are set with different
    primary subtags; ``xml:lang`` wins (Req 2.4). Both keys resolve in ``ns``.
    """
    xml_lang = root.get(_XML_LANG)
    lang = root.get("lang")
    xml_blank = xml_lang is None or not xml_lang.strip(_XML_WHITESPACE)
    lang_blank = lang is None or not lang.strip(_XML_WHITESPACE)
    if xml_blank and lang_blank:
        logger.warning(_("warning.no-language", ns).format(path=path))
        return None
    if (
        not xml_blank
        and not lang_blank
        and primary_subtag(xml_lang.strip(_XML_WHITESPACE))
        != primary_subtag(lang.strip(_XML_WHITESPACE))
    ):
        logger.warning(
            _("warning.language-conflict", ns).format(
                path=path, xml_lang=xml_lang, lang=lang
            )
        )
    return language(root, None)


def _nfc(value: str | None) -> str:
    """Return the NFC form of a text or tail value (empty for None)."""
    return unicodedata.normalize("NFC", value) if value else ""


@dataclass
class _Block:
    """One collected Block_Text.

    Attributes:
        nodes: ``(element, "text" | "tail")`` per owner index.
        originals: Original value (before NFC) of each node, by owner index.
        parts: ``(string, owner, lang key)`` parts, sentinels included.
    """

    nodes: list[tuple[etree._Element, NodeKind]] = field(default_factory=list)
    originals: list[str | None] = field(default_factory=list)
    parts: list[tuple[str, int, str | None]] = field(default_factory=list)

    def add(self, element: etree._Element, kind: NodeKind, key: str | None) -> None:
        """Record a text or tail node and its NFC characters."""
        value = element.text if kind == "text" else element.tail
        owner = len(self.nodes)
        self.nodes.append((element, kind))
        self.originals.append(value)
        self.parts.append((_nfc(value), owner, key))


def _collect(element: etree._Element, lang: str | None, block: _Block) -> None:
    r"""Append the text and tail nodes below ``element`` to ``block``, in order.

    Protected_Elements become ``\x00`` and ``br`` becomes ``\x01`` (Req 3.9);
    comments and processing instructions contribute only their tails. Child
    elements (inline, or block-level under a refined Mixed_Content_Element) are
    collected with their own language; a tail takes the language of ``element``.
    """
    key = rule_key(lang)
    block.add(element, "text", key)
    for child in element:
        if not isinstance(child.tag, str):
            pass  # Comment or processing instruction: only its tail is text.
        elif is_protected(child):
            block.parts.append((PROTECTED_SENTINEL, -1, None))
        elif localname(child) == "br":
            block.parts.append((BR_SENTINEL, -1, None))
        else:
            _collect(child, language(child, lang), block)
        block.add(child, "tail", key)


@dataclass
class Block:
    """A collected Block_Text, shared by ``typogrify`` and ``semanticate``.

    Attributes:
        nodes: ``(element, "text" | "tail")`` per owner index.
        originals: Original value (before NFC) of each node, by owner index.
        text: The tracked characters (owner, language key, ``sup`` per character).
    """

    nodes: list[tuple[etree._Element, NodeKind]]
    originals: list[str | None]
    text: TrackedText


def collect_block(element: etree._Element, lang: str | None) -> Block:
    """Collect the Block_Text rooted at a Mixed_Content_Element.

    Args:
        element: The Mixed_Content_Element.
        lang: Its Element_Language (a tail takes the language of its parent).

    Returns:
        The Block with its nodes, original values and ``TrackedText``.
    """
    block = _Block()
    _collect(element, lang, block)
    return Block(block.nodes, block.originals, TrackedText.from_parts(block.parts))


def _runs(chars: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """Merge consecutive ``(char, sup)`` pairs into runs of equal ``sup`` flag."""
    runs: list[tuple[str, bool]] = []
    for char, sup in chars:
        if runs and runs[-1][1] == sup:
            runs[-1] = (runs[-1][0] + char, sup)
        else:
            runs.append((char, sup))
    return runs


def _write_back(block: _Block | Block, text: TrackedText) -> bool:
    """Write the tracked characters back to the text and tail nodes.

    Characters are grouped by owner; each node's characters are split into runs
    of equal ``sup`` flag. The leading plain run becomes the node's value; each
    ``sup`` run becomes a new ``sup`` element (namespace of the Block_Text root,
    no attribute) whose tail is the plain run after it, inserted at the start of
    the element for a text node, right after the element for a tail node
    (Req 3.6, 7). A value equal to the NFC of the original is not assigned, so an
    NFC-only difference changes nothing (Req 10.3).

    Returns:
        True if any node changed or a ``sup`` element was inserted.
    """
    by_owner: list[list[tuple[str, bool]]] = [[] for _ in block.nodes]
    for char, meta in zip(text.text, text.meta, strict=True):
        if meta.owner >= 0:
            by_owner[meta.owner].append((char, meta.sup))
    root = block.nodes[0][0]
    sup_tag = etree.QName(etree.QName(root).namespace, "sup").text
    changed = False
    for owner, chars in enumerate(by_owner):
        element, kind = block.nodes[owner]
        runs = _runs(chars)
        head = "" if not runs or runs[0][1] else runs.pop(0)[0]
        if head != _nfc(block.originals[owner]):
            setattr(element, kind, head or None)
            changed = True
        if kind == "text":
            parent, index = element, 0
        else:
            parent, index = element.getparent(), element.getparent().index(element) + 1
        # Runs alternate: each sup run is followed by at most one plain run.
        for value, sup in runs:
            if sup:
                new = parent.makeelement(sup_tag)
                new.text = value
                parent.insert(index, new)
                index += 1
                changed = True
            else:
                new.tail = value
    return changed


def _process_block(
    element: etree._Element, lang: str | None, *, path: Path, quotes: bool
) -> bool:
    """Typogrify the Block_Text rooted at a Mixed_Content_Element.

    Collects the Block_Text, runs each registered Rule_Set present in it (sorted
    by key, ``paragraph`` set for ``p``), warns about odd straight quotes
    (Req 5.3, not with ``-n``), then writes the result back.

    Returns:
        True if any text node changed or a ``sup`` element was inserted.
    """
    block = collect_block(element, lang)
    text = block.text
    keys = sorted({meta.lang for meta in text.meta if meta.lang is not None})
    paragraph = localname(element) == "p"
    for key in keys:
        text.active = key
        odd = rules_for(key)(text, quotes=quotes, elements=True, paragraph=paragraph)
        if odd and quotes:
            logger.warning(
                _("warning.odd-quotes").format(path=path, line=element.sourceline)
            )
    text.active = None
    return _write_back(block, text)


def _walk(
    element: etree._Element, inherited: str | None, *, path: Path, quotes: bool
) -> bool:
    """Find the Block_Text roots below ``element`` and process them.

    Protected_Elements are skipped with their descendants (Req 3.3); comments and
    processing instructions are ignored.

    Returns:
        True if any node changed.
    """
    if is_protected(element):
        return False
    lang = language(element, inherited)
    if is_mixed(element):
        return _process_block(element, lang, path=path, quotes=quotes)
    changed = False
    for child in element:
        if isinstance(child.tag, str):
            changed |= _walk(child, lang, path=path, quotes=quotes)
    return changed


def _typogrify_alts(root: etree._Element, *, quotes: bool) -> bool:
    """Apply the Rule_Set of each ``img`` element's language to its ``alt`` (Req 3.5).

    An ``img`` below a Protected_Element is skipped. Rules run without ``sup``
    elements and without the odd-quote warning (Req 5.3 is per Block_Text); a
    value equal to the NFC of the original is not assigned.

    Returns:
        True if any ``alt`` value changed.
    """
    changed = False
    for img in root.iter("{*}img"):
        alt = img.get("alt")
        chain = [img, *img.iterancestors()]
        if alt is None or any(is_protected(e) for e in chain):
            continue
        lang = None
        for element in reversed(chain):
            lang = language(element, lang)
        key = rule_key(lang)
        if key is None:
            continue
        text = TrackedText.from_string(_nfc(alt), key)
        rules_for(key)(text, quotes=quotes, elements=False)
        if text.text != _nfc(alt):
            img.set("alt", text.text)
            changed = True
    return changed


def typogrify_tree(tree: etree._ElementTree, *, path: Path, quotes: bool) -> bool:
    """Typogrify a parsed XHTML document in place.

    Args:
        tree: The parsed document.
        path: The file, for warning messages.
        quotes: False for ``-n/--no-quotes`` (Req 5.5).

    Returns:
        True if any node changed.
    """
    root = tree.getroot()
    lang = root_language(root, path)
    if lang is None:
        return False
    changed = _walk(root, None, path=path, quotes=quotes)
    return _typogrify_alts(root, quotes=quotes) | changed
