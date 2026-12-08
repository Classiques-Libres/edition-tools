# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
r"""A string whose characters remember their text node, language and ``sup`` flag.

The Typographer flattens one Block_Text into a :class:`TrackedText`, the Rule_Sets
rewrite it with :meth:`TrackedText.sub`, and the Typographer groups the characters
back by ``owner`` to update the text and tail nodes.

Conventions:

- ``\x00`` stands for a Protected_Element and ``\x01`` for a ``br`` element; both
  have ``owner = -1`` and ``lang = None``, so no rule match can contain them.
- In replacement strings, ``\x02`` and ``\x03`` open and close a run of characters
  that belong to a ``sup`` element to insert; they are never stored.
"""

import re
from collections.abc import Callable
from typing import Literal, NamedTuple, Self

from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]

PROTECTED_SENTINEL = "\x00"
BR_SENTINEL = "\x01"
SUP_OPEN = "\x02"
SUP_CLOSE = "\x03"

# Tokens also end at NBSP/NNBSP and other Unicode spaces: the rules insert them
# (e.g. "- http://" becomes an em dash plus NBSP), and a URL must stay a
# URL_Token on the next pass (idempotence). They also end at en/em dashes: the
# dash rules join "a - http://x" into "a—http://x", which must not change the
# token the URL starts.
_TOKEN = re.compile(r"[^\s\x00\x01\u2013\u2014]+")
_URL_SHAPE = re.compile(r"\A[A-Za-z][A-Za-z0-9+.-]*://|\Awww\.|[^\W_]@[^\W_]")


def starts_url_token(text: str, start: int = 0) -> bool:
    """Return True if the token beginning at ``text[start]`` is a URL_Token."""
    token = _TOKEN.match(text, start)
    return bool(token and _URL_SHAPE.search(token.group()))


class Meta(NamedTuple):
    """Metadata of one character of a :class:`TrackedText`.

    Attributes:
        owner: Index of the source text node; -1 for sentinels.
        lang: Registry key of the character's language, or None (unregistered
            language, URL_Token or sentinel).
        sup: True when the character belongs to a ``sup`` element to insert.
    """

    owner: int
    lang: str | None
    sup: bool


def _decode(replacement: str) -> list[tuple[str, bool]]:
    """Split a replacement string into ``(char, sup)`` pairs, dropping the markers."""
    chars: list[tuple[str, bool]] = []
    sup = False
    for char in replacement:
        if char == SUP_OPEN:
            sup = True
        elif char == SUP_CLOSE:
            sup = False
        else:
            chars.append((char, sup))
    return chars


class TrackedText:
    """Text of one Block_Text with per-character :class:`Meta`.

    Invariant: owners of characters with ``owner >= 0`` are non-decreasing in text
    order, so grouping by owner keeps document order.

    Attributes:
        text: The current characters.
        meta: One :class:`Meta` per character of ``text``.
        active: Registry key of the Rule_Set being applied; :meth:`sub` only edits
            characters whose ``lang`` equals it.
    """

    nodes: list[tuple[LxmlElement, Literal["text", "tail"]]]

    def __init__(self, text: str, meta: list[Meta], active: str | None = None) -> None:
        """Build a tracked text from characters and their metadata."""
        if len(text) != len(meta):
            raise ValueError("text and meta must have the same length")
        self.text = text
        self.meta = meta
        self.active = active

    @classmethod
    def from_parts(cls, parts: list[tuple[str, int, str | None]]) -> Self:
        """Concatenate ``(string, owner, lang)`` parts and mark URL_Tokens.

        Every character of a URL_Token gets ``lang = None``, so no rule can match it.
        """
        text = "".join(string for string, _owner, _lang in parts)
        meta = [
            Meta(owner, lang, False) for string, owner, lang in parts for _ in string
        ]
        for token in _TOKEN.finditer(text):
            if _URL_SHAPE.search(token.group()):
                for i in range(token.start(), token.end()):
                    meta[i] = meta[i]._replace(lang=None)
        return cls(text, meta)

    @classmethod
    def from_string(cls, text: str, lang: str) -> Self:
        """Build a one-node tracked text in ``lang``, with ``lang`` as ``active``."""
        tracked = cls.from_parts([(text, 0, lang)])
        tracked.active = lang
        return tracked

    def count(self, char: str) -> int:
        """Count occurrences of ``char`` whose language is the active one."""
        return sum(
            1
            for c, m in zip(self.text, self.meta, strict=True)
            if c == char and m.lang == self.active
        )

    def sub(
        self,
        pattern: re.Pattern[str],
        repl: str | Callable[[re.Match[str]], str],
        *,
        one_node: bool = False,
    ) -> None:
        """Replace matches of ``pattern`` in place, keeping metadata.

        A match is skipped when it is empty, when one of its characters has a
        ``lang`` other than ``active`` (this covers sentinels and URL_Tokens), or,
        with ``one_node``, when its characters come from more than one text node.

        The longest common prefix, then suffix, of the match and the replacement
        (same character and ``sup`` flag) keep their metadata. New characters take
        the owner of the first replaced character, or for a pure insertion the
        owner of the first kept suffix character, else of the last kept prefix one.
        They get ``lang = active`` and the ``sup`` flag of their markers.
        """
        if self.active is None:
            return
        out_text: list[str] = []
        out_meta: list[Meta] = []
        pos = 0
        for m in pattern.finditer(self.text):
            start, end = m.span()
            old_meta = self.meta[start:end]
            if (
                start == end
                or any(meta.lang != self.active for meta in old_meta)
                or (one_node and len({meta.owner for meta in old_meta}) > 1)
            ):
                continue
            replacement = repl(m) if callable(repl) else m.expand(repl)
            if replacement == m.group():
                continue
            new = _decode(replacement)
            old = [(c, meta.sup) for c, meta in zip(m.group(), old_meta, strict=True)]
            prefix = 0
            while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
                prefix += 1
            suffix = 0
            while (
                suffix < min(len(old), len(new)) - prefix
                and old[-1 - suffix] == new[-1 - suffix]
            ):
                suffix += 1
            old_mid_end = len(old) - suffix
            if old_mid_end > prefix:
                owner = old_meta[prefix].owner
            elif suffix:
                owner = old_meta[old_mid_end].owner
            else:
                owner = old_meta[prefix - 1].owner
            out_text.append(self.text[pos:start])
            out_meta.extend(self.meta[pos:start])
            out_text.append(m.group()[:prefix])
            out_meta.extend(old_meta[:prefix])
            for char, sup in new[prefix : len(new) - suffix]:
                out_text.append(char)
                out_meta.append(Meta(owner, self.active, sup))
            out_text.append(m.group()[old_mid_end:])
            out_meta.extend(old_meta[old_mid_end:])
            pos = end
        if pos == 0:
            return
        out_text.append(self.text[pos:])
        out_meta.extend(self.meta[pos:])
        self.text = "".join(out_text)
        self.meta = out_meta
