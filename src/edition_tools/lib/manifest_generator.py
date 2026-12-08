# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Manifest_Generator of the ``build-manifest`` command.

Adapted from ``se build-manifest`` of Standard Ebooks tools
(https://github.com/standardebooks/tools).
"""

import logging
from pathlib import Path
from urllib.parse import quote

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

_logger = logging.getLogger(__name__)
t = I18n("build-manifest", None)
_ = t.gettranslation

NS = "build-manifest"
PARSED_SUFFIXES = frozenset({".xhtml", ".xml"})
_MATHML_NS = "http://www.w3.org/1998/Math/MathML"
_SEARCH_KEY_MAP = "application/vnd.epub.search-key-map+xml"

# Case-sensitive suffix table (Req 6.2).
_MEDIA_TYPES = {
    ".gif": "image/gif",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".mp3": "audio/mpeg",
    ".mp4": "audio/mp4",
    ".ogg": "audio/ogg; codecs=opus",
    ".css": "text/css",
    ".ttf": "application/font-sfnt",
    ".otf": "application/vnd.ms-opentype",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".xhtml": "application/xhtml+xml",
}

# Fixed property order (Req 6.11).
_PROPERTY_ORDER = ("cover-image", "glossary", "mathml", "svg", "nav", "search-key-map")


def _xhtml_properties(tree: LxmlElementTree) -> set[str]:
    """Return the properties found by inspecting an XHTML tree (Req 6.7 to 6.10)."""
    found: set[str] = set()
    root = tree.getroot()
    if _MATHML_NS in root.nsmap.values():
        found.add("mathml")
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if etree.QName(element).namespace != XHTML_NAMESPACE:
            continue
        local = etree.QName(element).localname
        tokens = epub_types(element)
        if local == "nav" and "toc" in tokens:
            found.add("nav")
        if local == "img" and element.get("src", "").endswith(".svg"):
            found.add("svg")
        if (
            "glossary" in tokens
            and not any(
                isinstance(e.tag, str)
                and etree.QName(e).namespace == XHTML_NAMESPACE
                and etree.QName(e).localname == "nav"
                for e in element.iterancestors()
            )
            and local != "nav"
        ):
            found.add("glossary")
    return found


def _is_ncname(name: str) -> bool:
    """Tell whether a string is a valid XML NCName."""
    try:
        etree.Element(name)
    except ValueError:
        return False
    return ":" not in name


def _item_data(path: Path, tree: LxmlElementTree | None) -> tuple[str, set[str]] | None:
    """Return the media type and properties of a file, or None for no item."""
    suffix = path.suffix
    properties: set[str] = set()
    if suffix == ".xml":
        if tree is None or tree.getroot().tag != "search-key-map":
            return None
        media_type = _SEARCH_KEY_MAP
        properties |= {"glossary", "search-key-map"}
    elif suffix in _MEDIA_TYPES:
        media_type = _MEDIA_TYPES[suffix]
    else:
        return None
    if path.stem == "cover":
        properties.add("cover-image")
    if suffix == ".xhtml" and tree is not None:
        properties |= _xhtml_properties(tree)
    return media_type, properties


def generate_manifest(
    files: list[tuple[Path, LxmlElementTree | None]], content_dir: Path
) -> LxmlElement:
    """Build the ``manifest`` element from the Content_Files.

    Args:
        files: Each Content_File's path and its parsed tree (only used for
            ``.xhtml`` and ``.xml`` files; None otherwise).
        content_dir: The Content_Directory, for relative hrefs.

    Returns:
        A new ``manifest`` element in the OPF namespace.

    Raises:
        BuildError: Two files that get an item share a file name.
    """
    items: list[tuple[str, LxmlElement]] = []
    seen: dict[str, Path] = {}
    for path, tree in files:
        data = _item_data(path, tree)
        if data is None:
            continue
        media_type, properties = data
        if path.name in seen:
            raise BuildError(
                _("error.duplicate-file").format(
                    name=path.name, path1=seen[path.name], path2=path
                )
            )
        seen[path.name] = path
        if not _is_ncname(path.name):
            _logger.warning(_("warning.invalid-ncname").format(path=path))
        href = quote(path.relative_to(content_dir).as_posix(), safe="/")
        item = etree.Element(
            f"{{{OPF_NAMESPACE}}}item",
            attrib={"href": href, "id": path.name, "media-type": media_type},
        )
        ordered = [p for p in _PROPERTY_ORDER if p in properties]
        if ordered:
            item.set("properties", " ".join(ordered))
        items.append((href, item))
    manifest = etree.Element(
        f"{{{OPF_NAMESPACE}}}manifest", nsmap={None: OPF_NAMESPACE}
    )
    for _href, item in sorted(items, key=lambda pair: (natural_key(pair[0]), pair[0])):
        manifest.append(item)
    return manifest


def build_project(
    directory: Path, *, fragment: bool = False
) -> tuple[Path, LxmlElementTree]:
    """Generate a manifest fragment or splice it into the package tree."""
    project = load_project(directory, ns=NS)
    files: list[tuple[Path, LxmlElementTree | None]] = []
    for path in content_files(project.content_dir, exclude=project.metadata_path):
        tree = None
        if path.suffix in PARSED_SUFFIXES:
            text, _data = read_text(path, ns=NS)
            tree = parse_markup(text, path=path, ns=NS)
        files.append((path, tree))
    manifest = generate_manifest(files, project.content_dir)
    if fragment:
        etree.indent(manifest, space="\t")
        return directory, etree.ElementTree(manifest)
    etree.indent(manifest, space="\t", level=1)
    replace_or_insert(
        project.metadata_tree.getroot(),
        "manifest",
        manifest,
        after="metadata",
        at_start=True,
    )
    return project.metadata_path, project.metadata_tree
