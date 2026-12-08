# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""XML escaping and strict parsing (lxml)."""

from xml.sax.saxutils import escape

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]


def escape_xml_text(value: str) -> str:
    """Escape ``&``, ``<``, ``>`` and ``"`` exactly once.

    Args:
        value: Raw text to escape.

    Returns:
        The escaped text.
    """
    return escape(value, {'"': "&quot;"})


def parse_xml(data: bytes) -> LxmlElement:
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
