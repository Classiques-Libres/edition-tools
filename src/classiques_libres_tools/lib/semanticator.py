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

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import is_mixed
from classiques_libres_tools.lib.errors import SemanticateError
from classiques_libres_tools.lib.semantics import Edit, Piece
from classiques_libres_tools.lib.semantics.registry import rule_key, rule_set
from classiques_libres_tools.lib.typographer import (
    Block,
    collect_block,
    is_protected,
    language,
    localname,
    root_language,
)
from classiques_libres_tools.lib.typography.french import SR
from classiques_libres_tools.lib.typography.tracked import TrackedText

logger = logging.getLogger(__name__)
t = I18n("semanticate", None)
_ = t.gettranslation

NS = "semanticate"

OPS_NAMESPACE = "http://www.idpf.org/2007/ops"
EPUB_TYPE = f"{{{OPS_NAMESPACE}}}type"
XHTML_NAMESPACE = "http://www.w3.org/1999/xhtml"
_BODY = f"{{{XHTML_NAMESPACE}}}body"

IGNORED_TYPES = frozenset({"imprint", "copyright-page", "toc", "loi"})
"""Epub_Type tokens of an Ignored_File, compared case-sensitively (Req 2.3)."""

_XML_WHITESPACE_RUN = re.compile(r"[ \t\r\n]+")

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


def _tokens(element: etree._Element) -> set[str]:
    """Return the Epub_Type tokens of an element (split on XML_Whitespace)."""
    return set(_XML_WHITESPACE_RUN.split(element.get(EPUB_TYPE, ""))) - {""}


def _body(root: etree._Element) -> etree._Element | None:
    """Return the first ``body`` element in the XHTML namespace, or None."""
    return next(root.iter(_BODY), None)


def is_ignored(tree: etree._ElementTree) -> bool:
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


def _is_semantic(element: etree._Element) -> bool:
    """Tell whether an element is a Semantic_Element root (``abbr`` or roman)."""
    return localname(element) == "abbr" or "z3998:roman" in _tokens(element)


def _check_epub_prefix(root: etree._Element, body: etree._Element, path: Path) -> None:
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
        first = next(i for i, m in enumerate(text.meta) if m.owner == owner)
        value = "".join(
            c for c, m in zip(text.text, text.meta, strict=True) if m.owner == owner
        )
        # Sequence of plain strings and element Pieces, adjacent plain merged.
        sequence: list[str | Piece] = [""]
        pos = 0
        for edit in sorted(node_edits, key=lambda e: e.start):
            sequence[-1] += value[pos : edit.start - first]
            for piece in edit.pieces:
                if piece.tag is None:
                    sequence[-1] += piece.text
                else:
                    sequence += [piece, ""]
            pos = edit.end - first
        sequence[-1] += value[pos:]
        element, kind = block.nodes[owner]
        setattr(element, kind, sequence[0] or None)
        if kind == "text":
            parent, index = element, 0
        else:
            parent, index = element.getparent(), element.getparent().index(element) + 1
        for piece, tail in zip(sequence[1::2], sequence[2::2], strict=True):
            new = parent.makeelement(etree.QName(namespace, piece.tag).text)
            if piece.epub_type:
                new.set(EPUB_TYPE, " ".join(piece.epub_type))
            if piece.xml_lang is not None:
                new.set("{http://www.w3.org/XML/1998/namespace}lang", piece.xml_lang)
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


def _walk(element: etree._Element, inherited: str | None) -> bool:
    """Find the Block_Text roots below ``element`` and process them.

    Protected_Elements and Semantic_Elements are skipped with their descendants
    (Req 3.3, 3.4); comments and processing instructions are ignored.

    Returns:
        True if any node changed.
    """
    if is_protected(element) or _is_semantic(element):
        return False
    lang = language(element, inherited)
    if is_mixed(element):
        block = collect_block(element, lang)
        # Contract of lib/semantics: ordinal_sup_follows reads text.nodes.
        block.text.nodes = block.nodes
        return _process_block(block, _mark_semantic(block))
    changed = False
    for child in element.iterchildren(etree.Element):
        changed |= _walk(child, lang)
    return changed


def _is_upper(char: str) -> bool:
    """Tell whether a character is an uppercase letter (Unicode category Lu)."""
    return unicodedata.category(char) == "Lu"


def _add_token(element: etree._Element, name: str, token: str) -> bool:
    """Append ``token`` to the attribute ``name`` unless it is already there.

    The existing value is kept as is and the token is appended after one U+0020;
    an absent, empty or XML_Whitespace-only value becomes the token (Req 9.3, 9.4).

    Returns:
        True if the attribute changed.
    """
    value = element.get(name, "")
    if token in _XML_WHITESPACE_RUN.split(value):
        return False
    element.set(name, f"{value} {token}" if value.strip(" \t\r\n") else token)
    return True


def _ends_clause(after: str, next_form: bool) -> bool:
    """Tell whether the characters after an ``abbr`` end its clause (Req 9.3).

    Form (a): an optional U+201D, U+2019 or ``»`` (Space_Run allowed before ``»``),
    then the end of the Block_Text. Form (b), only checked when ``next_form``: a
    Space_Run, an optional U+201C, U+2018 or ``«`` (Space_Run allowed after ``«``),
    then an uppercase letter. A Protected_Element sentinel matches neither form
    (Req 9.6).
    """
    if _EOC_END.fullmatch(after):
        return True
    if not next_form:
        return False
    m = _EOC_NEXT.match(after)
    return m is not None and m.end() < len(after) and _is_upper(after[m.end()])


def _after(block: Block | None, abbr: etree._Element) -> str:
    """Return the characters of the Block_Text after ``abbr`` ("" if none).

    The offset of the ``abbr`` tail node is the length of every earlier node plus
    the sentinels (one before the tail of each Protected_Element or ``br``) up to
    and including that node, as laid out by ``collect_block``.
    """
    if block is None or (abbr, "tail") not in block.nodes:
        return ""
    k = block.nodes.index((abbr, "tail"))
    offset = (
        sum(
            len(unicodedata.normalize("NFC", value or ""))
            for value in block.originals[:k]
        )
        + sum(
            kind == "tail"
            and isinstance(element.tag, str)  # comments and PIs have no sentinel
            and (is_protected(element) or localname(element) == "br")
            for element, kind in block.nodes[: k + 1]
        )
    )
    return block.text.text[offset:]


def _complete_abbr(abbr: etree._Element, block: Block | None) -> bool:
    """Add the Req 9.1 to 9.3 tokens to one ``abbr`` whose guards hold.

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
    if text.endswith(".") and _ends_clause(_after(block, abbr), next_form):
        changed |= _add_token(abbr, "class", "eoc")
    return changed


def _abbr_semantics(body: etree._Element, inherited: str | None) -> bool:
    """Complete every eligible ``abbr`` of the ``body`` (Req 9).

    An ``abbr`` qualifies when no element from the ``body`` down to it is a
    Protected_Element and its Element_Language has a Rule_Set. Its Block_Text is
    rooted, as in :func:`_walk`, at the first Mixed_Content_Element of that chain;
    each Block_Text is collected once. Only attributes change, so collected
    Block_Texts stay valid. Being additive and guarded, the pass is idempotent.

    Returns:
        True if any attribute changed.
    """
    blocks: dict[etree._Element, Block] = {}
    changed = False
    for abbr in body.iter("{*}abbr"):
        chain = [abbr]
        while chain[-1] is not body:
            chain.append(chain[-1].getparent())
        chain.reverse()
        if any(is_protected(element) for element in chain):
            continue
        langs = []
        lang = inherited
        for element in chain:
            lang = language(element, lang)
            langs.append(lang)
        if rule_key(lang) is None:
            continue
        index = next((i for i, e in enumerate(chain) if is_mixed(e)), None)
        block = None
        if index is not None:
            root = chain[index]
            if root not in blocks:
                blocks[root] = collect_block(root, langs[index])
            block = blocks[root]
        changed |= _complete_abbr(abbr, block)
    return changed


def _fix_epub_namespace(tree: etree._ElementTree) -> None:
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


def semanticate_tree(tree: etree._ElementTree, *, path: Path) -> bool:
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
    changed = _walk(body, inherited)
    changed |= _abbr_semantics(body, inherited)
    if changed:
        _fix_epub_namespace(tree)
    return changed
