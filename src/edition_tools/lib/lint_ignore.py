# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Ignore_File support of the ``lint`` and ``build`` commands.

Adapted from the ``se-lint-ignore.xml`` handling of Standard Ebooks tools
(``se/se_epub_lint.py``), under the Classiques Libres names and codes.
"""

import fnmatch
import logging
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path

from edition_tools.i18n import I18n
from edition_tools.lib.cleaner import parse_markup
from edition_tools.lib.errors import CleanError
from edition_tools.lib.files import read_text
from edition_tools.lib.linter import LintMessage

_logger = logging.getLogger(__name__)
t = I18n("lint", None)
_ = t.gettranslation

IGNORE_FILE_NAME = "lint-ignore.xml"


def lint_with_ignore(
    directory: Path, *, codes: frozenset[str], allow: list[str], skip: bool, ns: str
) -> list[LintMessage]:
    """Lint a project, applying its ignore file and allowed codes when requested."""
    from edition_tools.lib import linter, opf_project

    messages = linter.lint_project(directory, ns=ns)
    if skip:
        return messages
    rules, extra = load_ignore_file(directory, known_codes=codes, ns=ns)
    content_dir = opf_project.load_project(directory, ns=ns).content_dir
    kept, unused = apply_ignore_rules(
        messages, rules, allow=allow, content_dir=content_dir, ns=ns
    )
    return kept + extra + unused


@dataclass(frozen=True)
class IgnoreRule:
    """One ``ignore`` element of the Ignore_File.

    Attributes:
        file_pattern: The ``path`` of the enclosing ``file`` element.
        code: The Lint_Code to silence.
        source_path: The Ignore_File, for the ``i-`` messages.
    """

    file_pattern: str
    code: str
    source_path: Path


def _error(code: str, path: Path, text: str) -> LintMessage:
    """Build an ``i-`` message (always an Error)."""
    return LintMessage(code=code, severity="error", path=path, text=text)


def load_ignore_file(
    directory: Path, *, known_codes: Collection[str], ns: str = "lint"
) -> tuple[list[IgnoreRule], list[LintMessage]]:
    """Read ``lint-ignore.xml`` at the root of a project (Requirements 4.4, 4.5, 4.7).

    Args:
        directory: The Project_Directory.
        known_codes: Every known Lint_Code.
        ns: The locale namespace of the message texts.

    Returns:
        The usable Ignore_Rules and the ``i-002``, ``i-003`` and ``i-004`` messages.
        A file with an ``i-002`` error gives no rule; a ``file`` element with an
        ``i-003`` error gives none of its rules. An absent file gives neither.
    """
    path = directory / IGNORE_FILE_NAME
    if not path.is_file():
        return [], []
    try:
        text, _data = read_text(path, ns=ns)
        root = parse_markup(text, path=path, ns=ns).getroot()
    except CleanError as error:
        return [], [
            _error("i-002", path, _("i-002", ns).format(path=path.name, reason=error))
        ]
    if root.tag != "lint-ignore":
        reason = _("ignore.cause.root", ns)
        return [], [
            _error("i-002", path, _("i-002", ns).format(path=path.name, reason=reason))
        ]
    ignores = list(root.iter("ignore"))
    for ignore in ignores:
        code = ignore.findtext("code")
        if code is None or code.strip() not in known_codes:
            reason = _("ignore.cause.code", ns)
            text = _("i-002", ns).format(path=path.name, reason=reason)
            return [], [_error("i-002", path, text)]
    if not ignores:
        return [], [_error("i-004", path, _("i-004", ns).format(path=path.name))]
    rules: list[IgnoreRule] = []
    messages: list[LintMessage] = []
    for file_element in root.findall("file"):
        pattern = (file_element.get("path") or "").strip()
        if pattern in ("", "*"):
            text = _("i-003", ns).format(pattern=pattern)
            messages.append(_error("i-003", path, text))
            continue
        for ignore in file_element.findall("ignore"):
            code = ignore.findtext("code")
            assert code is not None
            rules.append(IgnoreRule(pattern, code.strip(), path))
    return rules, messages


def _matcher(pattern: str) -> re.Pattern[str]:
    """Compile a ``path`` pattern where only ``*`` and ``?`` are wildcards."""
    # fnmatch also reads "[seq]"; the Ignore_File does not, so escape "[".
    return re.compile(fnmatch.translate(pattern.replace("[", "[[]")))


def apply_ignore_rules(
    messages: Iterable[LintMessage],
    rules: Iterable[IgnoreRule],
    *,
    allow: Collection[str],
    content_dir: Path | None = None,
    ns: str = "lint",
) -> tuple[list[LintMessage], list[LintMessage]]:
    """Drop the messages silenced by Ignore_Rules (Requirements 4.1, 4.3, 4.6, 4.8).

    Args:
        messages: The Lint_Messages of one project.
        rules: The usable Ignore_Rules.
        allow: Lint_Codes never dropped, and whose rules are never reported unused.
        content_dir: The Content_Directory; message paths under it are made
            relative to it before matching. Paths outside it never match.
        ns: The locale namespace of the message texts.

    Returns:
        The kept messages, in their original order, and one ``i-001`` message per
        rule that dropped nothing. Messages from ``load_ignore_file`` are not
        touched here; the caller adds them.
    """
    rules = list(rules)
    matchers = [_matcher(rule.file_pattern) for rule in rules]
    used = [False] * len(rules)
    kept: list[LintMessage] = []
    for message in messages:
        if message.code.startswith("i-") or message.code in allow:
            kept.append(message)
            continue
        relative = _relative(message.path, content_dir)
        hits = [
            index
            for index, rule in enumerate(rules)
            if relative is not None
            and rule.code == message.code
            and matchers[index].match(relative)
        ]
        for index in hits:
            used[index] = True
        if not hits:
            kept.append(message)
    unused = [
        _error(
            "i-001",
            rule.source_path,
            _("i-001", ns).format(code=rule.code, pattern=rule.file_pattern),
        )
        for rule, was_used in zip(rules, used, strict=True)
        if not was_used and rule.code not in allow
    ]
    return kept, unused


def _relative(path: Path | None, content_dir: Path | None) -> str | None:
    """Return a message path as a Content_Directory-relative POSIX string."""
    if path is None:
        return None
    if content_dir is None:
        return path.as_posix()
    try:
        return path.relative_to(content_dir).as_posix()
    except ValueError:
        return None
