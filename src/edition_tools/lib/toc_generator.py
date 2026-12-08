# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Toc_Generator of the ``build-toc`` command: ToC items and landmarks.

Adapted from ``se/se_epub_generate_toc.py`` of Standard Ebooks tools
(https://github.com/standardebooks/tools). A first pass reads the headings of
the Spine_Files and builds one :class:`TocItem` per heading (Requirements 10 to
12); a second pass builds the :class:`Landmark` list (Requirement 13); the
nested ``ol``/``li`` writer is a separate step.
"""

import copy
import logging
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib.cleaner import parse_markup
from edition_tools.lib.errors import BuildError, CleanError
from edition_tools.lib.files import read_text
from edition_tools.lib.language_tag import primary_subtag
from edition_tools.lib.opf_project import Project, load_project, spine_files, toc_path
from edition_tools.lib.semantics import ROMAN
from edition_tools.lib.spine_generator import SpineFile, scan
from edition_tools.lib.template_strings import load_strings
from edition_tools.lib.typography.registry import subtitle_separator
from edition_tools.lib.xhtml import (
    DC_NAMESPACE,
    EPUB_TYPE,
    OPS_NAMESPACE,
    XHTML_NAMESPACE,
    XML_LANG,
    XML_WS,
    children,
    epub_types,
    fix_epub_namespace,
    localname,
    split_tokens,
    strip_noterefs,
)

logger = logging.getLogger(__name__)
t = I18n("build-toc", None)
_ = t.gettranslation

_NS = "build-toc"
NS = "build-toc"
_LI = f"{{{XHTML_NAMESPACE}}}li"
_OL = f"{{{XHTML_NAMESPACE}}}ol"
_NAV = f"{{{XHTML_NAMESPACE}}}nav"
_NSMAP = {None: XHTML_NAMESPACE, "epub": OPS_NAMESPACE}
_SECTIONS = frozenset({"section", "article"})
_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6", "hgroup"})
_KIDS = frozenset({"p", "h1", "h2", "h3", "h4", "h5", "h6"})
_DIVISIONS = frozenset({"part", "division", "volume"})


@dataclass(frozen=True)
class TocItem:
    """One ToC entry, before the nested lists are built.

    Attributes:
        level: Nesting level, 1 for top level.
        href: The link target, relative to the Toc_File, with ``#id`` if any.
        entry: The detached ``a`` element of Requirement 11.
    """

    level: int
    href: str
    entry: LxmlElement


@dataclass(frozen=True)
class EntryText:
    """What Requirement 11.1 to 11.10 found in one heading.

    Attributes:
        title: The title text (the numeral itself for a Roman numeral heading).
        subtitle: The subtitle text, or None.
        roman: The Roman numeral, or None.
        ordinal: Whether the title is an ordinal.
        lang: The language of the Toc_Item, or None.
    """

    title: str
    subtitle: str | None = None
    roman: str | None = None
    ordinal: bool = False
    lang: str | None = None


@dataclass(frozen=True)
class Landmark:
    """One landmark entry (Requirement 13).

    Attributes:
        epub_type: The ``epub:type`` value written on the ``a``: ``titlepage``,
            ``bodymatter``, or ``backmatter <type>`` (matter tokens stripped).
        href: The link target, relative to the Toc_File.
        title: The link text.
    """

    epub_type: str
    href: str
    title: str


def _text_of(element: LxmlElement) -> str:
    """Return the element text: no noteref, ``br`` as space, spaces collapsed."""
    work = copy.deepcopy(element)
    strip_noterefs(work)
    brs = [e for e in work.iter() if localname(e) == "br"]
    for br in brs:
        br.tail = " " + (br.tail or "")
    etree.strip_tags(work, *{br.tag for br in brs if isinstance(br.tag, str)})
    return XML_WS.sub(" ", str(work.xpath("string()"))).strip(" ")


def _roman_of(element: LxmlElement, path: Path) -> str:
    """Return the Roman numeral of an element (Req 11.1), checked (Req 11.2)."""
    text = _text_of(element)
    if text not in ROMAN:
        raise BuildError(_("error.invalid-roman").format(text=text, path=path))
    return text


def _has_ordinal_label(element: LxmlElement) -> bool:
    """Tell whether an element has ``se:label`` and ``z3998:ordinal`` (Req 11.6)."""
    tokens = [tok for e in element.iterdescendants() for tok in epub_types(e)]
    return "se:label" in tokens and "z3998:ordinal" in tokens


def _entry_from_children(heading: LxmlElement, path: Path) -> EntryText | None:
    """Parse the title parts out of the children of a heading or ``hgroup``.

    Returns:
        The entry text, or ``None`` if the heading yields no title.
    """
    title = subtitle = roman = lang = None
    ordinal = False
    examined = 0
    for child in children(heading):
        if localname(child) not in _KIDS:
            continue
        if title and subtitle:
            break
        examined += 1
        kid = epub_types(child)
        if not kid:
            if not title and _has_ordinal_label(child):
                title, ordinal = _text_of(child), True
        elif "subtitle" in kid or ("title" in kid and (title or roman or ordinal)):
            subtitle = _text_of(child)
            if roman or ordinal:
                lang = child.get(XML_LANG) or lang
        elif "z3998:roman" in kid:
            roman = _roman_of(child, path)
            title = title or roman
        elif "z3998:ordinal" in kid and not title:
            title, ordinal = _text_of(child), True
        elif "title" in kid:
            title = _text_of(child)
            lang = lang or child.get(XML_LANG)
    if not examined and localname(heading) != "hgroup":
        title = _text_of(heading)  # A plain heading is its own title.
    if not title:
        return None
    return EntryText(title, subtitle or None, roman, ordinal, lang)


def _entry_text(heading: LxmlElement, path: Path) -> EntryText:
    """Build the :class:`EntryText` of a heading (Req 11.1 to 11.10).

    Args:
        heading: An ``h1`` to ``h6`` or ``hgroup`` element.
        path: The file, for error messages.

    Returns:
        The parsed title, subtitle, numeral, ordinal mark and language.

    Raises:
        BuildError: Invalid Roman numeral, or an empty title.
    """
    tokens = epub_types(heading)
    entry = None
    if "z3998:roman" in tokens:
        roman = _roman_of(heading, path)
        entry = EntryText(roman, None, roman, False, None)
    elif "z3998:ordinal" in tokens:
        entry = EntryText(_text_of(heading), None, None, True, None)
    elif "title" in tokens and "fulltitle" not in tokens:
        entry = EntryText(_text_of(heading), None, None, False, None)
    else:
        entry = _entry_from_children(heading, path)
    if entry is None or not entry.title:
        raise BuildError(_("error.empty-entry").format(path=path))
    return entry


def _append_text(a: LxmlElement, text: str) -> None:
    """Append text at the end of an element's content."""
    if len(a):
        a[-1].tail = (a[-1].tail or "") + text
    else:
        a.text = (a.text or "") + text


def _add_subtitle(a: LxmlElement, glue: str, entry: EntryText) -> None:
    """Append the separator and the subtitle, in a language span if any (11.12)."""
    _append_text(a, glue)
    if entry.lang:
        span = etree.SubElement(a, f"{{{XHTML_NAMESPACE}}}span")
        span.set(XML_LANG, entry.lang)
        span.text = entry.subtitle
    else:
        _append_text(a, entry.subtitle or "")


def _render(
    entry: EntryText, sep: str, *, expanded: bool, epigraph: re.Pattern[str] | None
) -> LxmlElement:
    """Write the ``a`` element of a Toc_Item (Req 11.11, 11.12, 11.16).

    Args:
        entry: The parsed entry text.
        sep: The Subtitle_Separator of the Book_Language.
        expanded: Whether a subtitle is written for a non-Roman title (hidden
            heading, ordinal, or part/division/volume ancestor).
        epigraph: Pattern of the epigraph entry text, or None.
    """
    a = etree.Element(f"{{{XHTML_NAMESPACE}}}a", nsmap=_NSMAP)
    if entry.roman and not entry.subtitle:
        a.set(EPUB_TYPE, "z3998:roman")
        a.text = entry.roman
        return a
    if entry.roman:
        span = etree.SubElement(a, f"{{{XHTML_NAMESPACE}}}span")
        span.set(EPUB_TYPE, "z3998:roman")
        span.text = entry.roman
        _add_subtitle(a, sep, entry)
        return a
    if entry.subtitle and expanded:
        punctuated = unicodedata.category(entry.title[-1]).startswith("P")
        a.text = entry.title
        # ponytail: a title ending in punctuation gets a plain space instead of
        # the separator, so the subtitle never touches the punctuation.
        _add_subtitle(a, " " if punctuated else sep, entry)
        return a
    match = epigraph.fullmatch(entry.title) if epigraph else None
    if match:
        word, numeral = entry.title.rsplit(" ", 1)
        a.text = word + " "
        span = etree.SubElement(a, f"{{{XHTML_NAMESPACE}}}span")
        span.set(EPUB_TYPE, "z3998:roman")
        span.text = numeral
    else:
        a.text = entry.title
    if entry.lang:
        a.set(XML_LANG, entry.lang)
    return a


def _read(path: Path) -> LxmlElementTree:
    """Read and parse a file, raising :class:`BuildError` naming it (Req 10.10)."""
    try:
        text, _data = read_text(path, ns=_NS)
        return parse_markup(text, path=path, ns=_NS)
    except CleanError as error:
        raise BuildError(str(error)) from error


def load_spine(project: Project) -> list[tuple[Path, LxmlElementTree]]:
    """Read the Spine_Files in spine order, without the Toc_File (Req 10.1, 10.10).

    Args:
        project: The loaded project.

    Returns:
        ``(resolved path, parsed tree)`` for each Spine_File.

    Raises:
        BuildError: No ``spine``, an unknown ``idref``, no ``nav`` item, a missing
            file, or a file that is not valid UTF-8 or not well-formed.
    """
    files = spine_files(project, ns=_NS)
    toc = toc_path(project, ns=_NS)
    result: list[tuple[Path, LxmlElementTree]] = []
    for _idref, path in files:
        if path == toc:
            continue
        if not path.is_file():
            raise BuildError(_("error.spine-file-missing").format(path=path))
        result.append((path, _read(path)))
    return result


def book_language(project: Project) -> str:
    """Return the primary subtag of the first non-empty ``dc:language`` (Req 10.3)."""
    for element in project.metadata_tree.getroot().iter(f"{{{DC_NAMESPACE}}}language"):
        if text := (element.text or "").strip():
            return primary_subtag(text)
    raise BuildError(_("error.no-language").format(path=project.metadata_path))


def _check_toc_file(path: Path) -> None:
    """Check that the Toc_File is readable and has two ``nav`` (Req 10.2)."""
    try:
        text, _data = read_text(path, ns=_NS)
        tree = parse_markup(text, path=path, ns=_NS)
    except CleanError as error:
        raise BuildError(
            _("error.toc-file-missing").format(path=path, reason=error)
        ) from error
    body = _body(tree.getroot())
    if body is None or sum(localname(e) == "nav" for e in body.iter()) < 2:
        raise BuildError(
            _("error.toc-file-missing").format(
                path=path, reason=_("error.toc-too-few-nav")
            )
        )


def _body(root: LxmlElement) -> LxmlElement | None:
    """Return the ``body`` child of the root, or None."""
    return next((c for c in children(root) if localname(c) == "body"), None)


def _ancestor_sections(element: LxmlElement) -> list[LxmlElement]:
    """Return the section and article ancestors, nearest first."""
    return [a for a in element.iterancestors() if localname(a) in _SECTIONS]


def _fallback_anchor(body: LxmlElement) -> LxmlElement | None:
    """Return the first ``p``, ``header`` or ``img`` of the body (Req 10.5, 10.6)."""
    return next(
        (e for e in body.iter() if localname(e) in {"p", "header", "img"}), None
    )


def _title_text(root: LxmlElement) -> str:
    """Return the text of the Title_Element, or "" (Req 10.7)."""
    head = next((c for c in children(root) if localname(c) == "head"), None)
    if head is None:
        return ""
    title = next((c for c in children(head) if localname(c) == "title"), None)
    return _text_of(title) if title is not None else ""


def _headings(body: LxmlElement) -> list[LxmlElement]:
    """Return the headings that are not under an ``hgroup`` (Req 10.4)."""
    return [
        h
        for h in body.iter()
        if localname(h) in _HEADINGS
        and not any(localname(a) == "hgroup" for a in h.iterancestors())
    ]


def _has_half_title(body: LxmlElement) -> bool:
    """Tell whether a ``halftitlepage`` section is under ``frontmatter``."""
    return any(
        "halftitlepage" in epub_types(s)
        and any("frontmatter" in epub_types(a) for a in s.iterancestors())
        for s in body.iter()
        if localname(s) in _SECTIONS
    )


def _relative_href(path: Path, toc_dir: Path) -> str:
    """Return the percent-encoded path relative to the Toc_File directory (Req 10.8)."""
    return quote(Path(os.path.relpath(path, toc_dir)).as_posix(), safe="/")


_MATTER = frozenset({"frontmatter", "bodymatter", "backmatter"})
_BACK_KINDS = frozenset({"loi", "endnotes", "bibliography", "glossary", "index"})


def _landmarks(
    project: Project,
    files: list[tuple[Path, LxmlElement, LxmlElement, SpineFile | None]],
    toc: Path,
    strings: dict[str, str],
) -> list[Landmark]:
    """Build the landmarks of the Spine_Files (Requirement 13).

    Args:
        project: The loaded project.
        files: ``(path, root, body, scan)`` of each Spine_File without the Toc_File.
        toc: The Toc_File path.
        strings: The Book_Strings table.

    Returns:
        The title page, the first body matter and the qualifying back matter
        landmarks, in spine order within each group.

    Raises:
        BuildError: A Spine_File has no ``section``, ``article`` or ``nav`` child
            of its ``body`` (Req 13.1).
    """
    work = next(
        (
            text
            for e in project.metadata_tree.getroot().iter(f"{{{DC_NAMESPACE}}}title")
            if (text := XML_WS.sub(" ", str(e.xpath("string()"))).strip())
        ),
        "",
    )
    result: list[Landmark] = []
    has_body = False
    for path, root, body, _scan_result in files:
        first = next(
            (c for c in children(body) if localname(c) in {*_SECTIONS, "nav"}), None
        )
        if first is None:
            raise BuildError(_("error.no-landmark-source").format(path=path))
        tokens = split_tokens(first.get(EPUB_TYPE) or body.get(EPUB_TYPE) or "")
        if not tokens or (len(tokens) == 1 and tokens[0] in _MATTER):
            continue
        kept = [tok for tok in tokens if tok not in _MATTER]
        href = _relative_href(path, toc.parent)
        title = _title_text(root)
        if "titlepage" in tokens:
            result.append(Landmark("titlepage", href, strings["title-titlepage"]))
        elif any("bodymatter" in epub_types(e) for e in body.iter()):
            if not has_body:
                has_body = True
                result.append(Landmark("bodymatter", href, work or title))
        elif _BACK_KINDS & set(kept):
            kind = " ".join(kept)
            result.append(
                Landmark(
                    f"backmatter {kind}", href, title or kind[:1].upper() + kind[1:]
                )
            )
    # Title page first, body matter second, back matter last, each in spine order.
    rank = {"titlepage": 0, "bodymatter": 1}
    return sorted(result, key=lambda m: rank.get(m.epub_type, 2))


def _collect_files(
    spine: list[tuple[Path, LxmlElementTree]], toc: Path
) -> list[tuple[Path, LxmlElement, LxmlElement, SpineFile | None]]:
    """Return ``(path, root, body, scan)`` of each Spine_File but the Toc_File.

    Raises:
        BuildError: A Spine_File has no ``body``.
    """
    files: list[tuple[Path, LxmlElement, LxmlElement, SpineFile | None]] = []
    for path, tree in spine:
        if path == toc:
            continue
        root = tree.getroot()
        body = _body(root)
        if body is None:
            raise BuildError(_("error.no-body").format(path=path))
        files.append((path, root, body, scan(path, tree)))
    return files


def _sources(
    path: Path, root: LxmlElement, body: LxmlElement
) -> list[tuple[LxmlElement, EntryText, LxmlElement | None]]:
    """Return ``(anchor, entry text, heading or None)`` for each ToC entry of a file.

    Raises:
        BuildError: No heading and no fallback anchor, or an empty ``title``.
    """
    heads = _headings(body)
    if heads:
        return [(h, _entry_text(h, path), h) for h in heads]
    anchor = _fallback_anchor(body)
    if anchor is None:
        raise BuildError(_("error.no-heading-source").format(path=path))
    text = _title_text(root)
    if not text:
        raise BuildError(_("error.empty-title-element").format(path=path))
    return [(anchor, EntryText(text), None)]


def _level(anchor: LxmlElement, depth: int, levels: dict[str, int]) -> int:
    """Return the ToC level of an anchor (``data-parent`` offsets its depth)."""
    base = max(depth, 1)
    parent = next(
        (
            e.get("data-parent")
            for e in (anchor, *anchor.iterancestors())
            if e.get("data-parent") is not None
        ),
        None,
    )
    return levels[parent] + base if parent in levels else base


def generate_toc(
    project: Project,
    spine: list[tuple[Path, LxmlElementTree]],
    strings: dict[str, str],
) -> tuple[list[TocItem], list[Landmark]]:
    """Build the ToC items and landmarks of the Spine_Files (Req 10 to 13).

    Args:
        project: The loaded project.
        spine: ``(resolved path, parsed tree)`` of the Spine_Files in spine order,
            as returned by :func:`load_spine`; the Toc_File is ignored if present.
        strings: The Book_Strings table, English fallback already applied.

    Returns:
        The items in spine order, then document order, and the landmarks in
        spine order (title page, first body matter, back matter).

    Raises:
        BuildError: Any guard of Req 10.2, 10.3, 10.5 to 10.7, 10.9, 11.2, 11.10.
    """
    lang = book_language(project)
    toc = toc_path(project, ns=_NS)
    _check_toc_file(toc)
    sep = subtitle_separator(lang)
    word = strings.get("toc-epigraph")
    epigraph = re.compile(rf"{re.escape(word)} [IVX]+") if word else None

    files = _collect_files(spine, toc)

    scans: list[SpineFile] = [f[3] for f in files if f[3] is not None]
    body_files = {s.path for s in scans if s.matter == "body"}
    single_body = len(body_files) == 1
    headed = {path: bool(_headings(body)) for path, _r, body, _s in files}
    sole_body_headless = single_body and not headed[next(iter(body_files))]

    items: list[TocItem] = []
    levels: dict[str, int] = {}
    boost = 0
    for path, root, body, spine_file in files:
        matter = spine_file.matter if spine_file else "body"
        kinds: frozenset[str] = spine_file.kinds if spine_file else frozenset()
        for index, (anchor, entry, heading) in enumerate(_sources(path, root, body)):
            if "titlepage" in kinds:
                entry = EntryText(strings["title-titlepage"])
            elif sole_body_headless and "halftitlepage" in kinds:
                entry = EntryText(strings["toc-halftitlepage"])
            sections = _ancestor_sections(anchor)
            own_id = next((s.get("id") for s in sections if s.get("id")), None)
            level = _level(anchor, len(sections), levels)
            if own_id:
                levels.setdefault(own_id, level)
            outer = sections[-1] if sections else body
            expanded = heading is not None and (
                heading.get("hidden") is not None
                or entry.ordinal
                or bool(_DIVISIONS & set(epub_types(outer)))
            )
            href = _relative_href(path, toc.parent)
            if own_id and (index > 0 or single_body):
                href += f"#{own_id}"
            items.append(
                TocItem(
                    level + (boost if matter != "back" else 0),
                    href,
                    _render(entry, sep, expanded=expanded, epigraph=epigraph),
                )
            )
        if matter == "front" and _has_half_title(body):
            boost = 1
    return items, _landmarks(project, files, toc, strings)


def _toc_list(items: list[TocItem]) -> LxmlElement:
    """Build the nested ``ol``/``li`` list of the ToC items (Req 12.4, 12.5, 12.6).

    An item whose level is deeper than the open lists opens nested ``ol`` in the
    last ``li``; a shallower one closes lists, never more than were opened.
    """
    if not items:
        raise BuildError(_("error.no-toc-items"))
    root = etree.Element(_OL)
    stack = [root]
    for item in items:
        level = max(item.level, 1)
        while len(stack) < level:
            parent = (
                stack[-1][-1] if len(stack[-1]) else etree.SubElement(stack[-1], _LI)
            )
            stack.append(etree.SubElement(parent, _OL))
        del stack[level:]
        item.entry.set("href", item.href)
        etree.SubElement(stack[-1], _LI).append(item.entry)
    return root


def _indent(ol: LxmlElement, depth: int) -> None:
    """Indent a list with tabs, ``depth`` being the tabs before its ``ol``."""
    pad = "\n" + "\t" * (depth + 1)
    ol.text = pad
    for li in ol:
        li.tail = pad
        nested = li.find(_OL)
        if nested is not None:
            li.text = pad + "\t"
            nested.tail = pad
            if len(li) > 1:
                li[0].tail = pad + "\t"
            _indent(nested, depth + 2)
    if len(ol):
        ol[-1].tail = "\n" + "\t" * depth


def _landmark_list(landmarks: list[Landmark]) -> LxmlElement:
    """Build the flat landmarks ``ol`` (Req 13.7); ``epub_type`` is final."""
    root = etree.Element(_OL)
    for landmark in landmarks:
        a = etree.SubElement(etree.SubElement(root, _LI), f"{{{XHTML_NAMESPACE}}}a")
        a.set("href", landmark.href)
        a.set(EPUB_TYPE, landmark.epub_type)
        a.text = landmark.title
    return root


def _replace_ol(nav: LxmlElement, new: LxmlElement) -> None:
    """Replace the ``ol`` children of a ``nav`` by ``new``, in place of the first."""
    old = [c for c in nav if c.tag == _OL]
    _indent(new, len(list(nav.iterancestors())) + 1)
    if old:
        old[0].addprevious(new)
        new.tail = old[0].tail
        for child in old:
            nav.remove(child)
    else:
        nav.append(new)


def build_project(directory: Path) -> tuple[Path, LxmlElementTree]:
    """Generate the ToC and landmarks of one project into its Toc_File tree."""
    project = load_project(directory, ns=NS)
    spine = load_spine(project)
    strings = load_strings(book_language(project))
    items, landmarks = generate_toc(project, spine, strings)
    toc_list = _toc_list(items)
    landmark_list = _landmark_list(landmarks)
    path = toc_path(project, ns=NS)
    try:
        text, _data = read_text(path, ns=NS)
        tree = parse_markup(text, path=path, ns=NS)
    except CleanError as error:
        raise BuildError(str(error)) from error
    navs = [e for e in tree.getroot().iter(_NAV)][:2]
    _replace_ol(navs[0], toc_list)
    _replace_ol(navs[1], landmark_list)
    fix_epub_namespace(tree)
    return path, tree
