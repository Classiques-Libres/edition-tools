# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""XML escaping, strict parsing and deterministic serialization (lxml)."""

from pathlib import Path
from xml.sax.saxutils import escape

from lxml import etree


def escape_xml_text(value: str) -> str:
    """Escape ``&``, ``<``, ``>`` and ``"`` exactly once.

    Args:
        value: Raw text to escape.

    Returns:
        The escaped text.
    """
    return escape(value, {'"': "&quot;"})


def write_xml_file(path: Path, root: etree._Element) -> None:
    """Serialize ``root`` as UTF-8 with an XML declaration, LF only, no BOM.

    Args:
        path: Destination file.
        root: Root element to serialize.
    """
    data = etree.tostring(root, xml_declaration=True, encoding="utf-8")
    data = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    if not data.endswith(b"\n"):
        data += b"\n"
    path.write_bytes(data)


def parse_xml(data: bytes) -> etree._Element:
    """Parse ``data`` strictly (no recovery, no network, no entity resolution).

    Args:
        data: XML document bytes.

    Returns:
        The root element.

    Raises:
        lxml.etree.XMLSyntaxError: If ``data`` is not well-formed.
    """
    parser = etree.XMLParser(recover=False, resolve_entities=False, no_network=True)
    return etree.fromstring(data, parser)
