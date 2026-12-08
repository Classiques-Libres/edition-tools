# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for edition_tools.lib.lint_checks.typography.

Feature: lint-and-build-commands, Properties 8 and 14.
"""

import copy
from collections.abc import Callable
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.cleaner import parse_markup
from edition_tools.lib.lint_checks import typography
from edition_tools.lib.linter import LintMessage, LoadedProject
from edition_tools.lib.typographer import typogrify_tree

PATH = Path("chapter.xhtml")
NS = "http://www.w3.org/1999/xhtml"

# Vowel-free words can never be a doubled stop word or hit a typography rule.
word = st.text("bcdfg", min_size=3, max_size=6)
lang = st.sampled_from(["fr", "en", "fr-FR", "en-US"])
dirty_text = st.lists(
    st.one_of(
        st.text("abcéà XIe0\"'-:;!?.,«»\u00a0", max_size=5),
        st.sampled_from(["1er", "N° 5", "etc...", " -- ", "l'eau", '"oui"', "Mr."]),
    ),
    max_size=6,
).map("".join)


def _project(body: str, language: str | None) -> LoadedProject:
    """Build a LoadedProject holding one spine file (module-local helper)."""
    attr = f' xml:lang="{language}"' if language else ""
    markup = (
        f'<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="{NS}"{attr}>\n'
        "\t<head>\n\t\t<title>t</title>\n\t</head>\n\t<body>\n\t\t<section>\n"
        f"\t\t\t{body}\n\t\t</section>\n\t</body>\n</html>\n"
    )
    tree = parse_markup(markup, path=PATH, ns="lint")
    return LoadedProject(
        project=None,  # type: ignore[arg-type]
        files=(PATH,),
        texts={PATH: markup},
        trees={PATH: tree},
        book_language=None,
        css_classes=frozenset(),
        spine=(("chapter", PATH),),
    )


def _codes(
    check: Callable[[LoadedProject], list[LintMessage]],
    body: str,
    language: str | None = "fr",
) -> list[str]:
    """Run one check on a one-paragraph file and return the emitted codes."""
    return [m.code for m in check(_project(body, language))]


# Feature: lint-and-build-commands, Property 8: `t-001` agrees with `typogrify_tree`
@settings(max_examples=150)
@given(text=dirty_text, language=st.one_of(st.none(), lang))
def test_t001_agrees_with_typogrify_tree(text: str, language: str | None):
    """t-001 fires exactly when typogrify would change a file with a language."""
    project = _project(f"<p>{text}</p>", language)
    changed = False
    if language:
        fixed = copy.deepcopy(project.trees[PATH])
        changed = typogrify_tree(fixed, path=PATH, quotes=True)
    assert [m.code for m in typography.t_001(project)] == (["t-001"] if changed else [])


# Feature: lint-and-build-commands, Property 14: Typography checks fire on defect
@settings(max_examples=150)
@given(
    words=st.lists(word, min_size=2, max_size=6),
    mark=st.sampled_from([",", ";", ":", "!", "."]),
    at=st.integers(0, 5),
    defect=st.booleans(),
    language=lang,
)
def test_t002_repeated_punctuation(
    words: list[str], mark: str, at: int, defect: bool, language: str
):
    """t-002 fires on a doubled ``, ; : !`` or exactly two dots, not on three."""
    i = at % len(words)
    words = list(words)
    words[i] += mark * 2 if defect else mark if mark != "." else "..."
    assert _codes(typography.t_002, f"<p>{' '.join(words)} bcd.</p>", language) == (
        ["t-002"] if defect else []
    )


# Feature: lint-and-build-commands, Property 14: Typography checks fire on defect
@settings(max_examples=150)
@given(
    words=st.lists(word, min_size=1, max_size=4),
    extra=st.integers(0, 2),
    use_closing=st.booleans(),
    key=st.sampled_from(["fr", "en"]),
)
def test_t003_quote_balance(words: list[str], extra: int, use_closing: bool, key: str):
    """t-003 fires exactly when the language's quote pair is unbalanced."""
    opening, closing = ("«", "»") if key == "fr" else ("“", "”")
    body = " ".join(words)
    text = f"{opening * extra}{body}{closing * extra}"
    unbalanced = opening if use_closing is False else closing
    if extra:
        text += unbalanced
    assert _codes(typography.t_003, f"<p>{text}.</p>", key) == (
        ["t-003"] if extra else []
    )


# Feature: lint-and-build-commands, Property 14: Typography checks fire on defect
@settings(max_examples=150)
@given(
    before=st.lists(word, max_size=2),
    after=st.lists(word, max_size=2),
    key=st.sampled_from(["fr", "en"]),
    defect=st.booleans(),
    stop=st.data(),
)
def test_y001_doubled_word(
    before: list[str], after: list[str], key: str, defect: bool, stop: st.DataObject
):
    """y-001 fires on a doubled stop word and not on two different ones."""
    stops = ("le", "la", "de", "du") if key == "fr" else ("the", "and", "of", "or")
    first = stop.draw(st.sampled_from(stops))
    second = (
        first
        if defect
        else stop.draw(st.sampled_from(stops).filter(lambda w: w != first))
    )
    text = " ".join([*before, first, second, *after])
    assert _codes(typography.y_001, f"<p>{text}.</p>", key) == (
        ["y-001"] if defect else []
    )


# Feature: lint-and-build-commands, Property 14: Typography checks fire on defect
@settings(max_examples=150)
@given(
    words=st.lists(word, min_size=1, max_size=4),
    end=st.sampled_from([*".!?…:;,»”’)]", "x", "é", "1"]),  # noqa: RUF001
    language=st.one_of(st.none(), lang),
)
def test_y002_paragraph_end(words: list[str], end: str, language: str | None):
    """y-002 fires exactly on a paragraph in a known language without a final mark."""
    body = f"<p>{' '.join(words)}{end}</p>"
    expected = ["y-002"] if language and end in "xé1" else []
    assert _codes(typography.y_002, body, language) == expected
