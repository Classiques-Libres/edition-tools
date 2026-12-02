# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests of the Ignore_File support (``lib/lint_ignore``)."""

from pathlib import Path

from classiques_libres_tools.lib.lint_ignore import (
    IgnoreRule,
    apply_ignore_rules,
    load_ignore_file,
)
from classiques_libres_tools.lib.linter import LintMessage

KNOWN = {"f-001", "s-001", "i-001"}
SRC = Path("/p/src")


def _msg(code: str, name: str) -> LintMessage:
    """Build a message about ``name`` in the Content_Directory."""
    return LintMessage(code=code, severity="error", path=SRC / "text" / name)


def _load(tmp_path: Path, xml: str):
    """Write ``lint-ignore.xml`` and load it."""
    (tmp_path / "lint-ignore.xml").write_text(xml, encoding="utf-8")
    return load_ignore_file(tmp_path, known_codes=KNOWN)


def test_absent_file_gives_nothing(tmp_path: Path) -> None:
    """No Ignore_File means no rule and no message."""
    assert load_ignore_file(tmp_path, known_codes=KNOWN) == ([], [])


def test_valid_file_and_i003(tmp_path: Path) -> None:
    """A valid rule loads; a ``*`` or empty path gives i-003 and no rule."""
    rules, messages = _load(
        tmp_path,
        "<lint-ignore>"
        '<file path="text/*.xhtml"><ignore><code>s-001</code></ignore></file>'
        '<file path="*"><ignore><code>f-001</code></ignore></file>'
        '<file path=""><ignore><code>f-001</code></ignore></file>'
        "</lint-ignore>",
    )
    assert [(r.file_pattern, r.code) for r in rules] == [("text/*.xhtml", "s-001")]
    assert [m.code for m in messages] == ["i-003", "i-003"]


def test_i002_and_i004(tmp_path: Path) -> None:
    """Broken XML, wrong root or unknown code give i-002; no ignore gives i-004."""
    for xml in (
        "<lint-ignore>",
        "<other/>",
        (
            '<lint-ignore><file path="a"><ignore><code>zz</code></ignore></file>'
            "</lint-ignore>"
        ),
        '<lint-ignore><file path="a"><ignore/></file></lint-ignore>',
    ):
        rules, messages = _load(tmp_path, xml)
        assert rules == []
        assert [m.code for m in messages] == ["i-002"]
    rules, messages = _load(tmp_path, "<lint-ignore/>")
    assert rules == []
    assert [m.code for m in messages] == ["i-004"]


def test_apply_drops_matching_and_reports_unused() -> None:
    """Wildcards match, allow keeps, i- messages stay, unused rules give i-001."""
    source = Path("/p/lint-ignore.xml")
    rules = [
        IgnoreRule("text/chapter-?.xhtml", "s-001", source),
        IgnoreRule("text/none.xhtml", "f-001", source),
        IgnoreRule("text/*", "i-001", source),
    ]
    messages = [
        _msg("s-001", "chapter-1.xhtml"),
        _msg("s-001", "chapter-10.xhtml"),
        _msg("i-001", "chapter-1.xhtml"),
    ]
    kept, extra = apply_ignore_rules(messages, rules, allow=[], content_dir=SRC)
    assert kept == messages[1:]
    assert [(m.code, m.path) for m in extra] == [("i-001", source)] * 2
    kept, extra = apply_ignore_rules(
        messages, rules, allow=["s-001", "f-001"], content_dir=SRC
    )
    assert kept == messages
    assert len(extra) == 1  # only the rule for the i- code is unused and not allowed
