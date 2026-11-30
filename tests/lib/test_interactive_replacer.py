# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property and example tests for classiques_libres_tools.lib.interactive_replacer."""

import functools
import io
import operator
import re
from collections.abc import Callable

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from classiques_libres_tools.lib.errors import InteractiveReplaceError
from classiques_libres_tools.lib.interactive_replacer import (
    ANSI,
    apply_decisions,
    compile_pattern,
    decide,
    markers_for,
    read_answer,
    render_match,
    write_out,
)
from classiques_libres_tools.lib.interactive_replacer import (
    TEXT as TEXT_MARKERS,
)

# Pattern atoms: no capturing group inside, so group numbers follow piece order.
_ATOMS = ("a", "b", "é", " ", r"\n", "\u00a0", "[ab]", "[^a]", r"\s", r"\w", ".")
# Pieces that need no atom; several of them match the empty string.
_FIXED = ("^", "$", r"(?<=a)", r"\b", "(?:a|b)", "(?:a|)", "(?:)")
_QUANTIFIERS = ("*", "+", "?", "*?")
_FLAGS = (re.DOTALL, re.IGNORECASE, re.MULTILINE)

# Template literals: no digit, so a following ``\N`` reference is never ambiguous.
_TEMPLATE_LITERALS = ("X", "é", " ", "-", r"\n", r"\\")

# Small alphabet with the pattern literals, line breaks and protected spaces.
TEXT = st.text(
    alphabet=st.sampled_from(
        ["a", "b", "é", "É", "A", " ", "\n", "\r", "\u00a0", "\u202f", "x"]
    ),
    max_size=40,
)


@st.composite
def pattern_and_template(draw: st.DrawFn) -> tuple[str, str, re.RegexFlag]:
    r"""Build a valid ``(regex, template, flags)`` triple.

    The regex is a sequence of pieces (atoms, quantified atoms, numbered, named
    and optional groups, anchors, a lookbehind, empty-matching alternations),
    possibly split by a top-level alternation. The template only references
    groups the regex defines (``\N``, ``\g<N>``, ``\g<name>``, ``\g<0>``).

    Args:
        draw: The Hypothesis draw function.

    Returns:
        The regex, the template and the ``re`` flags.
    """
    pieces: list[str] = []
    groups = 0
    names: list[str] = []
    for _ in range(draw(st.integers(1, 5))):
        kind = draw(
            st.sampled_from(("atom", "quant", "group", "named", "opt", "fixed", "alt"))
        )
        atom = draw(st.sampled_from(_ATOMS))
        if kind == "atom":
            pieces.append(atom)
        elif kind == "quant":
            pieces.append(atom + draw(st.sampled_from(_QUANTIFIERS)))
        elif kind == "fixed":
            pieces.append(draw(st.sampled_from(_FIXED)))
        elif kind == "alt":
            pieces.append("|")
        else:
            groups += 1
            if kind == "named":
                names.append(f"g{groups}")
                pieces.append(f"(?P<g{groups}>{atom})")
            else:
                pieces.append(f"({atom})" + ("?" if kind == "opt" else ""))
    regex = "".join(pieces)

    refs = [r"\g<0>"]
    for n in range(1, groups + 1):
        refs += [f"\\{n}", f"\\g<{n}>"]
    refs += [f"\\g<{name}>" for name in names]
    template = "".join(
        draw(st.lists(st.sampled_from(_TEMPLATE_LITERALS + tuple(refs)), max_size=5))
    )

    chosen = draw(st.sets(st.sampled_from(_FLAGS)))
    flags = functools.reduce(operator.or_, chosen, re.NOFLAG)
    return regex, template, flags


# Feature: interactive-replace-command, Property 1: Accept all equals re.sub
@settings(max_examples=200)
@given(case=pattern_and_template(), text=TEXT)
def test_accept_all_equals_re_sub(
    case: tuple[str, str, re.RegexFlag], text: str
) -> None:
    """Accepting every Match gives the same text as ``Pattern.sub``.

    **Validates: Requirements 6.2, 3.3, 3.5, 3.6**

    Args:
        case: The generated regex, template and flags.
        text: The File_Text.
    """
    regex, template, flags = case
    pattern = compile_pattern(regex, template, flags)
    matches = list(pattern.finditer(text))
    expansions = [m.expand(template) for m in matches]
    accepted = [True] * len(matches)
    assert apply_decisions(text, matches, expansions, accepted) == pattern.sub(
        template, text
    )


# Feature: interactive-replace-command, Property 2: Reject all is the identity
@settings(max_examples=200)
@given(case=pattern_and_template(), text=TEXT)
def test_reject_all_is_identity(case: tuple[str, str, re.RegexFlag], text: str) -> None:
    """Rejecting every Match leaves the File_Text unchanged.

    **Validates: Requirements 6.3**

    Args:
        case: The generated regex, template and flags.
        text: The File_Text.
    """
    regex, template, flags = case
    pattern = compile_pattern(regex, template, flags)
    matches = list(pattern.finditer(text))
    expansions = [m.expand(template) for m in matches]
    rejected = [False] * len(matches)
    assert apply_decisions(text, matches, expansions, rejected) == text


# Feature: interactive-replace-command, Property 3: Only accepted Matches change
@settings(max_examples=200)
@given(case=pattern_and_template(), text=TEXT, data=st.data())
def test_only_accepted_matches_change(
    case: tuple[str, str, re.RegexFlag], text: str, data: st.DataObject
) -> None:
    """Only accepted Matches are replaced; the gaps stay unchanged and in order.

    **Validates: Requirements 6.4, 6.1**

    Args:
        case: The generated regex, template and flags.
        text: The File_Text.
        data: The Hypothesis data object, to draw one Decision per Match.
    """
    regex, template, flags = case
    pattern = compile_pattern(regex, template, flags)
    matches = list(pattern.finditer(text))
    expansions = [m.expand(template) for m in matches]
    accepted = data.draw(
        st.lists(st.booleans(), min_size=len(matches), max_size=len(matches))
    )
    result = apply_decisions(text, matches, expansions, accepted)

    # Independent model: splice from last to first so earlier offsets stay valid.
    expected = text
    for m, expansion, keep in reversed(
        list(zip(matches, expansions, accepted, strict=True))
    ):
        if keep:
            expected = expected[: m.start()] + expansion + expected[m.end() :]
    assert result == expected

    # Walk the output: each gap, then the expansion or the original Match text.
    pos = last = 0
    for m, expansion, keep in zip(matches, expansions, accepted, strict=True):
        for piece in (text[last : m.start()], expansion if keep else m.group()):
            assert result.startswith(piece, pos)
            pos += len(piece)
        last = m.end()
    assert result[pos:] == text[last:]


def _scripted(answers: list[str]) -> tuple[list[int], Callable[[int], str]]:
    """Build an ``ask`` callable that replays answers and records each index asked.

    Args:
        answers: The Answers to give, in order.

    Returns:
        The list of indexes asked (filled as ``ask`` runs) and the ``ask`` callable.
    """
    calls: list[int] = []

    def ask(k: int) -> str:
        """Return the scripted Answer for the Match at index ``k``.

        Args:
            k: The Match index.

        Returns:
            The next scripted Answer.
        """
        calls.append(k)
        return answers[len(calls) - 1]

    return calls, ask


# Feature: interactive-replace-command, Property 4: Settle-the-rest answers equal per-match answers  # noqa: E501
@settings(max_examples=200)
@given(case=pattern_and_template(), text=TEXT, data=st.data())
def test_settle_the_rest_equals_per_match_answers(
    case: tuple[str, str, re.RegexFlag], text: str, data: st.DataObject
) -> None:
    """``a``, ``r`` and ``q`` after ``k`` answers equal ``y``/``n`` for every rest.

    **Validates: Requirements 6.5, 5.3, 5.4, 5.5**

    Args:
        case: The generated regex, template and flags.
        text: The File_Text.
        data: The Hypothesis data object, to draw the count and the Answers.
    """
    regex, template, flags = case
    pattern = compile_pattern(regex, template, flags)
    matches = list(pattern.finditer(text))
    expansions = [m.expand(template) for m in matches]
    # Use the real match count; with no Match, still check decide on its own.
    total = len(matches) or data.draw(st.integers(1, 8))
    k = data.draw(st.integers(0, total - 1))
    prefix = data.draw(st.lists(st.sampled_from("yn"), min_size=k, max_size=k))
    settle = data.draw(st.sampled_from("arq"))

    calls, ask = _scripted([*prefix, settle])
    accepted, stop = decide(total, ask)
    expanded = [*prefix, *["y" if settle == "a" else "n"] * (total - k)]
    _, ask_expanded = _scripted(expanded)
    expected, expected_stop = decide(total, ask_expanded)

    assert accepted == expected == [a == "y" for a in expanded]
    assert expected_stop is None
    assert calls == list(range(k + 1))
    assert stop == ("q" if settle == "q" else None)
    if matches:
        assert apply_decisions(text, matches, expansions, accepted) == (
            apply_decisions(text, matches, expansions, expected)
        )


# --- compile_pattern ---------------------------------------------------------


def test_compile_pattern_bad_regex_reports_reason_and_position() -> None:
    """An invalid Pattern raises with the ``re`` reason and position."""
    with pytest.raises(InteractiveReplaceError) as info:
        compile_pattern("a(b", "", re.NOFLAG)
    message = str(info.value)
    assert "missing ), unterminated subpattern" in message
    assert "position 1" in message


@pytest.mark.parametrize("template", [r"\9", r"\q", r"\g<x>"])
def test_compile_pattern_rejects_bad_template(template: str) -> None:
    r"""A missing group, an unknown escape or an unknown name is rejected.

    Args:
        template: The invalid Replacement_Template.
    """
    with pytest.raises(InteractiveReplaceError, match="invalid replacement template"):
        compile_pattern("(a)", template, re.NOFLAG)


@pytest.mark.parametrize("template", [r"\1", r"\g<1>", r"[\g<0>]"])
def test_compile_pattern_accepts_group_references(template: str) -> None:
    r"""References to existing groups compile.

    Args:
        template: The valid Replacement_Template.
    """
    assert compile_pattern("(a)", template, re.NOFLAG).pattern == "(a)"


# --- render_match ------------------------------------------------------------


def _render(text: str, regex: str, expansion: str) -> str:
    """Render the first Match of ``regex`` in ``text`` with TEXT markers.

    Args:
        text: The File_Text.
        regex: The Pattern.
        expansion: The Expansion to show.

    Returns:
        The rendered lines.
    """
    match = re.search(regex, text)
    assert match is not None
    return render_match(text, match, expansion, index=1, total=2, markers=TEXT_MARKERS)


def test_render_single_line_match() -> None:
    """A one-line Match shows its line with markers, then the replacement."""
    assert _render("x\nabc def ghi\ny", "def", "XYZ") == (
        "line 2 (match 1 of 2)\n-    2 | abc [[def]] ghi\n+    2 | abc [[XYZ]] ghi\n"
    )


def test_render_match_over_two_lines() -> None:
    """A Match spanning a line break shows both lines with their numbers."""
    assert _render("one two\nthree four\n", r"two\nthree", "2-3") == (
        "line 1 (match 1 of 2)\n"
        "-    1 | one [[two\n"
        "-    2 | three]] four\n"
        "+    1 | one [[2-3]] four\n"
    )


def test_render_empty_match() -> None:
    """An empty Match shows empty markers between its neighbours."""
    assert _render("ab", "(?=b)", "X") == (
        "line 1 (match 1 of 2)\n-    1 | a[[]]b\n+    1 | a[[X]]b\n"
    )


def test_render_truncates_long_context_not_the_match() -> None:
    """Context beyond 60 characters is cut with an ellipsis; the Match is whole."""
    match_text = "M" * 80
    text = "a" * 70 + match_text + "b" * 70
    ctx_before = "…" + "a" * 60
    ctx_after = "b" * 60 + "…"
    assert _render(text, "M+", "R") == (
        "line 1 (match 1 of 2)\n"
        f"-    1 | {ctx_before}[[{match_text}]]{ctx_after}\n"
        f"+    1 | {ctx_before}[[R]]{ctx_after}\n"
    )


def test_render_expansion_with_newline_adds_lines() -> None:
    """A newline in the Expansion adds numbered ``+`` lines."""
    assert _render("ab", "a", "x\ny") == (
        "line 1 (match 1 of 2)\n-    1 | [[a]]b\n+    1 | [[x\n+    2 | y]]b\n"
    )


def test_render_shows_protected_spaces_and_tabs() -> None:
    """NBSP, NNBSP and TAB are shown as visible glyphs."""
    assert _render("a\u00a0b\u202fc\td", "b", "B") == (
        "line 1 (match 1 of 2)\n-    1 | a⍽[[b]]⎵c→d\n+    1 | a⍽[[B]]⎵c→d\n"
    )


def test_render_hides_crlf() -> None:
    r"""The ``\r`` of CRLF line endings is not shown, inside or after the Match."""
    assert _render("ab\r\ncd\r\n", "b", "B") == (
        "line 1 (match 1 of 2)\n-    1 | a[[b]]\n+    1 | a[[B]]\n"
    )
    assert _render("ab\r\ncd\r\n", r"b\r\nc", "-") == (
        "line 1 (match 1 of 2)\n-    1 | a[[b\n-    2 | c]]d\n+    1 | a[[-]]d\n"
    )


# --- markers_for -------------------------------------------------------------


class _Tty(io.StringIO):
    """A StringIO that claims to be a terminal."""

    def isatty(self) -> bool:
        """Return True, like a terminal.

        Returns:
            Always True.
        """
        return True


def test_markers_ansi_on_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A terminal without ``NO_COLOR`` gets ANSI reverse video.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
    """
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert markers_for(_Tty()) == ANSI


def test_markers_text_when_not_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-terminal stream gets TEXT markers.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
    """
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert markers_for(io.StringIO()) == TEXT_MARKERS


def test_markers_text_with_no_color(monkeypatch: pytest.MonkeyPatch) -> None:
    """``NO_COLOR`` turns ANSI off even on a terminal.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
    """
    monkeypatch.setenv("NO_COLOR", "1")
    assert markers_for(_Tty()) == TEXT_MARKERS


# --- write_out ---------------------------------------------------------------


def test_write_out_escapes_unencodable_characters() -> None:
    """A character the stream encoding cannot hold is written as an escape."""
    stream = io.TextIOWrapper(io.BytesIO(), encoding="ascii")
    write_out(stream, "a\u2009b")
    assert stream.buffer.getvalue() == b"a\\u2009b"


# --- read_answer -------------------------------------------------------------

PROMPT = "[y] yes, [n] no, [a] all, [r] reject rest, [q] save and quit? "
INVALID = "please answer y, n, a, r or q.\n"


@pytest.mark.parametrize(
    ("given_input", "answer", "invalid_count"),
    [
        ("x\ny\n", "y", 1),
        ("A\n", "a", 0),
        (" R \n", "r", 0),
        ("\nn\n", "n", 1),
        ("", "q", 0),
        ("maybe\n", "q", 1),
    ],
)
def test_read_answer(given_input: str, answer: str, invalid_count: int) -> None:
    """Invalid lines repeat the Prompt; case is ignored; end of input is ``q``.

    Args:
        given_input: The text on the input stream.
        answer: The expected Answer.
        invalid_count: How many invalid lines precede the Answer.
    """
    stdout = io.StringIO()
    assert read_answer(io.StringIO(given_input), stdout) == answer
    assert stdout.getvalue() == PROMPT + (INVALID + PROMPT) * invalid_count
