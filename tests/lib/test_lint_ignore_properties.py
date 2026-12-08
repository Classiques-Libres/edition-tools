# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property test of the Ignore_Rules filtering (``lib/lint_ignore``)."""

from functools import cache
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.lint_ignore import IgnoreRule, apply_ignore_rules
from edition_tools.lib.linter import LintMessage

SRC = Path("/p/src")
SOURCE = Path("/p/lint-ignore.xml")
CODES = ["f-001", "s-001", "t-001", "i-001"]
NAMES = ["text/a.xhtml", "text/ab.xhtml", "text/b.xhtml", "css/core.css", "x"]
PATTERNS = [*NAMES, "text/*", "text/?.xhtml", "*.css", "t*t/a?.xhtml", "none"]


@cache
def _glob(pattern: str, name: str) -> bool:
    """Independent oracle: ``*`` matches any run, ``?`` any one character."""
    if not pattern:
        return not name
    head = pattern[0]
    if head == "*":
        return any(_glob(pattern[1:], name[i:]) for i in range(len(name) + 1))
    if not name:
        return False
    return head in ("?", name[0]) and _glob(pattern[1:], name[1:])


messages_st = st.lists(
    st.builds(
        LintMessage,
        code=st.sampled_from(CODES),
        severity=st.just("error"),
        path=st.sampled_from(NAMES).map(lambda n: SRC / n),
        text=st.sampled_from(["", "one", "two"]),
    ),
    max_size=8,
)
rules_st = st.lists(
    st.builds(
        IgnoreRule,
        file_pattern=st.sampled_from(PATTERNS),
        code=st.sampled_from(CODES),
        source_path=st.just(SOURCE),
    ),
    max_size=6,
)


# Feature: lint-and-build-commands, Property 4: Ignore filtering matches exactly
# the rules that apply
@settings(max_examples=200)
@given(messages_st, rules_st, st.sets(st.sampled_from(CODES)))
def test_ignore_filtering_matches_exactly_the_rules_that_apply(
    messages: list[LintMessage], rules: list[IgnoreRule], allow: set[str]
) -> None:
    """**Validates: Requirements 4.1, 4.3, 4.6**."""

    def hits(message: LintMessage) -> list[int]:
        if message.code.startswith("i-") or message.code in allow:
            return []
        assert message.path is not None
        name = message.path.relative_to(SRC).as_posix()
        return [
            i
            for i, r in enumerate(rules)
            if r.code == message.code and _glob(r.file_pattern, name)
        ]

    kept, extra = apply_ignore_rules(messages, rules, allow=allow, content_dir=SRC)

    assert kept == [m for m in messages if not hits(m)]
    used = {i for m in messages for i in hits(m)}
    expected = [r for i, r in enumerate(rules) if i not in used and r.code not in allow]
    assert len(extra) == len(expected)
    assert all(m.code == "i-001" and m.path == SOURCE for m in extra)
    for message, rule in zip(extra, expected, strict=True):
        assert rule.code in message.text
        assert rule.file_pattern in message.text
