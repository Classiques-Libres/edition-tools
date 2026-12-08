# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Canonical formatting of XHTML, SVG, OPF and CSS files for the ``clean`` command.

Adapted from ``se clean`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/clean.py`` and
``se/formatting.py``).
"""

import logging
import re
import unicodedata
from html.entities import html5
from pathlib import Path
from urllib.parse import quote

from lxml import etree
from lxml.etree import _Comment as LxmlComment  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]
from lxml.etree import (
    _ProcessingInstruction as LxmlProcessingInstruction,  # pyright: ignore[reportPrivateUsage]
)

from edition_tools.i18n import I18n
from edition_tools.lib.css_formatter import format_css
from edition_tools.lib.errors import CleanError
from edition_tools.lib.xhtml import (
    EPUB_TYPE,
    XHTML_NAMESPACE,
    XML_NAMESPACE,
    XML_WS,
    split_tokens,
)

_logger = logging.getLogger(__name__)
t = I18n("clean", None)
_ = t.gettranslation

_STRAY_PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")
_HREF_SAFE = ":/?#[]@!$&'()*+,;=%-._~"

_XML_PREDEFINED = frozenset({"amp", "lt", "gt", "quot", "apos"})


def _entity_value(value: str) -> str:
    """Write an entity replacement text as character references.

    ``&`` and ``<`` are double-escaped so the replacement text is a character,
    not markup.

    Args:
        value: The characters the entity denotes.

    Returns:
        The entity value, without the surrounding quotes.
    """
    return "".join(
        {"&": "&#38;#38;", "<": "&#38;#60;"}.get(char, f"&#x{ord(char):X};")
        for char in value
    )


# One line, so the prepended doctype keeps the file's line numbers.
_XHTML_DOCTYPE = (
    "<!DOCTYPE html ["
    + "".join(
        f'<!ENTITY {name[:-1]} "{_entity_value(value)}">'
        for name, value in html5.items()
        if name.endswith(";") and name[:-1] not in _XML_PREDEFINED
    )
    + "]>"
)
_XML_DECLARATION = re.compile(r"\A<\?xml(?=[ \t\r\n?]).*?\?>", re.DOTALL)
# ponytail: the prolog ends at the first "<" not followed by "!" or "?", and an
# internal subset ends at the first "]"; a "]" in a quoted value, or a "<name"
# in a prolog comment, mis-cuts the doctype and surfaces as a parse error with
# its line. Entities of an .xhtml file's own internal subset are dropped with
# it (the generated subset replaces it), so their references fail as undefined.
_PROLOG_END = re.compile(r"<(?![!?])")
_DOCTYPE = re.compile(r"<!DOCTYPE\b(?:[^\[>]|\[[^\]]*\])*>")
# Named_Ref: an "&" that is neither a character reference nor one of the five
# predefined entities. Conservative: a match anywhere (comment, CDATA, "&amp"
# without ";") only costs the slower parse with the generated doctype.
_NAMED_REF = re.compile(r"&(?!#|(?:amp|lt|gt|quot|apos);)")


def _blank(match: re.Match[str]) -> str:
    """Return only the line-break characters of a match, so lines stay put.

    Args:
        match: The text to remove.

    Returns:
        The CR and LF characters of the match, in order.
    """
    return re.sub(r"[^\r\n]", "", match.group())


def _prepare(text: str, *, xhtml: bool, doctype: str) -> str:
    """Remove the XML declaration and, for XHTML, swap the doctype.

    Args:
        text: The file content.
        xhtml: Whether the file is an ``.xhtml`` file.
        doctype: The one-line doctype prepended to an ``.xhtml`` file
            (``_XHTML_DOCTYPE``, or ``""`` when no named reference needs it).

    Returns:
        The text to parse, with the line numbers of ``text``.
    """
    text = _XML_DECLARATION.sub(_blank, text, count=1)
    if not xhtml:
        return text
    end = _PROLOG_END.search(text)
    cut = end.start() if end else len(text)
    return doctype + _DOCTYPE.sub(_blank, text[:cut], count=1) + text[cut:]


def parse_markup(text: str, *, path: Path, ns: str = "clean") -> LxmlElementTree:
    """Parse a Markup_File strictly, without network or external entity access.

    Args:
        text: The file content.
        path: The file, for error messages and the ``.xhtml`` rules.
        ns: The locale namespace of the error messages.

    Returns:
        The parsed document.

    Raises:
        CleanError: If the file is not well-formed or keeps an entity reference.
    """
    parser = etree.XMLParser(
        encoding="utf-8",
        recover=False,
        resolve_entities="internal",
        load_dtd=False,
        no_network=True,
        remove_blank_text=False,
    )
    xhtml = path.suffix.lower() == ".xhtml"
    # Without a Named_Ref the generated doctype (only <!ENTITY> declarations)
    # changes nothing but the cost; any failure re-runs the exact full parse, so
    # errors are always those of the doctype path.
    fast = xhtml and _NAMED_REF.search(text) is None
    try:
        try:
            doctype = "" if fast else _XHTML_DOCTYPE
            source = _prepare(text, xhtml=xhtml, doctype=doctype)
            root = etree.fromstring(source.encode("utf-8"), parser)
        except etree.XMLSyntaxError:
            if not fast:
                raise
            source = _prepare(text, xhtml=xhtml, doctype=_XHTML_DOCTYPE)
            root = etree.fromstring(source.encode("utf-8"), parser)
    except etree.XMLSyntaxError as error:
        raise CleanError(
            _("error.parse", ns).format(path=path, line=error.lineno, reason=error.msg)
        ) from error
    tree = root.getroottree()
    entity = next(tree.iter(etree.Entity), None)
    if entity is not None:
        raise CleanError(_("error.entity", ns).format(path=path, entity=entity.text))
    return tree


def _sort_class(value: str) -> str:
    """Sort the tokens of a ``class`` value.

    Case-insensitive order, ties broken by code point, duplicates kept, every
    ``eoc`` token moved last.

    Args:
        value: The ``class`` attribute value.

    Returns:
        The sorted tokens joined by single spaces (empty if there is no token).
    """
    tokens = sorted(split_tokens(value), key=lambda s: (s.casefold(), s))
    return " ".join(
        [s for s in tokens if s != "eoc"] + [s for s in tokens if s == "eoc"]
    )


def _sort_epub_type(value: str) -> str:
    """Sort the tokens of an ``epub:type`` value.

    Tokens without ``:`` come first; each group is sorted case-insensitively
    with ties broken by code point.

    Args:
        value: The ``epub:type`` attribute value.

    Returns:
        The sorted tokens joined by single spaces.
    """
    return " ".join(
        sorted(split_tokens(value), key=lambda s: (":" in s, s.casefold(), s))
    )


def _encode_href(value: str) -> str:
    """Percent-encode an ``href`` value, keeping existing escapes.

    A ``%`` not starting a two-hex-digit escape becomes ``%25``; every other
    character outside unreserved characters and URI delimiters is encoded as
    uppercase escapes of its UTF-8 bytes.

    Args:
        value: The ``href`` attribute value.

    Returns:
        The encoded value.
    """
    return quote(_STRAY_PERCENT.sub("%25", value), safe=_HREF_SAFE)


_ASCII_LOWER = str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz")


def _nfc(value: str) -> str:
    """Return ``value`` in Unicode NFC.

    Args:
        value: Any text.

    Returns:
        The NFC form of ``value``.
    """
    return unicodedata.normalize("NFC", value)


def _lower_local(name: str) -> str:
    """ASCII lower-case the local part of a Clark-notation name, keeping its namespace.

    Args:
        name: A name such as ``{uri}Local`` or ``Local``.

    Returns:
        The same name with its local part in ASCII lower case.
    """
    qname = etree.QName(name)
    return etree.QName(qname.namespace, qname.localname.translate(_ASCII_LOWER)).text


def _normalize_attributes(
    element: LxmlElement, *, path: Path, xhtml: bool, ns: str = "clean"
) -> None:
    """Normalize the name (XHTML only) and attributes of one element in place.

    Args:
        element: The element.
        path: The file, for error messages.
        xhtml: Whether the file is an ``.xhtml`` file.
        ns: The locale namespace of the error messages.

    Raises:
        CleanError: If lower-casing makes two attribute names equal.
    """
    lower = xhtml and etree.QName(element).namespace == XHTML_NAMESPACE
    if lower:
        element.tag = _lower_local(etree.QName(element).text)
    attributes: dict[str, str] = {}
    for key, raw in element.attrib.items():
        name = _lower_local(key) if lower else key
        if name in attributes:
            raise CleanError(
                _("error.duplicate-attribute", ns).format(
                    path=path,
                    line=element.sourceline,
                    name=etree.QName(name).localname,
                )
            )
        value = _nfc(raw).strip(" \t\r\n")
        if etree.QName(name).localname == "href":
            value = _encode_href(value)
        if xhtml and name == "class":
            value = _sort_class(value)
        elif xhtml and name == EPUB_TYPE:
            value = _sort_epub_type(value)
        attributes[name] = value
    # Rebuilt, so renamed attributes keep their source order.
    element.attrib.clear()
    for name, value in attributes.items():
        element.set(name, value)


def _normalize(tree: LxmlElementTree, *, path: Path, ns: str = "clean") -> None:
    """Normalize a parsed Markup_File in place before serialization.

    NFC on every text, tail, comment, PI and attribute value (per node, never
    on the serialized string); attribute values stripped of XML_Whitespace;
    ``href`` values percent-encoded. For ``.xhtml`` files, XHTML element names
    and their attribute local names are lower-cased and ``class`` and
    ``epub:type`` tokens are sorted.

    Args:
        tree: The document returned by ``parse_markup``.
        path: The file, for error messages and the ``.xhtml`` rules.
        ns: The locale namespace of the error messages.

    Raises:
        CleanError: If lower-casing makes two attribute names of an element equal.
    """
    xhtml = path.suffix.lower() == ".xhtml"
    root = tree.getroot()
    nodes = (
        *root.itersiblings(preceding=True),
        *root.iter(),
        *root.itersiblings(),
    )
    for node in nodes:
        if node.text is not None:
            node.text = _nfc(node.text)
        if node.tail is not None:
            node.tail = _nfc(node.tail)
        if isinstance(node.tag, str):
            _normalize_attributes(node, path=path, xhtml=xhtml, ns=ns)


TAB = "\t"
_SVG_NS = "http://www.w3.org/2000/svg"
_XML_SPACE = f"{{{XML_NAMESPACE}}}space"
_DECLARATION = '<?xml version="1.0" encoding="utf-8"?>\n'
_TEXT_ESCAPES = str.maketrans({"&": "&amp;", "<": "&lt;", "\r": "&#13;"})
_ATTRIBUTE_ESCAPES = str.maketrans(
    {
        "&": "&amp;",
        "<": "&lt;",
        '"': "&quot;",
        "\t": "&#9;",
        "\n": "&#10;",
        "\r": "&#13;",
    }
)


def _escape_text(value: str) -> str:
    """Escape character data: ``&``, ``<``, ``>`` after ``]]``, and CR.

    Every other character, Protected_Spaces included, stays literal.

    Args:
        value: Text or tail content.

    Returns:
        The escaped text.
    """
    return value.translate(_TEXT_ESCAPES).replace("]]>", "]]&gt;")


def _escape_attribute(value: str) -> str:
    """Escape an attribute value written between double quotes.

    ``"``, TAB, LF and CR are escaped too, otherwise re-parsing changes the value.

    Args:
        value: The attribute value.

    Returns:
        The escaped value.
    """
    return value.translate(_ATTRIBUTE_ESCAPES)


def _has_text(value: str | None) -> bool:
    """Tell whether a text holds a character other than XML_Whitespace.

    Args:
        value: A text, a tail or ``None``.

    Returns:
        ``True`` if ``value`` is not empty, not ``None`` and not only XML_Whitespace.
    """
    return bool(value) and XML_WS.fullmatch(value) is None


def _is_element(node: LxmlElement) -> bool:
    """Tell an element from a comment or processing instruction.

    Args:
        node: A tree node.

    Returns:
        ``True`` for an element.
    """
    return isinstance(node.tag, str)


def _is_br(node: LxmlElement) -> bool:
    """Tell whether a node is a ``br`` element.

    Args:
        node: A tree node.

    Returns:
        ``True`` for an element whose local name is ``br``.
    """
    return _is_element(node) and etree.QName(node).localname == "br"


def _is_preserved(element: LxmlElement) -> bool:
    """Tell whether an element is a Preserved_Element root.

    Descendants of such an element are written verbatim with it, so checking the
    element itself is enough.

    Args:
        element: An element.

    Returns:
        ``True`` for a ``pre`` element or one carrying ``xml:space="preserve"``.
    """
    return (
        etree.QName(element).localname == "pre" or element.get(_XML_SPACE) == "preserve"
    )


def is_mixed(element: LxmlElement) -> bool:
    """Tell whether an element is a Mixed_Content_Element (refined definition).

    Mixed: a text or tail child with a non-XML_Whitespace character, or two
    consecutive child nodes with no XML_Whitespace between them (design,
    "Mixed content definition, refined"). Also mixed: a ``br`` child that is not
    the last child node. The ``br`` rule writes LF and tabs after such a ``br``,
    which would otherwise turn ``<p><br/><i>a</i></p>`` into a Block_Element on
    the next run and break idempotence.

    Args:
        element: An element.

    Returns:
        ``True`` if the element is written on one line.
    """
    if _has_text(element.text):
        return True
    children = list(element)
    last = len(children) - 1
    return any(
        _has_text(child.tail) or (index < last and (not child.tail or _is_br(child)))
        for index, child in enumerate(children)
    )


def _name(element: LxmlElement) -> str:
    """Return the qualified name of an element, with its source prefix.

    Args:
        element: An element.

    Returns:
        ``prefix:local`` or ``local``.
    """
    local = etree.QName(element).localname
    return f"{element.prefix}:{local}" if element.prefix else local


def _start_tag(element: LxmlElement, *, xhtml: bool) -> str:
    """Write a start tag without its closing ``>`` or ``/>``.

    Own namespace declarations come first, in source order; then attributes, in
    source order, or sorted by ``(namespace URI or "", local name)`` for
    ``.xhtml`` files (Req 4.7).

    Args:
        element: An element.
        xhtml: Whether the file is an ``.xhtml`` file.

    Returns:
        ``<name`` followed by the declarations and attributes.
    """
    parent = element.getparent()
    inherited = parent.nsmap if parent is not None else {}
    parts = [_name(element)]
    # lxml lists the element's own declarations first, in source order.
    for prefix, uri in element.nsmap.items():
        if inherited.get(prefix) != uri:
            declaration = f"xmlns:{prefix}" if prefix else "xmlns"
            parts.append(f'{declaration}="{_escape_attribute(uri)}"')
    prefixes = {uri: prefix for prefix, uri in element.nsmap.items() if prefix}
    prefixes[XML_NAMESPACE] = "xml"
    items = [(etree.QName(key), value) for key, value in element.attrib.items()]
    if xhtml:
        items.sort(key=lambda item: (item[0].namespace or "", item[0].localname))
    for qname, value in items:
        name = qname.localname
        if qname.namespace:
            name = f"{prefixes[qname.namespace]}:{name}"
        parts.append(f'{name}="{_escape_attribute(value)}"')
    return "<" + " ".join(parts)


def _other(node: LxmlElement) -> str:
    """Write a comment or processing instruction, text unchanged.

    Args:
        node: A comment or processing instruction.

    Returns:
        The node's markup.
    """
    if isinstance(node, LxmlComment):
        return f"<!--{node.text or ''}-->"
    if not isinstance(node, LxmlProcessingInstruction):
        raise TypeError("Expected a comment or processing instruction")
    return f"<?{node.target} {node.text}?>" if node.text else f"<?{node.target}?>"


def _verbatim(node: LxmlElement, *, xhtml: bool) -> str:
    """Write a node and its descendants with no whitespace change (Req 3.9).

    Args:
        node: An element, comment or processing instruction.
        xhtml: Whether the file is an ``.xhtml`` file.

    Returns:
        The node's markup, on as many lines as its content has.
    """
    if not _is_element(node):
        return _other(node)
    start = _start_tag(node, xhtml=xhtml)
    if not node.text and not len(node):
        return start + "/>"
    parts = [start, ">", _escape_text(node.text or "")]
    for child in node:
        parts += [_verbatim(child, xhtml=xhtml), _escape_text(child.tail or "")]
    parts.append(f"</{_name(node)}>")
    return "".join(parts)


def _inline_tokens(
    element: LxmlElement,
    tokens: list[list[str]],
    breaks: list[tuple[int, int]],
    *,
    xhtml: bool,
) -> None:
    """Append the inline tokens of an element and its descendants.

    Token kinds: ``element`` (start tag, self-closed tag or verbatim
    Preserved_Element), ``end``, ``other`` (comment or PI), all already
    escaped, and ``text`` (raw, XML_Whitespace runs collapsed to one space).

    Args:
        element: The element.
        tokens: The token list, extended in place.
        breaks: The ``(first, last)`` token indices of each ``br``, extended in place.
        xhtml: Whether the file is an ``.xhtml`` file.
    """
    first = len(tokens)
    if _is_preserved(element):
        tokens.append(["element", _verbatim(element, xhtml=xhtml)])
        return
    start = _start_tag(element, xhtml=xhtml)
    if not element.text and not len(element):
        tokens.append(["element", start + "/>"])
    else:
        tokens.append(["element", start + ">"])
        if element.text:
            tokens.append(["text", XML_WS.sub(" ", element.text)])
        for child in element:
            if _is_element(child):
                _inline_tokens(child, tokens, breaks, xhtml=xhtml)
            else:
                tokens.append(["other", _other(child)])
            if child.tail:
                tokens.append(["text", XML_WS.sub(" ", child.tail)])
        tokens.append(["end", f"</{_name(element)}>"])
    if _is_br(element):
        breaks.append((first, len(tokens) - 1))


def _inline(element: LxmlElement, depth: int, *, xhtml: bool) -> str:
    """Write a Mixed_Content_Element on one line (Req 3.7, 3.8).

    Args:
        element: The Mixed_Content_Element.
        depth: Nesting level of its line.
        xhtml: Whether the file is an ``.xhtml`` file.

    Returns:
        The element's markup; it spans several lines only after ``br`` breaks.
    """
    tokens: list[list[str]] = []
    breaks: list[tuple[int, int]] = []
    _inline_tokens(element, tokens, breaks, xhtml=xhtml)
    if len(tokens) > 1:
        if tokens[1][0] == "text":
            tokens[1][1] = tokens[1][1].lstrip(" ")
        if tokens[-2][0] == "text":
            tokens[-2][1] = tokens[-2][1].rstrip(" ")
    broken: set[int] = set()
    for first, last in breaks:
        later = tokens[last + 1 : -1]
        if not any(
            kind == "element" or (kind == "text" and _has_text(value))
            for kind, value in later
        ):
            continue
        if tokens[first - 1][0] == "text":
            tokens[first - 1][1] = tokens[first - 1][1].rstrip(" ")
        if tokens[last + 1][0] == "text":
            tokens[last + 1][1] = tokens[last + 1][1].lstrip(" ")
        broken.add(last)
    newline = "\n" + TAB * (depth + 1)
    parts: list[str] = []
    for index, (kind, value) in enumerate(tokens):
        parts.append(_escape_text(value) if kind == "text" else value)
        if index in broken:
            parts.append(newline)
    return "".join(parts)


def _write_style(
    element: LxmlElement, depth: int, lines: list[str], *, path: Path
) -> None:
    """Write an SVG ``style`` element with its text formatted as CSS (Req 4.10, 4.11).

    Args:
        element: The ``style`` element, with no child node.
        depth: Nesting level of its start tag.
        lines: The output lines, extended in place.
        path: The ``.svg`` file, for error messages.

    Raises:
        CleanError: If the CSS fails the Req 5.1 checks.
    """
    indent = TAB * depth
    start = _start_tag(element, xhtml=False)
    if element.text is None or not _has_text(element.text):
        lines.append(f"{indent}{start}/>")
        return
    # Drop the prefix this writer adds to every line, so the continuation lines of a
    # multi-line comment (or escaped newline in a string) don't gain a tab per run.
    prefix = indent + TAB
    text = "\n".join(line.removeprefix(prefix) for line in element.text.split("\n"))
    try:
        css = format_css(text, path=path)
    except CleanError as error:
        reason = getattr(error, "reason", str(error))
        raise CleanError(
            _("error.svg-style").format(
                path=path, line=element.sourceline, reason=reason
            )
        ) from error
    lines.append(f"{indent}{start}>")
    lines.extend(
        f"{indent}{TAB}{_escape_text(line)}" if line else ""
        for line in css.rstrip("\n").split("\n")
    )
    lines.append(f"{indent}</{_name(element)}>")


def _write(
    node: LxmlElement, depth: int, lines: list[str], *, path: Path, xhtml: bool
) -> None:
    """Write a node in block context, one tab per depth (Req 3.5 to 3.11).

    Args:
        node: An element, comment or processing instruction.
        depth: Nesting level below the root element.
        lines: The output lines, extended in place.
        path: The file, for error messages and the ``.svg`` rules.
        xhtml: Whether the file is an ``.xhtml`` file.

    Raises:
        CleanError: If an SVG ``style`` element holds invalid CSS.
    """
    indent = TAB * depth
    if not _is_element(node):
        lines.append(indent + _other(node))
    elif _is_preserved(node):
        lines.append(indent + _verbatim(node, xhtml=xhtml))
    elif (
        path.suffix.lower() == ".svg"
        and etree.QName(node).namespace == _SVG_NS
        and etree.QName(node).localname == "style"
        and not len(node)
    ):
        _write_style(node, depth, lines, path=path)
    elif is_mixed(node):
        lines.append(indent + _inline(node, depth, xhtml=xhtml))
    elif not len(node):
        lines.append(f"{indent}{_start_tag(node, xhtml=xhtml)}/>")
    else:
        lines.append(f"{indent}{_start_tag(node, xhtml=xhtml)}>")
        for child in node:
            _write(child, depth + 1, lines, path=path, xhtml=xhtml)
        lines.append(f"{indent}</{_name(node)}>")


def format_tree(tree: LxmlElementTree, *, path: Path, ns: str = "clean") -> str:
    """Normalize and serialize a parsed Markup_File in the house style.

    The tree is normalized in place.

    Args:
        tree: The document returned by ``parse_markup``.
        path: The file, for error messages and the suffix-specific rules.
        ns: The locale namespace of the error messages.

    Returns:
        The Formatted_Output: XML declaration line, body, one final LF.

    Raises:
        CleanError: If the file has duplicate attributes once lower-cased
            (``.xhtml``) or an SVG ``style`` element with invalid CSS.
    """
    _normalize(tree, path=path, ns=ns)
    xhtml = path.suffix.lower() == ".xhtml"
    root = tree.getroot()
    lines: list[str] = []
    # .xhtml: the parsed doctype is the generated entity one; none is written.
    if not xhtml and tree.docinfo.doctype:
        lines.append(tree.docinfo.doctype)
    lines += [
        _other(node) for node in reversed(list(root.itersiblings(preceding=True)))
    ]
    _write(root, 0, lines, path=path, xhtml=xhtml)
    lines += [_other(node) for node in root.itersiblings()]
    return _DECLARATION + "\n".join(lines) + "\n"


def format_markup(text: str, *, path: Path) -> str:
    """Format a Markup_File in the house style (Requirements 3 and 4).

    Args:
        text: The file content, without byte order mark.
        path: The file, for error messages and the suffix-specific rules.

    Returns:
        The Formatted_Output: XML declaration line, body, one final LF.

    Raises:
        CleanError: If the file is not well-formed, keeps an entity reference,
            has duplicate attributes once lower-cased (``.xhtml``) or an SVG
            ``style`` element with invalid CSS.
    """
    return format_tree(parse_markup(text, path=path), path=path)


def format_text(path: Path, text: str) -> str:
    """Format a Supported_File's text according to its suffix.

    Args:
        path: The file, for the dispatch and error messages.
        text: The file content, without byte order mark.

    Returns:
        The Formatted_Output.

    Raises:
        CleanError: If the file cannot be formatted.
    """
    if path.suffix.lower() == ".css":
        return format_css(text, path=path)
    return format_markup(text, path=path)
