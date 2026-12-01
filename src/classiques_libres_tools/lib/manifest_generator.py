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

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.errors import BuildError
from classiques_libres_tools.lib.natural_order import natural_key

logger = logging.getLogger(__name__)
t = I18n("build-manifest", None)
_ = t.gettranslation

OPF_NAMESPACE = "http://www.idpf.org/2007/opf"
_XHTML_NS = "http://www.w3.org/1999/xhtml"
_EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"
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


def _tokens(element: etree._Element) -> list[str]:
    """Return the ``epub:type`` tokens of an element."""
    return element.get(_EPUB_TYPE, "").split()


def _xhtml_properties(tree: etree._ElementTree) -> set[str]:
    """Return the properties found by inspecting an XHTML tree (Req 6.7 to 6.10)."""
    found: set[str] = set()
    root = tree.getroot()
    if _MATHML_NS in root.nsmap.values():
        found.add("mathml")
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if etree.QName(element).namespace != _XHTML_NS:
            continue
        local = etree.QName(element).localname
        tokens = _tokens(element)
        if local == "nav" and "toc" in tokens:
            found.add("nav")
        if local == "img" and element.get("src", "").endswith(".svg"):
            found.add("svg")
        if (
            "glossary" in tokens
            and not any(
                isinstance(e.tag, str)
                and etree.QName(e).namespace == _XHTML_NS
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


def _item_data(
    path: Path, tree: etree._ElementTree | None
) -> tuple[str, set[str]] | None:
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
    files: list[tuple[Path, etree._ElementTree | None]], content_dir: Path
) -> etree._Element:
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
    items: list[tuple[str, etree._Element]] = []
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
            logger.warning(_("warning.invalid-ncname").format(path=path))
        href = quote(path.relative_to(content_dir).as_posix(), safe="/")
        item = etree.Element(
            f"{{{OPF_NAMESPACE}}}item",
            href=href,
            id=path.name,
            **{"media-type": media_type},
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
