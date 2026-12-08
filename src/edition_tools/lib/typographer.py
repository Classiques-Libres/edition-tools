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
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib.cleaner import is_mixed
from edition_tools.lib.language_tag import primary_subtag
from edition_tools.lib.typography.registry import rule_key, rules_for
from edition_tools.lib.typography.tracked import (
    BR_SENTINEL,
    PROTECTED_SENTINEL,
    TrackedText,
)
from edition_tools.lib.xhtml import XML_LANG, localname

logger = logging.getLogger(__name__)
t = I18n("typogrify", None)
_ = t.gettranslation

PROTECTED = frozenset(
    {"pre", "code", "kbd", "samp", "var", "script", "style", "math", "svg"}
)
"""Local names of Protected_Elements (any namespace)."""

_XML_WHITESPACE = " \t\r\n"

NodeKind = Literal["text", "tail"]


def is_protected(element: LxmlElement) -> bool:
    """Tell whether an element is a Protected_Element root."""
    return localname(element) in PROTECTED


def language(element: LxmlElement, inherited: str | None) -> str | None:
    """Return the Element_Language: own ``xml:lang``, else own ``lang``, else inherited.

    An empty or blank value is kept as is; ``registry.rule_key`` maps it to None,
    so the element's text is left unchanged (Req 3.2).
    """
    value = element.get(XML_LANG)
    if value is None:
        value = element.get("lang")
    return inherited if value is None else value


def root_language(
    root: LxmlElement, path: Path, *, ns: str = "typogrify"
) -> str | None:
    """Return the root's Element_Language, or None (after a warning) if it has none.

    Logs ``warning.no-language`` when neither attribute holds a non-blank value
    (Req 2.3), and ``warning.language-conflict`` when both are set with different
    primary subtags; ``xml:lang`` wins (Req 2.4). Both keys resolve in ``ns``.
    """
    xml_lang = root.get(XML_LANG)
    lang = root.get("lang")
    xml_blank = xml_lang is None or not xml_lang.strip(_XML_WHITESPACE)
    lang_blank = lang is None or not lang.strip(_XML_WHITESPACE)
    if xml_blank and lang_blank:
        logger.warning(_("warning.no-language", ns).format(path=path))
        return None
    if (
        not xml_blank
        and not lang_blank
        and xml_lang is not None
        and lang is not None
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


Part = tuple[str, int, str | None]
"""``(string, owner, lang key)``; sentinels have owner -1."""


def _collect(
    element: LxmlElement,
    lang: str | None,
    nodes: list[tuple[LxmlElement, NodeKind]],
    parts: list[Part],
) -> None:
    r"""Append the text and tail nodes below ``element`` to ``nodes``/``parts``.

    Each node is one part, owner = its index in ``nodes``. Protected_Elements
    become ``\x00`` and ``br`` becomes ``\x01`` (Req 3.9), right before that
    child's tail; comments and processing instructions contribute only their
    tails. Child elements (inline, or block-level under a refined
    Mixed_Content_Element) are collected with their own language; a tail takes
    the language of ``element``.
    """
    key = rule_key(lang)
    parts.append((_nfc(element.text), len(nodes), key))
    nodes.append((element, "text"))
    for child in element:
        if not isinstance(child.tag, str):
            pass  # Comment or processing instruction: only its tail is text.
        elif is_protected(child):
            parts.append((PROTECTED_SENTINEL, -1, None))
        elif localname(child) == "br":
            parts.append((BR_SENTINEL, -1, None))
        else:
            _collect(child, language(child, lang), nodes, parts)
        parts.append((_nfc(child.tail), len(nodes), key))
        nodes.append((child, "tail"))


@dataclass
class Block:
    """A collected Block_Text, shared by ``typogrify`` and ``semanticate``.

    Attributes:
        nodes: ``(element, "text" | "tail")`` per owner index.
        originals: Original value (before NFC) of each node, by owner index.
        spans: ``(start, end)`` of each owner's characters in ``text.text`` as
            collected (before any rule rewrites it), by owner index.
        text: The tracked characters (owner, language key, ``sup`` per character).
    """

    nodes: list[tuple[LxmlElement, NodeKind]]
    originals: list[str | None]
    spans: list[tuple[int, int]]
    text: TrackedText


def collect_block(element: LxmlElement, lang: str | None) -> Block:
    """Collect the Block_Text rooted at a Mixed_Content_Element.

    Args:
        element: The Mixed_Content_Element.
        lang: Its Element_Language (a tail takes the language of its parent).

    Returns:
        The Block with its nodes, original values, spans and ``TrackedText``.
    """
    nodes: list[tuple[LxmlElement, NodeKind]] = []
    parts: list[Part] = []
    _collect(element, lang, nodes, parts)
    spans: list[tuple[int, int]] = []
    offset = 0
    for string, owner, _key in parts:
        if owner >= 0:  # owners appear once each, in index order
            spans.append((offset, offset + len(string)))
        offset += len(string)
    originals = [e.text if kind == "text" else e.tail for e, kind in nodes]
    return Block(nodes, originals, spans, TrackedText.from_parts(parts))


def _runs(chars: list[tuple[str, bool]]) -> list[tuple[str, bool]]:
    """Merge consecutive ``(char, sup)`` pairs into runs of equal ``sup`` flag."""
    runs: list[tuple[str, bool]] = []
    for char, sup in chars:
        if runs and runs[-1][1] == sup:
            runs[-1] = (runs[-1][0] + char, sup)
        else:
            runs.append((char, sup))
    return runs


def _write_back(block: Block, text: TrackedText) -> bool:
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
            parent = element.getparent()
            if parent is None:
                raise ValueError("A tail node must have a parent")
            index = parent.index(element) + 1
        # Runs alternate: each sup run is followed by at most one plain run.
        new: LxmlElement | None = None
        for value, sup in runs:
            if sup:
                new = parent.makeelement(sup_tag)
                new.text = value
                parent.insert(index, new)
                index += 1
                changed = True
            else:
                if new is None:
                    raise ValueError("A plain run must follow a superscript run")
                new.tail = value
    return changed


def _process_block(
    element: LxmlElement, lang: str | None, *, path: Path, quotes: bool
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


def walk_blocks(
    element: LxmlElement,
    inherited: str | None,
    action: Callable[[LxmlElement, str | None], bool],
    *,
    skip: Callable[[LxmlElement], bool] = is_protected,
) -> bool:
    """Find the Block_Text roots below ``element`` and run ``action`` on each.

    Elements for which ``skip`` is true are skipped with their descendants
    (Protected_Elements by default, Req 3.3); comments and processing
    instructions are ignored. A Block_Text root is the topmost
    Mixed_Content_Element; ``action(root, lang)`` gets its Element_Language.

    Returns:
        True if any action reported a change.
    """
    if skip(element):
        return False
    lang = language(element, inherited)
    if is_mixed(element):
        return action(element, lang)
    changed = False
    for child in element.iterchildren(etree.Element):
        changed |= walk_blocks(child, lang, action, skip=skip)
    return changed


def _typogrify_alts(root: LxmlElement, *, quotes: bool) -> bool:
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
        # The formatter strips attribute values: the rules see what it will keep,
        # so a second pass reads the same text (idempotence).
        text = TrackedText.from_string(_nfc(alt).strip(" \t\r\n"), key)
        rules_for(key)(text, quotes=quotes, elements=False)
        if text.text != _nfc(alt):
            img.set("alt", text.text)
            changed = True
    return changed


def typogrify_tree(tree: LxmlElementTree, *, path: Path, quotes: bool) -> bool:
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
    changed = walk_blocks(root, None, partial(_process_block, path=path, quotes=quotes))
    return _typogrify_alts(root, quotes=quotes) | changed
