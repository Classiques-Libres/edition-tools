# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests of the semantic checks ``s-001`` to ``s-011``.

The file is named ``test_lint_semantics`` (not ``test_semantics``) because
``tests/lib/test_semantics.py`` already exists and the test directories have no
``__init__.py``: two modules with one basename would clash.
"""

import copy
from collections.abc import Callable
from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree

from classiques_libres_tools.lib import opf_project
from classiques_libres_tools.lib.lint_checks import semantics as sem
from classiques_libres_tools.lib.linter import LintMessage, LoadedProject
from classiques_libres_tools.lib.semanticator import semanticate_tree
from classiques_libres_tools.lib.semantics import ROMAN

CONTENT = Path("/book/src/epub")
PAGE = CONTENT / "a.xhtml"
OPF = (
    '<package xmlns="http://www.idpf.org/2007/opf" version="3.0">'
    "<metadata/><manifest>"
    '<item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>'
    '</manifest><spine><itemref idref="a"/></spine></package>'
)
PAGE_TEMPLATE = (
    '<html xmlns="http://www.w3.org/1999/xhtml" '
    'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="fr">'
    "<head>{head}</head><body{body_attrs}>{body}</body></html>"
)
GOOD_HEAD = "<title>Titre</title>"
GOOD_BODY = '<section id="ok"><p>Texte</p></section>'

WORD = st.text(alphabet="abcdefghij", min_size=1, max_size=6)
COMMON_SETTINGS = settings(max_examples=100, deadline=None)


def _loaded(page: str) -> LoadedProject:
    """Return an in-memory LoadedProject whose only spine file is ``page``."""
    metadata = etree.ElementTree(etree.fromstring(OPF))
    project = opf_project.Project(
        directory=Path("/book"),
        metadata_path=CONTENT / "content.opf",
        metadata_tree=metadata,
        content_dir=CONTENT,
    )
    return LoadedProject(
        project=project,
        files=(PAGE,),
        texts={},
        trees={PAGE: etree.ElementTree(etree.fromstring(page))},
        book_language="fr",
        css_classes=frozenset(),
        spine=(("a", PAGE),),
    )


def _page(
    *, head: str = GOOD_HEAD, body: str = GOOD_BODY, body_attrs: str = ""
) -> LoadedProject:
    """Return a loaded project holding one page built from the given parts."""
    return _loaded(PAGE_TEMPLATE.format(head=head, body=body, body_attrs=body_attrs))


def _count(
    check: Callable[[LoadedProject], list[LintMessage]], loaded: LoadedProject
) -> int:
    """Return how many messages ``check`` reports for ``loaded``."""
    return len(check(loaded))


ALL_STRUCTURAL = (
    sem.s_001,
    sem.s_002,
    sem.s_003,
    sem.s_006,
    sem.s_007,
    sem.s_008,
    sem.s_009,
)


def test_baseline_fixture_has_no_structural_message() -> None:
    """The unmodified fixture returns none of the structural codes."""
    loaded = _page()
    assert [_count(check, loaded) for check in ALL_STRUCTURAL] == [0] * 7
    assert _count(sem.s_004, loaded) == 0


# Feature: lint-and-build-commands, Property 12: Semantic structural checks fire exactly on their defect  # noqa: E501
@given(
    title=st.sampled_from(["", " ", "\n  "]),
    drop=st.booleans(),
)
@COMMON_SETTINGS
def test_s_001_fires_on_missing_or_empty_title(title: str, drop: bool) -> None:
    """**Validates: Requirements 8.1**."""
    head = "" if drop else f"<title>{title}</title>"
    assert _count(sem.s_001, _page(head=head)) == 1


# Feature: lint-and-build-commands, Property 12: Semantic structural checks fire exactly on their defect  # noqa: E501
@given(name=WORD, with_alt=st.booleans())
@COMMON_SETTINGS
def test_s_002_fires_on_img_without_alt(name: str, with_alt: bool) -> None:
    """**Validates: Requirements 8.2**."""
    alt = ' alt=""' if with_alt else ""
    body = f'<section><p>x</p><img src="{name}.png"{alt}/></section>'
    assert _count(sem.s_002, _page(body=body)) == (0 if with_alt else 1)


# Feature: lint-and-build-commands, Property 12: Semantic structural checks fire exactly on their defect  # noqa: E501
@given(
    token=st.sampled_from(["chapter", "z3998:roman", "title", "z3998:poem"]),
    times=st.integers(min_value=2, max_value=5),
)
@COMMON_SETTINGS
def test_s_003_fires_on_repeated_token(token: str, times: int) -> None:
    """**Validates: Requirements 8.3**."""
    types = " ".join([token] * times)
    body = f'<section epub:type="{types}"><p>x</p></section>'
    assert _count(sem.s_003, _page(body=body)) == 1
    unique = f'<section epub:type="{token}"><p>x</p></section>'
    assert _count(sem.s_003, _page(body=unique)) == 0


# Feature: lint-and-build-commands, Property 12: Semantic structural checks fire exactly on their defect  # noqa: E501
@given(target=WORD.filter(lambda word: word != "ok"))
@COMMON_SETTINGS
def test_s_006_fires_on_unknown_data_parent(target: str) -> None:
    """**Validates: Requirements 8.6**."""
    body = f'<section id="ok"><p data-parent="{target}">x</p></section>'
    assert _count(sem.s_006, _page(body=body)) == 1
    known = '<section id="ok"><p data-parent="ok">x</p></section>'
    assert _count(sem.s_006, _page(body=known)) == 0


# Feature: lint-and-build-commands, Property 12: Semantic structural checks fire exactly on their defect  # noqa: E501
@given(
    tag=st.sampled_from(["p", "h2", "li", "blockquote", "div"]),
    blank=st.sampled_from(["", " ", "\n "]),
)
@COMMON_SETTINGS
def test_s_007_fires_on_empty_block(tag: str, blank: str) -> None:
    """**Validates: Requirements 8.7**."""
    body = f"<section><p>x</p><{tag}>{blank}</{tag}></section>"
    assert _count(sem.s_007, _page(body=body)) == 1


# Feature: lint-and-build-commands, Property 12: Semantic structural checks fire exactly on their defect  # noqa: E501
@given(level=st.integers(min_value=1, max_value=6), name=WORD)
@COMMON_SETTINGS
def test_s_008_fires_on_heading_with_id(level: int, name: str) -> None:
    """**Validates: Requirements 8.8**."""
    with_id = f'<section><h{level} id="{name}">T</h{level}></section>'
    without = f"<section><h{level}>T</h{level}></section>"
    assert _count(sem.s_008, _page(body=with_id)) == 1
    assert _count(sem.s_008, _page(body=without)) == 0


# Feature: lint-and-build-commands, Property 12: Semantic structural checks fire exactly on their defect  # noqa: E501
@given(words=st.lists(WORD, min_size=1, max_size=4), tag=st.sampled_from(["p", "div"]))
@COMMON_SETTINGS
def test_s_009_fires_on_body_without_section(words: list[str], tag: str) -> None:
    """**Validates: Requirements 8.9**."""
    text = " ".join(words)
    assert _count(sem.s_009, _page(body=f"<{tag}>{text}</{tag}>")) == 1
    assert _count(sem.s_009, _page(body=f"<article><p>{text}</p></article>")) == 0


# Feature: lint-and-build-commands, Property 13: Epub_Type vocabulary and Roman numeral validity  # noqa: E501
TOKENS = st.one_of(
    st.sampled_from(sorted(sem.EPUB_SSV)),
    st.sampled_from(sorted(sem.Z3998)),
    st.text(alphabet="abcdefghij-", min_size=1, max_size=8),
)


@given(token=TOKENS, prefixed=st.booleans())
@COMMON_SETTINGS
def test_s_004_accepts_exactly_the_vocabulary(token: str, prefixed: bool) -> None:
    """**Validates: Requirements 8.4**."""
    value = f"z3998:{token}" if prefixed else token
    vocabulary = sem.Z3998 if prefixed else sem.EPUB_SSV
    body = f'<section><p epub:type="{value}">x</p></section>'
    expected = 0 if token in vocabulary else 1
    assert _count(sem.s_004, _page(body=body)) == expected


# Feature: lint-and-build-commands, Property 13: Epub_Type vocabulary and Roman numeral validity  # noqa: E501
@given(
    text=st.one_of(
        st.sampled_from(sorted(ROMAN)[:300]),
        st.text(alphabet="IVXLCDMivxlcdm", max_size=8),
    )
)
@COMMON_SETTINGS
def test_s_010_fires_exactly_on_invalid_roman(text: str) -> None:
    """**Validates: Requirements 8.10**."""
    body = f'<section><p><span epub:type="z3998:roman">{text}</span></p></section>'
    expected = 0 if text in ROMAN else 1
    assert _count(sem.s_010, _page(body=body)) == expected


# Feature: lint-and-build-commands, Property 9: s-011 agrees with semanticate_tree
FRAGMENTS = st.sampled_from(
    [
        "Louis XIV",
        "chapitre IV",
        "M. Dupont",
        "Mme Durand",
        "Dr Martin",
        "Mr. Smith",
        "St. John",
        "5 km",
        "10 kg",
        "XX",
        "le",
        "de",
        "bonjour",
        "word",
    ]
)


@given(
    fragments=st.lists(FRAGMENTS, min_size=1, max_size=6),
    lang=st.sampled_from(["fr", "en", "de"]),
    ignored=st.sampled_from([None, "imprint", "copyright-page", "toc", "loi"]),
)
@COMMON_SETTINGS
def test_s_011_agrees_with_semanticate_tree(
    fragments: list[str], lang: str, ignored: str | None
) -> None:
    """**Validates: Requirements 8.11**."""
    attrs = f' epub:type="{ignored}"' if ignored else ""
    body = f"<section><p>{' '.join(fragments)}</p></section>"
    page = PAGE_TEMPLATE.format(head=GOOD_HEAD, body=body, body_attrs=attrs)
    loaded = _loaded(page.replace('xml:lang="fr"', f'xml:lang="{lang}"', 1))
    tree = loaded.trees[PAGE]
    would_change = semanticate_tree(copy.deepcopy(tree), path=PAGE)
    expected = 1 if would_change and ignored is None else 0
    assert _count(sem.s_011, loaded) == expected
