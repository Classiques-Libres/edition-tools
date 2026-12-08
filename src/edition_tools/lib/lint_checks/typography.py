# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Typography and typo checks ``t-001`` to ``t-003``, ``y-001`` and ``y-002``.

Adapted from ``se/se_epub_lint.py`` of Standard Ebooks tools. The checks run on
the spine XHTML files that are not Ignored_Files, on each Block_Text collected
by ``typographer``; text outside the registered languages, Protected_Elements
and URL_Tokens is never looked at (it carries no language key). One message per
Block_Text and Lint_Code.
"""

import copy
import logging
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib import semanticator, typographer
from edition_tools.lib.linter import (
    Excerpt,
    LintMessage,
    LoadedProject,
    check,
)
from edition_tools.lib.typography.registry import rule_key
from edition_tools.lib.xhtml import XML_LANG, XML_WS, localname

_logger = logging.getLogger(__name__)
t = I18n("lint", None)
_ = t.gettranslation

_MASK = "\x00"
_SENTINELS = str.maketrans({"\x00": None, "\x01": None})
_END_CHARS = frozenset(".!?…:;,»”’)]")  # noqa: RUF001
_REPEATED_PUNCTUATION = re.compile(r"([,;:!])\1|(?<!\.)\.\.(?!\.)")
_DOUBLE_WORDS = {
    "en": ("a", "the", "and", "of", "or", "as", "if"),
    "fr": ("le", "la", "les", "de", "des", "du", "et", "ou", "un", "une"),
}
_DOUBLE_WORD_RE = {
    key: re.compile(
        r"(?<!\w)(" + "|".join(words) + r")" + XML_WS.pattern + r"\1(?!\w)",
        re.IGNORECASE,
    )
    for key, words in _DOUBLE_WORDS.items()
}
_QUOTES = {"fr": ("«", "»"), "en": ("“", "”")}
_EXCERPT_END = 40


@dataclass(frozen=True)
class _TextBlock:
    """One Block_Text of a file, read-only.

    Attributes:
        element: The Mixed_Content_Element rooting the block.
        line: Its source line.
        key: Registry key of the block's Element_Language, or None.
        text: The tracked characters, sentinels included.
        langs: Language key of each character, or None.
    """

    element: LxmlElement
    line: int | None
    key: str | None
    text: str
    langs: tuple[str | None, ...]

    def plain(self) -> str:
        """Return the text without the Protected_Element and ``br`` sentinels."""
        return self.text.translate(_SENTINELS)

    def masked(self, key: str) -> str:
        """Return the text with every character not in language ``key`` masked."""
        return "".join(
            c if lang == key else _MASK
            for c, lang in zip(self.text, self.langs, strict=True)
        )

    def languages(self) -> list[str]:
        """Return the language keys present in the block, sorted."""
        return sorted({lang for lang in self.langs if lang is not None})


def _blocks(tree: LxmlElementTree) -> list[_TextBlock]:
    """Collect the Block_Texts of a document, in order."""
    found: list[_TextBlock] = []

    def collect(element: LxmlElement, lang: str | None) -> bool:
        """Record one Block_Text; never reports a change."""
        block = typographer.collect_block(element, lang)
        found.append(
            _TextBlock(
                element,
                element.sourceline,
                rule_key(lang),
                block.text.text,
                tuple(meta.lang for meta in block.text.meta),
            )
        )
        return False

    typographer.walk_blocks(tree.getroot(), None, collect)
    return found


def _files(project: LoadedProject) -> Iterator[tuple[Path, LxmlElementTree]]:
    """Yield the parsed spine files that are not Ignored_Files."""
    for _idref, path in project.spine:
        tree = project.trees.get(path)
        if tree is not None and not semanticator.is_ignored(tree):
            yield path, tree


def _message(
    project: LoadedProject,
    code: str,
    severity: str,
    path: Path,
    line: int | None,
    excerpts: tuple[Excerpt, ...],
    **fields: str,
) -> LintMessage:
    """Build a Lint_Message with its translated text."""
    text = _(code, project.ns).format(path=path.name, **fields)
    return LintMessage(code, severity, path, line, text, excerpts)  # type: ignore[arg-type]


def _per_block(
    project: LoadedProject,
    code: str,
    severity: str,
    problem: Callable[[_TextBlock], dict[str, str] | None],
) -> list[LintMessage]:
    """Emit one message per Block_Text where ``problem`` returns format fields."""
    messages: list[LintMessage] = []
    for path, tree in _files(project):
        for block in _blocks(tree):
            fields = problem(block)
            if fields is not None:
                excerpt = Excerpt(block.plain().strip(), block.line)
                messages.append(
                    _message(
                        project, code, severity, path, block.line, (excerpt,), **fields
                    )
                )
    return messages


def _has_language(root: LxmlElement) -> bool:
    """Tell whether the root declares a non-blank language."""
    return any((root.get(name) or "").strip(" \t\r\n") for name in (XML_LANG, "lang"))


@check("t-001")
def t_001(project: LoadedProject) -> list[LintMessage]:
    """Emit ``t-001`` when ``typogrify`` would change a file."""
    messages: list[LintMessage] = []
    for path, tree in _files(project):
        if not _has_language(tree.getroot()):
            continue
        fixed = copy.deepcopy(tree)
        if not typographer.typogrify_tree(fixed, path=path, quotes=True):
            continue
        excerpts: tuple[Excerpt, ...] = ()
        line = None
        for before, after in zip(_blocks(tree), _blocks(fixed), strict=False):
            if before.text != after.text:
                line = before.line
                excerpts = (
                    Excerpt(before.plain(), line),
                    Excerpt(after.plain(), line),
                )
                break
        messages.append(_message(project, "t-001", "error", path, line, excerpts))
    return messages


@check("t-002")
def t_002(project: LoadedProject) -> list[LintMessage]:
    """Emit ``t-002`` for a doubled ``, ; : !`` or exactly two ``.``."""
    return _per_block(
        project,
        "t-002",
        "error",
        lambda b: (
            {}
            if any(_REPEATED_PUNCTUATION.search(b.masked(k)) for k in b.languages())
            else None
        ),
    )


def _unbalanced_quotes(block: _TextBlock) -> dict[str, str] | None:
    """Return ``{}`` if a registered quote pair is unbalanced in the block."""
    for key, (opening, closing) in _QUOTES.items():
        text = block.masked(key)
        if text.count(opening) != text.count(closing):
            return {}
    return None


@check("t-003")
def t_003(project: LoadedProject) -> list[LintMessage]:
    """Emit ``t-003`` for unbalanced ``« »`` (fr) or ``“ ”`` (en)."""
    return _per_block(project, "t-003", "review", _unbalanced_quotes)


def _doubled_word(block: _TextBlock) -> dict[str, str] | None:
    """Return the first doubled word of the block, as ``{"word": ...}``."""
    for key in block.languages():
        found = _DOUBLE_WORD_RE[key].search(block.masked(key))
        if found:
            return {"word": found.group(1)}
    return None


@check("y-001")
def y_001(project: LoadedProject) -> list[LintMessage]:
    """Emit ``y-001`` for a doubled ``a the and ...`` / ``le la les ...``."""
    return _per_block(project, "y-001", "error", _doubled_word)


@check("y-002")
def y_002(project: LoadedProject) -> list[LintMessage]:
    """Emit ``y-002`` for a paragraph that does not end like a sentence."""
    messages: list[LintMessage] = []
    for path, tree in _files(project):
        for block in _blocks(tree):
            if block.key is None or localname(block.element) != "p":
                continue
            text = block.plain().rstrip(" \t\r\n")
            if text and text[-1] not in _END_CHARS:
                excerpt = Excerpt(text[-_EXCERPT_END:], block.line)
                messages.append(
                    _message(project, "y-002", "review", path, block.line, (excerpt,))
                )
    return messages
