# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Add semantic markup to a parsed XHTML document (``semanticate``).

Adapted from ``se semanticate`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/formatting.py``, ``semanticate``),
with the rules applied per text node on the Block_Text collected as for
``typogrify`` instead of regular expressions on the serialized file.
"""

import logging
import re
import unicodedata
from pathlib import Path

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib.cleaner import is_mixed
from edition_tools.lib.errors import SemanticateError
from edition_tools.lib.semantics import Edit, Piece
from edition_tools.lib.semantics.registry import rule_key, rule_set
from edition_tools.lib.typographer import (
    Block,
    collect_block,
    is_protected,
    language,
    root_language,
    walk_blocks,
)
from edition_tools.lib.typography.french import SR
from edition_tools.lib.typography.tracked import TrackedText
from edition_tools.lib.xhtml import (
    EPUB_TYPE,
    OPS_NAMESPACE,
    XHTML_NAMESPACE,
    XML_LANG,
    epub_types,
    fix_epub_namespace,
    localname,
    split_tokens,
)

logger = logging.getLogger(__name__)
_command_logger = logging.getLogger("edition_tools.commands.semanticate")
t = I18n("semanticate", None)
_ = t.gettranslation

NS = "semanticate"

_BODY = f"{{{XHTML_NAMESPACE}}}body"

IGNORED_TYPES = frozenset({"imprint", "copyright-page", "toc", "loi"})
"""Epub_Type tokens of an Ignored_File, compared case-sensitively (Req 2.3)."""

_NOT_ACRONYM = frozenset({"z3998:acronym", "z3998:initialism", "z3998:place", "se:era"})
"""Epub_Type tokens that block ``z3998:acronym`` (Req 9.2)."""
_EOC_END = re.compile(rf"(?:[\u201d\u2019]|(?:{SR})?»)?")
"""Form (a) of Req 9.3, used with ``fullmatch``."""
_EOC_NEXT = re.compile(rf"(?:{SR})(?:[\u201c\u2018]|«(?:{SR})?)?")
"""Form (b) of Req 9.3 up to the uppercase letter, checked separately."""
_BEFORE_NUMBER = frozenset(
    {
        "p.",
        "pp.",
        "t.",
        "vol.",
        "chap.",
        "Chap.",
        "No.",
        "Nos.",
        "Vol.",
        "Vols.",
        "vols.",
    }
)
"""Abbreviations preceding a number (Req 5.5, 8.4): no form (b) ``eoc`` (Req 9.3)."""


def _tokens(element: LxmlElement) -> set[str]:
    """Return the Epub_Type tokens of an element (split on XML_Whitespace)."""
    return set(epub_types(element))


def _body(root: LxmlElement) -> LxmlElement | None:
    """Return the first ``body`` element in the XHTML namespace, or None."""
    return next(root.iter(_BODY), None)


def is_ignored(tree: LxmlElementTree) -> bool:
    """Tell whether a document is an Ignored_File (Req 2.3).

    True when the ``body``, or a child element of the ``body``, has an Epub_Type
    token in :data:`IGNORED_TYPES`.
    """
    body = _body(tree.getroot())
    if body is None:
        return False
    return any(
        _tokens(element) & IGNORED_TYPES
        for element in (body, *body.iterchildren(etree.Element))
    )


def _is_semantic(element: LxmlElement) -> bool:
    """Tell whether an element is a Semantic_Element root (``abbr`` or roman)."""
    return localname(element) == "abbr" or "z3998:roman" in _tokens(element)


def _check_epub_prefix(root: LxmlElement, body: LxmlElement, path: Path) -> None:
    """Raise if ``epub`` is bound to a non-OPS namespace on the root or in the body.

    Raises:
        SemanticateError: Naming the file and the offending namespace (Req 3.10).
    """
    for element in (root, *body.iter(etree.Element)):
        uri = element.nsmap.get("epub")
        if uri is not None and uri != OPS_NAMESPACE:
            raise SemanticateError(
                _("error.epub-prefix").format(path=path, namespace=uri)
            )


def _mark_semantic(block: Block) -> frozenset[int]:
    """Make the characters of Semantic_Elements ineligible in the Block_Text.

    A ``text`` node of E, or the ``tail`` of a child of E, lies inside E; E's own
    tail does not. Characters of such nodes get ``lang = None``, so no Match can
    touch them while context still reads them (Req 3.3, 3.5).

    Returns:
        The owner indexes of the nodes inside a Semantic_Element.
    """
    root = block.nodes[0][0]
    ineligible: set[int] = set()
    for owner, (element, kind) in enumerate(block.nodes):
        node = element if kind == "text" else element.getparent()
        while node is not None:
            if _is_semantic(node):
                ineligible.add(owner)
                break
            if node is root:
                break
            node = node.getparent()
    if ineligible:
        text = block.text
        text.meta = [
            meta._replace(lang=None) if meta.owner in ineligible else meta
            for meta in text.meta
        ]
    return frozenset(ineligible)


def _acceptable(
    text: TrackedText, edit: Edit, key: str, ineligible: frozenset[int]
) -> bool:
    """Tell whether ``edit`` lies in one eligible node of language ``key``.

    Every character of ``[start, end)`` must share one ``owner >= 0`` outside
    ``ineligible`` and have ``lang == key``; sentinels (owner -1, lang None) and
    characters consumed by an earlier step (lang None) are rejected (Req 4.6, 7.7).
    """
    meta = text.meta[edit.start : edit.end]
    if not meta:
        return False
    owner = meta[0].owner
    return (
        owner >= 0
        and owner not in ineligible
        and all(m.owner == owner and m.lang == key for m in meta)
    )


def _plan(block: Block, ineligible: frozenset[int]) -> list[Edit]:
    """Run the Rule_Set steps on ``block.text`` and return the accepted Edits.

    Language keys are processed in sorted order and steps in Rule_Set order. Within
    one step, acceptable candidates are kept left-first, then longest, dropping any
    that overlap a kept one; the kept ranges are then set to ``lang = None`` so
    later steps skip them (Req 3.8, 4.7). Owners and text are never changed.

    Returns:
        The accepted Edits in document order.
    """
    text = block.text
    accepted: list[Edit] = []
    for key in sorted({m.lang for m in text.meta if m.lang is not None}):
        if rule_key(key) is None:
            continue
        text.active = key
        for rule in rule_set(key):
            kept: list[Edit] = []
            for edit in sorted(rule(text), key=lambda e: (e.start, e.start - e.end)):
                if (not kept or edit.start >= kept[-1].end) and _acceptable(
                    text, edit, key, ineligible
                ):
                    kept.append(edit)
            for edit in kept:
                for i in range(edit.start, edit.end):
                    text.meta[i] = text.meta[i]._replace(lang=None)
            accepted += kept
    return sorted(accepted, key=lambda e: e.start)


def _splice(block: Block, edits: list[Edit]) -> bool:
    """Splice the accepted Edits into ``block.nodes``.

    Edits are grouped by owner node. Each touched node's NFC value (its run of
    characters in the Block_Text) is rebuilt as plain runs and inserted elements:
    the leading run becomes the node's value, each element (namespace of the
    Block_Text root, text only, ``epub:type`` and ``xml:lang`` when set) is
    inserted at the start of the element for a text node, right after the element
    for a tail node, with the following run as its tail, as
    ``typographer._write_back`` does for ``sup`` (Req 3.6, 3.7, 10.5). Nodes with
    no edit are not touched, so NFC-only differences change nothing (Req 3.11).

    Returns:
        True if the tree changed.
    """
    text = block.text
    by_owner: dict[int, list[Edit]] = {}
    for edit in edits:
        by_owner.setdefault(text.meta[edit.start].owner, []).append(edit)
    namespace = etree.QName(block.nodes[0][0]).namespace
    for owner, node_edits in by_owner.items():
        # The rules never rewrite text.text, so the collected span is the owner's run.
        first, end = block.spans[owner]
        value = text.text[first:end]
        head = tail = ""
        fragments: list[tuple[Piece, str]] = []
        pos = 0
        for edit in sorted(node_edits, key=lambda e: e.start):
            tail += value[pos : edit.start - first]
            for piece in edit.pieces:
                if piece.tag is None:
                    tail += piece.text
                else:
                    if fragments:
                        previous, _ = fragments[-1]
                        fragments[-1] = (previous, tail)
                    else:
                        head = tail
                    fragments.append((piece, ""))
                    tail = ""
            pos = edit.end - first
        tail += value[pos:]
        if fragments:
            previous, _ = fragments[-1]
            fragments[-1] = (previous, tail)
        else:
            head = tail
        element, kind = block.nodes[owner]
        setattr(element, kind, head or None)
        if kind == "text":
            parent, index = element, 0
        else:
            parent = element.getparent()
            if parent is None:
                raise ValueError("A tail node must have a parent")
            index = parent.index(element) + 1
        for piece, tail in fragments:
            if piece.tag is None:
                raise ValueError("An inserted piece must have a tag")
            name = (
                etree.QName(piece.tag)
                if namespace is None
                else etree.QName(namespace, piece.tag)
            )
            new = parent.makeelement(name.text)
            if piece.epub_type:
                new.set(EPUB_TYPE, " ".join(piece.epub_type))
            if piece.xml_lang is not None:
                new.set(XML_LANG, piece.xml_lang)
            new.text = piece.text
            new.tail = tail or None
            parent.insert(index, new)
            index += 1
    return bool(by_owner)


def _process_block(block: Block, ineligible: frozenset[int]) -> bool:
    """Apply the Rule_Sets to one collected Block_Text and splice the result.

    ``block.text`` already has Semantic_Element, URL_Token and unregistered
    characters at ``lang = None``; ``ineligible`` lists the owners inside a
    Semantic_Element.

    Returns:
        True if the tree changed.
    """
    return _splice(block, _plan(block, ineligible))


def _semanticate_block(element: LxmlElement, lang: str | None) -> bool:
    """Collect the Block_Text rooted at ``element`` and semanticate it.

    Returns:
        True if any node changed.
    """
    block = collect_block(element, lang)
    # Contract of lib/semantics: ordinal_sup_follows reads text.nodes.
    block.text.nodes = block.nodes
    return _process_block(block, _mark_semantic(block))


def _skip(element: LxmlElement) -> bool:
    """Tell whether the walk skips ``element``: Protected or Semantic (Req 3.3, 3.4)."""
    return is_protected(element) or _is_semantic(element)


def _is_upper(char: str) -> bool:
    """Tell whether a character is an uppercase letter (Unicode category Lu)."""
    return unicodedata.category(char) == "Lu"


def _add_token(element: LxmlElement, name: str, token: str) -> bool:
    """Append ``token`` to the attribute ``name`` unless it is already there.

    The existing value is kept as is and the token is appended after one U+0020;
    an absent, empty or XML_Whitespace-only value becomes the token (Req 9.3, 9.4).

    Returns:
        True if the attribute changed.
    """
    value = element.get(name, "")
    if token in split_tokens(value):
        return False
    element.set(name, f"{value} {token}" if value.strip(" \t\r\n") else token)
    return True


def _ends_clause(text: str, pos: int, next_form: bool) -> bool:
    """Tell whether ``text[pos:]``, the characters after an ``abbr``, end its clause.

    Form (a): an optional U+201D, U+2019 or ``»`` (Space_Run allowed before ``»``),
    then the end of the Block_Text. Form (b), only checked when ``next_form``: a
    Space_Run, an optional U+201C, U+2018 or ``«`` (Space_Run allowed after ``«``),
    then an uppercase letter. A Protected_Element sentinel matches neither form
    (Req 9.3, 9.6). Matching starts at ``pos`` without slicing (the patterns use no
    anchor or lookbehind, so the result is that of matching ``text[pos:]``).
    """
    if _EOC_END.fullmatch(text, pos):
        return True
    if not next_form:
        return False
    m = _EOC_NEXT.match(text, pos)
    return m is not None and m.end() < len(text) and _is_upper(text[m.end()])


def _tail_starts(block: Block) -> dict[LxmlElement, int]:
    """Map each element owning a tail node of ``block`` to its Block_Text offset."""
    return {
        element: start
        for (element, kind), (start, _end) in zip(block.nodes, block.spans, strict=True)
        if kind == "tail"
    }


def _complete_abbr(abbr: LxmlElement, block_text: str, pos: int) -> bool:
    """Add the Req 9.1 to 9.3 tokens to one ``abbr`` whose guards hold.

    ``block_text[pos:]`` are the characters of the Block_Text after the ``abbr``
    (empty when it has no tail node: no Block_Text, or the ``abbr`` is its root).

    Returns:
        True if an attribute changed.
    """
    text = "".join(abbr.itertext())
    changed = False
    tokens = _tokens(abbr)
    initialism = text in {"AD", "BC"} or (
        len(text) % 2 == 0
        and text != ""
        and all(_is_upper(c) for c in text[::2])
        and set(text[1::2]) == {"."}
    )
    if (
        initialism
        and text != "M."
        and "se:compass" not in tokens
        and not any(token.startswith("z3998:") for token in tokens)
    ):
        changed |= _add_token(abbr, EPUB_TYPE, "z3998:initialism")
        tokens = _tokens(abbr)
    if len(text) >= 2 and all(_is_upper(c) for c in text) and not tokens & _NOT_ACRONYM:
        changed |= _add_token(abbr, EPUB_TYPE, "z3998:acronym")
    next_form = "z3998:name-title" not in _tokens(abbr) and text not in _BEFORE_NUMBER
    if text.endswith(".") and _ends_clause(block_text, pos, next_form):
        changed |= _add_token(abbr, "class", "eoc")
    return changed


def _abbr_semantics(body: LxmlElement, inherited: str | None) -> bool:
    """Complete every eligible ``abbr`` of the ``body`` (Req 9).

    An ``abbr`` qualifies when no element from the ``body`` down to it is a
    Protected_Element and its Element_Language has a Rule_Set. Its Block_Text is
    rooted, as in ``walk_blocks``, at the first Mixed_Content_Element of that chain;
    each Block_Text is collected once. Only attributes change, so collected
    Block_Texts stay valid. Being additive and guarded, the pass is idempotent.

    Returns:
        True if any attribute changed.
    """
    # Per collected root: its Block_Text and the offset of each tail owner.
    blocks: dict[LxmlElement, tuple[str, dict[LxmlElement, int]]] = {}
    changed = False
    for abbr in body.iter("{*}abbr"):
        chain = [abbr]
        while chain[-1] is not body:
            parent = chain[-1].getparent()
            if parent is None:
                raise ValueError("Abbreviation is not inside the body")
            chain.append(parent)
        chain.reverse()
        if any(is_protected(element) for element in chain):
            continue
        langs: list[str | None] = []
        lang = inherited
        for element in chain:
            lang = language(element, lang)
            langs.append(lang)
        if rule_key(lang) is None:
            continue
        index = next((i for i, e in enumerate(chain) if is_mixed(e)), None)
        block_text, pos = "", 0
        if index is not None:
            root = chain[index]
            if root not in blocks:
                block = collect_block(root, langs[index])
                blocks[root] = (block.text.text, _tail_starts(block))
            text, tails = blocks[root]
            if abbr in tails:
                block_text, pos = text, tails[abbr]
        changed |= _complete_abbr(abbr, block_text, pos)
    return changed


def semanticate_tree(tree: LxmlElementTree, *, path: Path) -> bool:
    """Add semantic markup to a parsed XHTML document in place.

    Only the ``body`` is walked, so the ``head`` is never touched (Req 3.3).

    Args:
        tree: The parsed document.
        path: The file, for messages.

    Returns:
        True if the tree changed; False also when the root has no language
        (Req 2.5) or there is no XHTML ``body`` (Req 2.7), after a warning.

    Raises:
        SemanticateError: The prefix ``epub`` is bound to a non-OPS namespace
            (Req 3.10).
    """
    root = tree.getroot()
    if root_language(root, path, ns=NS) is None:
        return False
    body = _body(root)
    if body is None:
        logger.warning(_("warning.no-body").format(path=path))
        return False
    _check_epub_prefix(root, body, path)
    inherited = None
    for ancestor in reversed(list(body.iterancestors())):
        inherited = language(ancestor, inherited)
    changed = walk_blocks(body, inherited, _semanticate_block, skip=_skip)
    changed |= _abbr_semantics(body, inherited)
    if changed:
        fix_epub_namespace(tree)
    return changed


def semanticate_file(tree: LxmlElementTree, path: Path) -> bool:
    """Semanticate one parsed file in place; an Ignored_File is left unchanged.

    Returns:
        Whether the tree changed.

    Raises:
        SemanticateError: The ``epub`` prefix is bound to another namespace.
    """
    if is_ignored(tree):
        _command_logger.debug(_("debug.skip-ignored").format(path=path))
        return False
    return semanticate_tree(tree, path=path)
