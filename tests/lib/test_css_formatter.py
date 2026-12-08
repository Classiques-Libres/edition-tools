# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the CSS scanner and formatter."""

import re
from collections.abc import Sequence

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.css_formatter import (
    Comment,
    Item,
    Rule,
    Statement,
    format_css,
    parse_css,
)
from edition_tools.lib.errors import CleanError


def test_parse_css_builds_the_item_tree():
    """Comments, rules, statements and atomic text are scanned as specified."""
    css = (
        '@charset "utf-8";;\n'
        "/* top */\n"
        ':is(h1, h2), [title="a,b;{"] { color: red /* in */; ;\n'
        "  background: url(a;b{}.png) }\n"
        "@media screen { p { margin: 0 } }\n"
    )
    assert parse_css(css) == [
        Statement('@charset "utf-8"'),
        Comment(" top "),
        Rule(
            '\n:is(h1, h2), [title="a,b;{"] ',
            [
                Statement(" color: red /* in */"),
                Statement("\n  background: url(a;b{}.png) "),
            ],
        ),
        Rule("\n@media screen ", [Rule(" p ", [Statement(" margin: 0 ")])]),
    ]


def test_parse_css_keeps_quoted_url_and_escapes():
    """A quoted url() is a string inside parentheses; escapes are atomic."""
    assert parse_css('a { b: url( "x)y" ) \\; }') == [
        Rule("a ", [Statement(' b: url( "x)y" ) \\; ')])
    ]


@pytest.mark.parametrize(
    ("css", "line", "reason"),
    [
        ("a {}\n/* open", 2, "unterminated comment"),
        ('a {\n  content: "x\n";\n}', 2, "unterminated string"),
        ("a { content: 'x", 1, "unterminated string"),
        ("a {}\n\n}", 3, "closing brace"),
        ("a {}\nb {\n  c { d: e; }", 2, "never closed"),
        ("a {}\r\n\r\n/* open", 3, "unterminated comment"),
    ],
)
def test_format_css_errors_name_file_line_and_reason(css: str, line: int, reason: str):
    """Each Req 5.1 error names the file, the start line and the cause."""
    with pytest.raises(CleanError) as excinfo:
        format_css(css, path="core.css")
    message = str(excinfo.value)
    assert f"core.css, line {line}:" in message
    assert reason in message


def test_format_css_writes_the_house_style():
    """Selectors, declarations, comments, at-rules and blank lines follow Req 5."""
    css = (
        '@charset "utf-8";@import url(a.css)  screen;\r\n'
        "/*  top\n*/ h1 ,:is(h2,  h3) ,[title='a,b'] { COLOR : Red\t!  IMPORTANT ;"
        " --My-Var:  A  B; content: 'x  y' /* in */ ; margin:0 }\n"
        "@media  screen {p{margin:0} /* end */}"
    )
    assert format_css(css) == (
        '@charset "utf-8";\n'
        "\n"
        "@import url(a.css) screen;\n"
        "\n"
        "/* top */\n"
        "h1,\n"
        ":is(h2, h3),\n"
        "[title='a,b'] {\n"
        "\tcolor: Red !important;\n"
        "\t--My-Var: A B;\n"
        "\tcontent: 'x  y' /* in */;\n"
        "\tmargin: 0;\n"
        "}\n"
        "\n"
        "@media screen {\n"
        "\tp {\n"
        "\t\tmargin: 0;\n"
        "\t}\n"
        "\n"
        "/* end */\n"
        "}\n"
    )


def test_format_css_separates_nested_rules_from_declarations():
    """A nested rule is its own group; a statement without ':' keeps its text."""
    assert format_css("a { color: red; & b { x: y } foo }") == (
        "a {\n\tcolor: red;\n\n\t& b {\n\t\tx: y;\n\t}\n\n\tfoo;\n}\n"
    )


@pytest.mark.parametrize("css", ["", " \t\r\n ", "/* only */", "a{}"])
def test_format_css_is_idempotent_on_edge_cases(css: str):
    """Edge-case inputs end with one LF and format again to the same text."""
    out = format_css(css)
    assert out.endswith("\n")
    assert not out.endswith("\n\n") or out == "\n"
    assert format_css(out) == out
    assert parse_css(format_css(out)) == parse_css(out)


def test_format_css_whitespace_only_gives_one_lf():
    """Whitespace-only CSS formats to a single LF (Req 5.14)."""
    assert format_css(" \n\t ") == "\n"


@pytest.mark.parametrize(
    ("css", "expected"),
    [
        pytest.param(
            "p { margin-top: 0; margin: 1em; margin-top: 2em }",
            "p {\n\tmargin-top: 0;\n\tmargin: 1em;\n\tmargin-top: 2em;\n}\n",
            id="repeated-property-kept-in-order",
        ),
        pytest.param(
            "a{b:c}\n\n\n\nd{e:f}\n\n",
            "a {\n\tb: c;\n}\n\nd {\n\te: f;\n}\n",
            id="one-blank-line-between-rules",
        ),
        pytest.param(
            "a {\n\n  b: c;\n\n\n  d: e\n\n}",
            "a {\n\tb: c;\n\td: e;\n}\n",
            id="no-blank-line-inside-block",
        ),
        pytest.param(
            "a { /* lead */ color: red; /* mid */ margin: 0; /* tail */ }",
            "a {\n\t/* lead */\n\tcolor: red;\n\t/* mid */\n\tmargin: 0;\n\n"
            "/* tail */\n}\n",
            id="leading-and-trailing-comments",
        ),
        pytest.param(
            "@supports (display: grid) { a { b: c } }",
            "@supports (display: grid) {\n\ta {\n\t\tb: c;\n\t}\n}\n",
            id="supports",
        ),
        pytest.param(
            '@font-face{font-family:"X";src:url(x.woff)}',
            '@font-face {\n\tfont-family: "X";\n\tsrc: url(x.woff);\n}\n',
            id="font-face",
        ),
        pytest.param(
            "@page :first { MARGIN : 1em }",
            "@page :first {\n\tmargin: 1em;\n}\n",
            id="page",
        ),
        pytest.param(
            '@namespace  epub\n  "http://www.idpf.org/2007/ops" ;',
            '@namespace epub "http://www.idpf.org/2007/ops";\n',
            id="namespace",
        ),
        pytest.param(
            'p { content: "«\u00a0"; font-family: a\u00a0b ;margin:0\u00a0 }',
            'p {\n\tcontent: "«\u00a0";\n\tfont-family: a\u00a0b;\n'
            "\tmargin: 0\u00a0;\n}\n",
            id="no-break-space-in-value-kept",
        ),
    ],
)
def test_format_css_examples(css: str, expected: str):
    """Each Req 5 layout rule gives the expected text (Req 5.7 to 5.13)."""
    assert format_css(css) == expected


# CSS generator shared by the idempotence and round-trip properties. Every piece is
# well formed, so the generated text passes the Req 5.1 checks.
_ws = st.text(alphabet=" \t\r\n", max_size=3)
_ws1 = st.text(alphabet=" \t\r\n", min_size=1, max_size=3)
_comment = (
    st.text(alphabet="ab é\t\n*", max_size=8)
    .filter(lambda s: "*/" not in s and not s.endswith("*"))
    .map(lambda s: f"/*{s}*/")
)
_selector = st.sampled_from(
    ["p", "H1", "div > p", "a:hover", ":is(a, b)", ":is(h1,\th2)", '[x="a,b"]', "*"]
)
_selectors = st.lists(st.tuples(_ws, _selector, _ws), min_size=1, max_size=3).map(
    lambda parts: ",".join(a + sel + b for a, sel, b in parts)
)
_name = st.sampled_from(["color", "Margin", "FONT-STYLE", "--custom", "--My-Var"])
_value = st.lists(
    st.sampled_from(
        [
            "red",
            "0",
            "1em",
            '"a; b{}"',
            "'x  y'",
            "url(a;b{}.png)",
            'url( "x)y" )',
            "rgb(1,  2, 3)",
            "/* in */",
        ]
    ),
    min_size=1,
    max_size=3,
).flatmap(lambda words: _ws1.map(lambda sep: sep.join(words)))
_important = st.sampled_from(["", " !important", "!  IMPORTANT", " ! Important"])
_declaration = st.tuples(_ws, _name, _ws, _ws, _value, _ws, _important).map(
    lambda p: f"{p[0]}{p[1]}{p[2]}:{p[3]}{p[4]}{p[5]}{p[6]}"
)


def _body(items: Sequence[tuple[bool, str]], last_semicolon: bool) -> str:
    """Join ``(is_declaration, text)`` items, ending declarations with ``;``.

    The last item's ``;`` is left out unless ``last_semicolon``.
    """
    out: list[str] = []
    for index, (is_decl, item) in enumerate(items):
        is_last = index == len(items) - 1
        out.append(item + (";" if is_decl and (last_semicolon or not is_last) else ""))
    return "".join(out)


_rule = st.tuples(
    _selectors,
    _ws,
    st.lists(
        st.one_of(
            _declaration.map(lambda d: (True, d)), _comment.map(lambda c: (False, c))
        ),
        max_size=4,
    ),
    st.booleans(),
    _ws,
).map(lambda p: f"{p[0]}{{{p[1]}{_body(p[2], p[3])}{p[4]}}}")
_block_item = st.recursive(
    st.one_of(_rule, _comment),
    lambda children: st.tuples(
        _ws1,
        st.sampled_from(["screen", "print", "(min-width: 30em)"]),
        _ws,
        st.lists(st.tuples(_ws, children), max_size=3),
    ).map(lambda p: f"@media{p[0]}{p[1]}{p[2]}{{{''.join(a + b for a, b in p[3])}}}"),
    max_leaves=6,
)
_at_statement = st.sampled_from(
    ['@charset "utf-8";', "@import url(a.css)  screen;", "@IMPORT 'b.css';"]
)
css_texts = st.tuples(
    st.lists(st.tuples(_ws, _at_statement), max_size=2),
    st.lists(st.tuples(_ws, _block_item), max_size=4),
    _ws,
).map(lambda p: "".join(a + b for a, b in p[0] + p[1]) + p[2])


# Feature: clean-command, Property 2: CSS idempotence
@settings(max_examples=100)
@given(css=css_texts)
def test_property_format_css_is_idempotent(css: str):
    """Formatting the formatted CSS again returns it unchanged, without error.

    **Validates: Requirements 6.5, 5.2, 5.4, 5.8, 5.9, 5.11, 5.12, 9.3, 9.9**
    """
    once = format_css(css)
    assert format_css(once) == once


# Test-side canonical form, written independently of the formatter's helpers.
_CANON_ATOMIC = re.compile(r"/\*.*?\*/|\"[^\"]*\"|'[^']*'|url\([^)\"']*\)", re.DOTALL)
_CANON_IMPORTANT = re.compile(r"!\s*important\s*$", re.IGNORECASE)


def _canon_spans(text: str) -> list[tuple[str, bool]]:
    """Cut text into ``(chunk, is_atomic)`` pairs (strings, comments, ``url()``)."""
    spans: list[tuple[str, bool]] = []
    pos = 0
    for match in _CANON_ATOMIC.finditer(text):
        spans += [(text[pos : match.start()], False), (match.group(), True)]
        pos = match.end()
    return [*spans, (text[pos:], False)]


def _canon_collapse(text: str) -> str:
    """Collapse whitespace runs outside atomic text to one space and strip."""
    return "".join(
        chunk if atomic else re.sub(r"[ \t\r\n]+", " ", chunk)
        for chunk, atomic in _canon_spans(text)
    ).strip(" ")


def _canon_split(text: str, sep: str, *, first: bool = False) -> list[str]:
    """Split at ``sep`` outside atomic text, parentheses and brackets."""
    parts: list[str] = []
    start, pos, depth = 0, 0, 0
    for chunk, atomic in _canon_spans(text):
        if not atomic:
            for offset, char in enumerate(chunk):
                depth += (char in "([") - (char in ")]")
                if char == sep and depth == 0 and not (first and parts):
                    parts.append(text[start : pos + offset])
                    start = pos + offset + 1
        pos += len(chunk)
    return [*parts, text[start:]]


def _canon(items: list[Item]) -> list[tuple[object, ...]]:
    """Map a parse tree to a comparable canonical form (Property 6)."""
    out: list[tuple[object, ...]] = []
    for item in items:
        if isinstance(item, Comment):
            out.append(("comment", item.text.strip(" \t\r\n")))
        elif isinstance(item, Rule):
            prelude = _canon_collapse(item.prelude)
            selectors = (
                [prelude]
                if prelude.startswith("@")
                else [_canon_collapse(s) for s in _canon_split(prelude, ",")]
            )
            out.append(("rule", selectors, _canon(item.children)))
        else:
            text = _canon_collapse(item.text)
            parts = _canon_split(text, ":", first=True)
            if text.startswith("@") or len(parts) == 1:
                out.append(("statement", text))
                continue
            name = _canon_collapse(parts[0])
            name = name if name.startswith("--") else name.lower()
            value = _canon_collapse(parts[1])
            important = bool(match := _CANON_IMPORTANT.search(value))
            if match:
                value = _canon_collapse(value[: match.start()])
            out.append(("declaration", name, value, important))
    return out


# Feature: clean-command, Property 6: CSS round trip
@settings(max_examples=100)
@given(css=css_texts)
def test_property_format_css_round_trips(css: str):
    """Formatting keeps every rule, selector, declaration and comment, in order.

    **Validates: Requirements 6.6, 6.7, 5.3, 5.5, 5.7, 5.10, 9.5, 9.9**
    """
    out = format_css(css)
    normalized = css.replace("\r\n", "\n").replace("\r", "\n")
    assert _canon(parse_css(out)) == _canon(parse_css(normalized))
    assert out.endswith("\n")
    assert out == "\n" or not out.endswith("\n\n")
