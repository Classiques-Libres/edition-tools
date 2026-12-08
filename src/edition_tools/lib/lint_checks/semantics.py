# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""The semantic checks ``s-001`` to ``s-011`` of the Linter (Requirement 8).

Adapted from the semantic checks of ``se/se_epub_lint.py`` of Standard Ebooks
tools. Like Requirement 9.6 says, they run on the XHTML_Files of the spine.
"""

import copy
import logging
from collections.abc import Iterator
from pathlib import Path

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib import opf_project
from edition_tools.lib.cleaner import format_tree
from edition_tools.lib.errors import BuildError, CleanError, SemanticateError
from edition_tools.lib.language_tag import primary_subtag
from edition_tools.lib.linter import (
    Excerpt,
    LintMessage,
    LoadedProject,
    check,
)
from edition_tools.lib.semanticator import is_ignored, semanticate_tree
from edition_tools.lib.semantics import ROMAN
from edition_tools.lib.xhtml import (
    OPS_NAMESPACE,
    XHTML_NAMESPACE,
    XML_LANG,
    XML_WS,
    children,
    epub_types,
    localname,
    split_tokens,
)

_logger = logging.getLogger(__name__)
t = I18n("lint", None)
_ = t.gettranslation

_EPUB_PREFIX = f"{{{OPS_NAMESPACE}}}prefix"
_TEXT_BLOCKS = frozenset(
    {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote"}
    | {"section", "article", "div"}
)
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})

_words = str.split

EPUB_SSV = frozenset(
    _words(
        """abstract acknowledgments afterword answer answers appendix aside assessment
    assessments backmatter bibliography biblioentry bodymatter bridgehead case-study
    chapter colophon concluding-sentence conclusion contributors copyright-page cover
    covertitle credit credits dedication division endnote endnotes epigraph epilogue
    errata example figure footnote foreword frontmatter fulltitle glossary glossdef
    glossterm halftitle halftitlepage help idiom imprimatur imprint image index
    index-editor-note index-entry index-entry-list index-group index-headnotes
    index-legend index-locator index-locator-list index-locator-range index-term
    index-term-categories index-term-category index-xref-preferred index-xref-related
    introduction keyword keywords landmarks learning-objective learning-objectives
    learning-outcome learning-outcomes learning-resource learning-resources
    learning-standard learning-standards list list-item loa loi lot lov match-problem
    noteref notice other-credits pagebreak page-list panel panel-group part practice
    practices preamble preface prologue pullquote qna question referrer
    revision-history seriespage subchapter subtitle table table-cell table-row
    text-area tip title titlepage toc topic-sentence translator-note volume warning
    """
    )
)
"""Unprefixed terms of the EPUB structural semantics vocabulary (Req 8.4)."""

Z3998 = frozenset(
    _words(
        """abbreviations acknowledgements acronym actor afterword annotation appendix
    article aside assessment assessments author bcc belligerent bibliography
    biographical-note bridgehead case-study cc chapter colophon column commentary
    commentator concluding-sentence conclusion contributors copyright-page
    corrigenda cover covertitle dedication dictionary division document
    dramatis-personae drama editor editorial-note email envelope epigraph epilogue
    errata essay event example family-name fiction figure first-reference foreword
    fulltitle general-editor geographic-name given-name glossary grant-acknowledgment
    grid halftitle halftitle-page hashtag help hymn imprimatur imprint index
    initialism introduction keyword keywords landmarks letter list loa loi lot lov
    name-title nonfiction non-fiction nonresolving-citation note noteref notice
    other-credits page-list pagebreak part persona personal-name place poem
    postscript practice preamble preface prologue publisher-logo pullquote qna
    question recipient
    reference region revision-history roman row salutation scene section sender
    seriespage sic signature song speech stage-direction stanza subchapter subtitle
    table table-cell table-row term title titlepage toc topic-sentence translator
    treaty verse volume warning
    """
    )
)
"""Terms of the Z39.98-2012 structure vocabulary, without the prefix (Req 8.4)."""


def _xhtml_trees(loaded: LoadedProject) -> Iterator[tuple[Path, LxmlElementTree]]:
    """Yield the parsed XHTML_Files of the spine, once each, in spine order."""
    seen: set[Path] = set()
    for _idref, path in loaded.spine:
        if path in seen or path.suffix.lower() != ".xhtml":
            continue
        seen.add(path)
        if path in loaded.trees:
            yield path, loaded.trees[path]


def _elements(tree: LxmlElementTree) -> Iterator[LxmlElement]:
    """Yield the real elements of a tree (no comments or processing instructions)."""
    return tree.getroot().iter(etree.Element)


def _start_tag(element: LxmlElement) -> str:
    """Return the start tag of an element, for an excerpt."""
    attributes = "".join(
        f' {etree.QName(name).localname}="{value}"'
        for name, value in element.attrib.items()
    )
    return f"<{localname(element)}{attributes}>"


def _message(
    loaded: LoadedProject,
    code: str,
    path: Path,
    element: LxmlElement | None = None,
    *,
    excerpts: tuple[Excerpt, ...] = (),
    **values: str,
) -> LintMessage:
    """Build an Error message of ``code`` with its translated text."""
    return LintMessage(
        code,
        "error",
        path,
        element.sourceline if element is not None else None,
        _(code, loaded.ns).format(**values),
        excerpts,
    )


def _tag_excerpt(element: LxmlElement) -> tuple[Excerpt, ...]:
    """Return the excerpt of an element start tag."""
    return (Excerpt(_start_tag(element), element.sourceline),)


@check("s-001")
def s_001(loaded: LoadedProject) -> list[LintMessage]:
    """Report an XHTML_File with no or empty ``head/title`` (Req 8.1)."""
    found: list[LintMessage] = []
    for path, tree in _xhtml_trees(loaded):
        titles = tree.getroot().findall(
            f"{{{XHTML_NAMESPACE}}}head/{{{XHTML_NAMESPACE}}}title"
        )
        if not any(XML_WS.sub("", "".join(title.itertext())) for title in titles):
            found.append(_message(loaded, "s-001", path, tree.getroot()))
    return found


@check("s-002")
def s_002(loaded: LoadedProject) -> list[LintMessage]:
    """Report an ``img`` element with no ``alt`` attribute (Req 8.2)."""
    return [
        _message(loaded, "s-002", path, element, excerpts=_tag_excerpt(element))
        for path, tree in _xhtml_trees(loaded)
        for element in _elements(tree)
        if localname(element) == "img" and "alt" not in element.attrib
    ]


@check("s-003")
def s_003(loaded: LoadedProject) -> list[LintMessage]:
    """Report an Epub_Type that repeats a token (Req 8.3)."""
    found: list[LintMessage] = []
    for path, tree in _xhtml_trees(loaded):
        for element in _elements(tree):
            tokens = epub_types(element)
            found.extend(
                _message(loaded, "s-003", path, element, token=token)
                for token in dict.fromkeys(tokens)
                if tokens.count(token) > 1
            )
    return found


def _declared_prefixes(loaded: LoadedProject, root: LxmlElement) -> set[str]:
    """Return the prefixes declared by ``package@prefix`` and ``epub:prefix``."""
    values = [
        loaded.project.metadata_tree.getroot().get("prefix", ""),
        root.get(_EPUB_PREFIX, ""),
    ]
    return {
        word[:-1]
        for value in values
        for word in split_tokens(value)
        if word.endswith(":") and len(word) > 1
    }


@check("s-004")
def s_004(loaded: LoadedProject) -> list[LintMessage]:
    """Report an Epub_Type token outside its vocabulary or prefix (Req 8.4)."""
    found: list[LintMessage] = []
    for path, tree in _xhtml_trees(loaded):
        declared = _declared_prefixes(loaded, tree.getroot())
        for element in _elements(tree):
            for token in dict.fromkeys(epub_types(element)):
                prefix, colon, term = token.partition(":")
                if not colon:
                    valid = token in EPUB_SSV
                elif prefix == "z3998":
                    valid = term in Z3998
                else:
                    valid = prefix in declared
                if not valid:
                    found.append(_message(loaded, "s-004", path, element, token=token))
    return found


@check("s-005")
def s_005(loaded: LoadedProject) -> list[LintMessage]:
    """Report a root language that is missing or differs from the book's (Req 8.5)."""
    found: list[LintMessage] = []
    for path, tree in _xhtml_trees(loaded):
        root = tree.getroot()
        value = root.get(XML_LANG) or root.get("lang") or ""
        expected = loaded.book_language or ""
        if not value.strip() or (
            expected and primary_subtag(value.strip()).lower() != expected.lower()
        ):
            found.append(
                _message(
                    loaded,
                    "s-005",
                    path,
                    root,
                    found=value or "-",
                    expected=expected or "-",
                )
            )
    return found


@check("s-006")
def s_006(loaded: LoadedProject) -> list[LintMessage]:
    """Report a ``data-parent`` that is no ``id`` of the Content_Directory (Req 8.6)."""
    ids = {
        element.get("id")
        for path, tree in loaded.trees.items()
        if path.suffix.lower() == ".xhtml"
        for element in _elements(tree)
    }
    return [
        _message(loaded, "s-006", path, element, value=parent)
        for path, tree in _xhtml_trees(loaded)
        for element in _elements(tree)
        if (parent := element.get("data-parent")) is not None and parent not in ids
    ]


@check("s-007")
def s_007(loaded: LoadedProject) -> list[LintMessage]:
    """Report an empty block element (Req 8.7)."""
    return [
        _message(loaded, "s-007", path, element, excerpts=_tag_excerpt(element))
        for path, tree in _xhtml_trees(loaded)
        for element in _elements(tree)
        if localname(element) in _TEXT_BLOCKS
        and not children(element)
        and not XML_WS.sub("", element.text or "")
    ]


@check("s-008")
def s_008(loaded: LoadedProject) -> list[LintMessage]:
    """Report a heading with an ``id`` attribute (Req 8.8)."""
    return [
        _message(loaded, "s-008", path, element, excerpts=_tag_excerpt(element))
        for path, tree in _xhtml_trees(loaded)
        for element in _elements(tree)
        if localname(element) in _HEADINGS and "id" in element.attrib
    ]


@check("s-009")
def s_009(loaded: LoadedProject) -> list[LintMessage]:
    """Report a ``body`` with no ``section`` or ``article`` child (Req 8.9)."""
    try:
        toc = opf_project.toc_path(loaded.project, ns=loaded.ns)
    except BuildError:  # a missing nav item is another check's finding
        toc = None
    found: list[LintMessage] = []
    for path, tree in _xhtml_trees(loaded):
        body = tree.getroot().find(f"{{{XHTML_NAMESPACE}}}body")
        if path == toc or body is None:
            continue
        if not any(
            localname(child) in {"section", "article"} for child in children(body)
        ):
            found.append(_message(loaded, "s-009", path, body))
    return found


@check("s-010")
def s_010(loaded: LoadedProject) -> list[LintMessage]:
    """Report a ``z3998:roman`` text that is not a Roman_Numeral (Req 8.10)."""
    found: list[LintMessage] = []
    for path, tree in _xhtml_trees(loaded):
        for element in _elements(tree):
            if "z3998:roman" in epub_types(element):
                text = "".join(element.itertext())
                if text not in ROMAN:
                    found.append(_message(loaded, "s-010", path, element, text=text))
    return found


@check("s-011")
def s_011(loaded: LoadedProject) -> list[LintMessage]:
    """Report a file the ``semanticate`` rules would change (Req 8.11)."""
    found: list[LintMessage] = []
    for path, tree in _xhtml_trees(loaded):
        if is_ignored(tree):
            continue
        work = copy.deepcopy(tree)
        try:
            if not semanticate_tree(work, path=path):
                continue
            before = format_tree(tree, path=path, ns=loaded.ns).splitlines()
            after = format_tree(work, path=path, ns=loaded.ns).splitlines()
        except SemanticateError, CleanError:
            continue  # an unusable file is reported by another check
        number = next(
            (i for i, (a, b) in enumerate(zip(before, after, strict=False)) if a != b),
            min(len(before), len(after)),
        )
        excerpts = tuple(
            Excerpt(lines[number].strip(), number + 1)
            for lines in (before, after)
            if number < len(lines)
        )
        found.append(_message(loaded, "s-011", path, excerpts=excerpts))
    return found
