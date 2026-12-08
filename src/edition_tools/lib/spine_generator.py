# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Spine generator for the ``build-spine`` command.

Adapted from ``generate_spine`` in Standard Ebooks tools (``se/se_epub.py``,
https://github.com/standardebooks/tools): the files are classified as front,
body or back matter, the fixed kinds are placed in a fixed order, and body
matter follows the ``data-parent`` hierarchy.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib.cleaner import parse_markup
from edition_tools.lib.errors import BuildError
from edition_tools.lib.files import read_text
from edition_tools.lib.natural_order import natural_key
from edition_tools.lib.opf_project import content_files, load_project, replace_or_insert
from edition_tools.lib.xhtml import OPF_NAMESPACE, XHTML_NAMESPACE, epub_types

logger = logging.getLogger(__name__)
t = I18n("build-spine", None)
_ = t.gettranslation

NS = "build-spine"
_OPF = f"{{{OPF_NAMESPACE}}}"

FRONT_KINDS = (
    "titlepage",
    "dedication",
    "preamble",
    "introduction",
    "foreword",
    "preface",
    "epigraph",
    "z3998:dramatis-personae",
)
"""Front matter kinds placed first, in this order (Req 8.4)."""

BACK_KINDS = ("afterword", "appendix", "glossary", "endnotes", "loi")
"""Back matter kinds placed first, in this order (Req 8.6)."""

BACK_LAST_KINDS = ("imprint", "colophon", "copyright-page")
"""Back matter kinds placed last, in this order (Req 8.6)."""

Matter = Literal["front", "back", "body"]


@dataclass(frozen=True)
class SpineFile:
    """Classification data of one candidate file, from a single tree scan."""

    path: Path
    matter: Matter
    kinds: frozenset[str]
    element_id: str | None
    parent_id: str | None

    @property
    def name(self) -> str:
        """The file name, used as ``idref``."""
        return self.path.name


def _tokens(element: LxmlElement) -> set[str]:
    """Return the Epub_Type tokens of an element."""
    return set(epub_types(element))


def scan(path: Path, tree: LxmlElementTree) -> SpineFile | None:
    """Classify a file; return None when it is a ToC file (Req 8.1, 8.2, 9.1)."""
    root = tree.getroot()
    body = root.find(f"{{{XHTML_NAMESPACE}}}body")
    if body is None:
        return SpineFile(path, "body", frozenset(), None, None)
    if any("toc" in _tokens(nav) for nav in body.iter(f"{{{XHTML_NAMESPACE}}}nav")):
        return None
    kinds: set[str] = set()
    for tag in ("section", "article"):
        for element in body.iter(f"{{{XHTML_NAMESPACE}}}{tag}"):
            kinds |= _tokens(element)
    tokens = set[str]().union(*(_tokens(child) for child in root))
    matter: Matter = (
        "front"
        if "frontmatter" in tokens
        else "back"
        if "backmatter" in tokens
        else "body"
    )
    first = next((child for child in body if isinstance(child.tag, str)), None)
    element_id = first.get("id") if first is not None else None
    parent_id = first.get("data-parent") if first is not None else None
    if element_id is None or parent_id is None:
        element_id = parent_id = None
    return SpineFile(path, matter, frozenset(kinds), element_id, parent_id)


def chain(
    parents: Mapping[str, str | None], names: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Return the root-to-self ``/``-joined id path of every id (Req 9.1).

    A chain ends at a parent value that is not itself a key (Req 9.4).

    Args:
        parents: Maps each id to its ``data-parent`` value, or None.
        names: Optional id to file name map, used in the error message.

    Returns:
        The id path of each key of ``parents``.

    Raises:
        BuildError: A chain revisits an id already on it (Req 9.3).
    """
    paths: dict[str, str] = {}
    for start, current in parents.items():
        path = [start]
        while current is not None:
            if current in path:
                name = (names or {}).get(start, start)
                raise BuildError(
                    _("error.data-parent-cycle").format(path=name, id=current)
                )
            path.append(current)
            current = parents.get(current)
        paths[start] = "/".join(reversed(path))
    return paths


def _name_key(file: SpineFile) -> tuple[tuple[tuple[int, int, str], ...], str]:
    """Natural_Order of the file name, with the raw name as a tie-break."""
    return natural_key(file.name), file.name


def _take(pool: list[SpineFile], kind: str) -> list[SpineFile]:
    """Remove from ``pool`` and return the files of ``kind`` (Req 8.3)."""
    selected = sorted((f for f in pool if kind in f.kinds), key=_name_key)
    for file in selected:
        pool.remove(file)
    return selected


def _order_matter(
    pool: list[SpineFile], first: tuple[str, ...], last: tuple[str, ...]
) -> list[SpineFile]:
    """Order front or back matter: ``first`` kinds, the rest, then ``last`` kinds."""
    head = [f for kind in first for f in _take(pool, kind)]
    tail = [f for kind in last for f in _take(pool, kind)]
    return head + sorted(pool, key=_name_key) + tail


def _order_body(pool: list[SpineFile]) -> list[SpineFile]:
    """Order body matter: ``prologue`` first, then by Sort_Key (Req 8.5, 9.1, 9.2)."""
    parents = {f.element_id: f.parent_id for f in pool if f.element_id and f.parent_id}
    names = {f.element_id: f.name for f in pool if f.element_id}
    paths = chain(parents, names)

    def sort_key(file: SpineFile) -> tuple[tuple[tuple[int, int, str], ...], str]:
        key = paths.get(file.element_id, file.name) if file.element_id else file.name
        return natural_key(key), file.name

    prologue = _take(pool, "prologue")
    return sorted(prologue, key=sort_key) + sorted(pool, key=sort_key)


def generate_spine(files: list[tuple[Path, LxmlElementTree]]) -> LxmlElement:
    """Build the ``spine`` element (Requirements 8 and 9).

    Args:
        files: Each candidate ``.xhtml`` Content_File and its parsed tree.

    Returns:
        A new ``spine`` element with one ``itemref`` per file, without ``linear``.

    Raises:
        BuildError: Two files share a file name (Req 8.9), or a ``data-parent``
            chain cycles (Req 9.3).
    """
    seen: dict[str, Path] = {}
    for path, _tree in files:
        if path.name in seen:
            raise BuildError(
                _("error.duplicate-file").format(
                    name=path.name, path1=seen[path.name], path2=path
                )
            )
        seen[path.name] = path
    scanned = [s for path, tree in files if (s := scan(path, tree)) is not None]
    groups: dict[str, list[SpineFile]] = {"front": [], "back": [], "body": []}
    for file in scanned:
        groups[file.matter].append(file)
    ordered = (
        _order_matter(groups["front"], FRONT_KINDS, ("halftitlepage",))
        + _order_body(groups["body"])
        + _order_matter(groups["back"], BACK_KINDS, BACK_LAST_KINDS)
    )
    spine = etree.Element(f"{{{OPF_NAMESPACE}}}spine", nsmap={None: OPF_NAMESPACE})
    for file in ordered:
        itemref = etree.SubElement(spine, f"{{{OPF_NAMESPACE}}}itemref")
        itemref.set("idref", file.name)
        # Whitespace between children keeps the formatter from treating the
        # spine as mixed content (one line).
        itemref.tail = "\n"
    return spine


def splice_spine(package: LxmlElement, spine: LxmlElement) -> None:
    """Put the generated spine into the package, keeping existing attributes.

    The new ``spine`` takes the attributes of the first replaced ``spine``, and
    each new ``itemref`` the non-``idref`` attributes of an existing ``itemref``
    with the same ``idref`` (Req 9.5).
    """
    old = package.find(f"{_OPF}spine")
    if old is not None:
        for name, value in old.attrib.items():
            spine.set(name, value)
        previous: dict[str | None, LxmlElement] = {}
        for itemref in package.iterfind(f"{_OPF}spine/{_OPF}itemref"):
            previous.setdefault(itemref.get("idref"), itemref)
        for itemref in spine:
            existing = previous.get(itemref.get("idref"))
            if existing is not None:
                for name, value in existing.attrib.items():
                    if name != "idref":
                        itemref.set(name, value)
    replace_or_insert(package, "spine", spine, after=("manifest", "metadata"))


def build_project(
    directory: Path, *, fragment: bool = False
) -> tuple[Path, LxmlElementTree]:
    """Generate a spine fragment or splice it into the package tree."""
    project = load_project(directory, ns=NS)
    files: list[tuple[Path, LxmlElementTree]] = []
    for path in content_files(project.content_dir, exclude=project.metadata_path):
        if path.suffix == ".xhtml":
            text, _data = read_text(path, ns=NS)
            files.append((path, parse_markup(text, path=path, ns=NS)))
    spine = generate_spine(files)
    if fragment:
        return directory, etree.ElementTree(spine)
    splice_spine(project.metadata_tree.getroot(), spine)
    return project.metadata_path, project.metadata_tree
