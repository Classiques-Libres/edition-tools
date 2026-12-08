# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""A small stdlib CSS scanner and formatter for the ``clean`` command.

Adapted from the CSS formatting of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/formatting.py``), which uses
``tinycss2``. Here a single structural scan is enough: values and selectors are kept
as source text.
"""

import logging
import re
from dataclasses import dataclass
from pathlib import Path

from edition_tools.i18n import I18n
from edition_tools.lib.errors import CleanError
from edition_tools.lib.xhtml import XML_WS

_logger = logging.getLogger(__name__)
t = I18n("clean", None)
_ = t.gettranslation

_XML_WS = " \t\r\n"

# Atomic text, copied verbatim and never collapsed. The writer must use this same
# pattern (``finditer`` over an item's text) to find the spans to leave unchanged:
# item text is raw source text, so the spans it finds are the ones the scanner saw.
_ATOMIC = re.compile(
    r"(?P<comment>/\*.*?\*/)"
    r"|(?P<string>\"(?:\\(?:\r\n|[\s\S])|[^\"\\\r\n\f])*\"|'(?:\\(?:\r\n|[\s\S])|[^'\\\r\n\f])*')"
    r"|(?P<url>(?<![\w-])[uU][rR][lL]\([ \t\r\n]*+(?![\"'])(?:\\[\s\S]|[^)\\])*\))"
    r"|(?P<escape>\\(?:\r\n|[\s\S]))",
    re.DOTALL,
)
# A run of characters that can neither start atomic text nor change the structure.
_PLAIN = re.compile(r"[^\"'\\/uU()\[\]{};]+")


@dataclass(frozen=True)
class Comment:
    """A comment met where no item is in progress.

    Attributes:
        text: The text between ``/*`` and ``*/``, unchanged.
    """

    text: str


@dataclass(frozen=True)
class Statement:
    """A declaration or an at-rule statement, without its terminating ``;``.

    Attributes:
        text: The raw source text, atomic spans and in-item comments included.
    """

    text: str


@dataclass(frozen=True)
class Rule:
    """A qualified rule, a block at-rule or a nested rule.

    Attributes:
        prelude: The raw source text before the ``{`` (selectors or at-rule prelude).
        children: The items of the block, in source order.
    """

    prelude: str
    children: list[Item]


type Item = Comment | Statement | Rule


class CssError(CleanError):
    """A CSS formatting error with its translated underlying reason."""

    def __init__(self, message: str, reason: str) -> None:
        """Store the message and the reason used by SVG error reporting."""
        super().__init__(message)
        self.reason = reason


def _error(path: Path | str, text: str, pos: int, reason: str) -> CleanError:
    """Build the ``error.css`` Clean_Error for the construct starting at ``pos``.

    Args:
        path: The file named in the message.
        text: The whole CSS text.
        pos: Offset where the faulty construct starts.
        reason: The ``css.*`` reason key.

    Returns:
        The translated error; its ``reason`` attribute holds the bare translated
        cause, for callers that wrap it in another message (SVG ``style``).
    """
    line = text.count("\n", 0, pos) + 1
    cause = _(reason)
    return CssError(_("error.css").format(path=path, line=line, reason=cause), cause)


def parse_css(text: str, *, path: Path | str = "") -> list[Item]:
    r"""Scan CSS text into a tree of comments, statements and rules.

    Strings, unquoted ``url()`` arguments, ``\`` escapes and comments inside an item
    are copied as atomic text. Inside parentheses or brackets, ``{ } ; ,`` are plain
    text. Empty statements are dropped.

    Args:
        text: The CSS text.
        path: The file named in error messages.

    Returns:
        The top-level items, in source order.

    Raises:
        CleanError: On an unterminated comment or string, a ``}`` with no matching ``{``
            or a ``{`` still open at the end of the text.
    """
    frames: list[list[Item]] = [[]]  # children of each open block, top level first
    opened: list[tuple[str, int]] = []  # (prelude, offset of "{") per open block
    buf: list[str] = []  # text of the item in progress
    depth = 0  # parentheses and brackets
    pos = 0

    def flush() -> None:
        """Append the item in progress as a Statement unless it is blank."""
        item = "".join(buf)
        buf.clear()
        if item.strip(_XML_WS):
            frames[-1].append(Statement(item))

    while pos < len(text):
        if plain := _PLAIN.match(text, pos):
            buf.append(plain.group())
            pos = plain.end()
            continue
        char = text[pos]
        if atomic := _ATOMIC.match(text, pos):
            if atomic.lastgroup == "comment" and not "".join(buf).strip(_XML_WS):
                buf.clear()
                frames[-1].append(Comment(atomic.group()[2:-2]))
            else:
                buf.append(atomic.group())
            pos = atomic.end()
            continue
        if char in "\"'":
            raise _error(path, text, pos, "css.unterminated-string")
        if text.startswith("/*", pos):
            raise _error(path, text, pos, "css.unterminated-comment")
        pos += 1
        if char in "([":
            depth += 1
        elif char in ")]":
            depth = max(depth - 1, 0)
        elif depth == 0 and char == "{":
            opened.append(("".join(buf), pos - 1))
            buf.clear()
            frames.append([])
            continue
        elif depth == 0 and char == "}":
            if not opened:
                raise _error(path, text, pos - 1, "css.unexpected-brace")
            flush()
            prelude, _start = opened.pop()
            children = frames.pop()
            frames[-1].append(Rule(prelude, children))
            continue
        elif depth == 0 and char == ";":
            flush()
            continue
        buf.append(char)

    if opened:
        raise _error(path, text, opened[-1][1], "css.unclosed-brace")
    flush()
    return frames[0]


_TAB = "\t"
# Applied to collapsed text, so the only XML_Whitespace left is single spaces.
_IMPORTANT = re.compile(r"(?<!\\)! ?important$", re.IGNORECASE)


def _spans(text: str) -> list[tuple[str, bool]]:
    """Cut text into alternating plain and atomic chunks.

    Args:
        text: Item text (raw or already collapsed).

    Returns:
        ``(chunk, is_atomic)`` pairs covering the whole text, in order.
    """
    spans: list[tuple[str, bool]] = []
    pos = 0
    for match in _ATOMIC.finditer(text):
        spans += [(text[pos : match.start()], False), (match.group(), True)]
        pos = match.end()
    spans.append((text[pos:], False))
    return spans


def _collapse(text: str, *, lower: bool = False) -> str:
    """Collapse XML_Whitespace runs outside atomic text to one space, then strip.

    Args:
        text: Item text.
        lower: Also lower-case the text outside atomic spans.

    Returns:
        The collapsed text.
    """
    out: list[str] = []
    for chunk, atomic in _spans(text):
        plain = chunk if atomic else XML_WS.sub(" ", chunk)
        out.append(plain.lower() if lower and not atomic else plain)
    # The first and last spans are plain: strip them only, so an escaped space stays.
    out[0] = out[0].lstrip(" ")
    out[-1] = out[-1].rstrip(" ")
    return "".join(out)


def _split(text: str, sep: str, *, first: bool = False) -> tuple[list[str], bool]:
    """Split text at ``sep`` outside atomic text, parentheses and brackets.

    Args:
        text: Item text.
        sep: One separator character.
        first: Split at the first separator only.

    Returns:
        The pieces, unstripped, and whether the text ends inside an open parenthesis
        or bracket (only possible for the last statement of the file).
    """
    parts: list[str] = []
    start = pos = depth = 0
    spans = _spans(text)
    for chunk, atomic in spans:
        for index, char in enumerate("" if atomic else chunk, pos):
            if char in "([":
                depth += 1
            elif char in ")]":
                depth = max(depth - 1, 0)
            elif char == sep and depth == 0 and not (first and parts):
                parts.append(text[start:index])
                start = index + 1
        pos += len(chunk)
    return [*parts, text[start:]], depth > 0


def _is_declaration(item: Item) -> bool:
    """Tell whether an item is a declaration (a statement not starting with ``@``)."""
    return isinstance(item, Statement) and not _collapse(item.text).startswith("@")


def _statement(text: str, indent: str) -> str:
    """Write a declaration or an at-rule statement on one line.

    Args:
        text: The statement text.
        indent: The line indentation.

    Returns:
        The line, ending with ``;`` unless the statement ends in an open parenthesis
        or bracket.
    """
    collapsed = _collapse(text)
    spans = _spans(collapsed)
    if len(spans) > 1 and spans[-2][0] == "\\\n" and not spans[-1][0]:
        collapsed = collapsed[:-1]  # a "\"+LF ending is read as the lone "\" below
    parts, unterminated = _split(collapsed, ":", first=True)
    line = collapsed
    if not collapsed.startswith("@") and len(parts) == 2:
        name = _collapse(parts[0])
        if not name.startswith("--"):
            name = _collapse(name, lower=True)
        value, important = _collapse(parts[1]), ""
        if match := _IMPORTANT.search(value):
            value, important = _collapse(value[: match.start()]), " !important"
        line = f"{name}:{' ' + value if value else ''}{important}"
    # Only the last statement of the file can end in an open "(" or "[" or a lone "\":
    # a ";" would then be absorbed, so it is left out or put after the "\"+LF escape
    # that the following LF forms.
    if unterminated:
        return indent + line
    if _spans(line)[-1][0].endswith("\\"):
        return f"{indent}{line}\n;"
    return f"{indent}{line};"


def _rule(rule: Rule, depth: int) -> list[str]:
    """Write a rule: its prelude line(s), its children one tab deeper and ``}``.

    Args:
        rule: The rule.
        depth: The rule's indentation level.

    Returns:
        The lines.
    """
    indent = _TAB * depth
    prelude = _collapse(rule.prelude)
    selectors = (
        [prelude]
        if prelude.startswith("@")
        else [_collapse(part) for part in _split(prelude, ",")[0]]
    )
    head = [f"{indent}{selector}," for selector in selectors[:-1]]
    head.append(f"{indent}{selectors[-1]} {{" if selectors[-1] else f"{indent}{{")
    return [*head, *_block(rule.children, depth + 1), f"{indent}}}"]


def _comment(text: str, indent: str) -> str:
    """Write a comment on one line, its text stripped of XML_Whitespace."""
    return f"{indent}/* {text.strip(_XML_WS)} */"


def _block(items: list[Item], depth: int) -> list[str]:
    """Write the items of a block, comments grouped with the item that follows.

    Args:
        items: The block's items.
        depth: The indentation level of the items.

    Returns:
        The lines, with one empty line between groups unless both are declarations.
    """
    indent = _TAB * depth
    groups: list[tuple[bool, list[str]]] = []
    comments: list[str] = []
    for item in items:
        if isinstance(item, Comment):
            comments.append(_comment(item.text, indent))
            continue
        if isinstance(item, Rule):
            body = _rule(item, depth)
        else:
            body = [_statement(item.text, indent)]
        groups.append((_is_declaration(item), [*comments, *body]))
        comments = []
    if comments:  # trailing comments take the indentation of the block's "}"
        outer = _TAB * max(depth - 1, 0)
        groups.append((False, [outer + line.removeprefix(indent) for line in comments]))
    lines: list[str] = []
    for index, (declaration, body) in enumerate(groups):
        if index and not (declaration and groups[index - 1][0]):
            lines.append("")
        lines.extend(body)
    return lines


def format_css(text: str, *, path: Path | str = "") -> str:
    """Format CSS text in the house style (Requirement 5).

    Line breaks are first normalized to LF, as CSS preprocessing does, so no CR is
    left inside comments, escapes or ``url()`` (Requirement 6.8).

    Args:
        text: The CSS text.
        path: The file named in error messages.

    Returns:
        The formatted text, ending with exactly one LF.

    Raises:
        CleanError: On the structural errors listed in ``parse_css``.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(_block(parse_css(text, path=path), 0)) + "\n"
