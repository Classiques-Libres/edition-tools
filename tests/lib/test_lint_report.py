# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests of the Report format and ordering (``lib/lint_report``)."""

from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.lint_report import format_messages
from edition_tools.lib.linter import Excerpt, LintMessage

_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cc", "Cs", "Zl", "Zp")),
    max_size=20,
)
_NAME = st.text(alphabet="abcdef-", min_size=1, max_size=4)


def _path(directory: str, name: str) -> Path:
    return Path(directory) / name


_PATHS = st.none() | st.builds(_path, st.sampled_from(["a", "b", "c"]), _NAME)
_LINES = st.none() | st.integers(min_value=0, max_value=50)
_EXCERPTS = st.builds(Excerpt, text=_TEXT, line=_LINES)
_MESSAGES = st.builds(
    LintMessage,
    code=st.sampled_from(["f-001", "f-002", "s-001", "t-003"]),
    severity=st.sampled_from(["error", "review"]),
    path=_PATHS,
    line=_LINES,
    text=_TEXT,
    excerpts=st.lists(_EXCERPTS, max_size=3).map(tuple),
)

_LABELS = {"error": "[Error]", "review": "[Manual Review]"}


# Feature: lint-and-build-commands, Property 2: Report line format
@settings(max_examples=100)
@given(_MESSAGES)
def test_report_line_format(message: LintMessage):
    """Validates: Requirements 2.1, 2.2. One message renders its documented lines."""
    lines = format_messages([message]).split("\n")
    parts = [message.code, _LABELS[message.severity]]
    if message.path is not None:
        parts.append(message.path.name)
    parts.append(message.text)
    expected = [" ".join(parts)]
    for excerpt in message.excerpts:
        prefix = "" if excerpt.line is None else f"Line {excerpt.line}: "
        expected.append(f"\t{prefix}{excerpt.text}")
    assert lines == expected


def _reference_key(message: LintMessage) -> tuple[str, int, str]:
    """Return the ordering key of the design, as an independent oracle."""
    path = "" if message.path is None else str(message.path)
    line = message.line if message.line is not None else -1
    return (path, line, message.code)


# Feature: lint-and-build-commands, Property 3: Report ordering is a total, stable sort
@settings(max_examples=100)
@given(st.lists(_MESSAGES, max_size=8))
def test_report_ordering_is_total_and_stable(messages: list[LintMessage]):
    """Validates: Requirements 2.3, 3.5. Output is key-sorted, stable and repeatable."""
    expected = "\n".join(
        format_messages([m]) for m in sorted(messages, key=_reference_key)
    )
    output = format_messages(messages)
    assert output == expected
    assert format_messages(messages) == output
    assert format_messages(list(messages)) == output
