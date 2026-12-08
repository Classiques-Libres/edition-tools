# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Unit tests for edition_tools.lib.typographer."""

import logging
import re
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import MISSING_TRANSLATION
from edition_tools.lib import semanticator, typographer
from edition_tools.lib.cleaner import is_mixed
from edition_tools.lib.typographer import (
    _write_back,  # pyright: ignore[reportPrivateUsage]
    collect_block,
    is_protected,
    language,
    root_language,
    typogrify_tree,
    walk_blocks,
)
from edition_tools.lib.typography.tracked import (
    SUP_CLOSE,
    SUP_OPEN,
)

XHTML = "http://www.w3.org/1999/xhtml"
_ORDINAL = re.compile(r"(\d+)(er|e)\b")


def _paragraph(markup: str) -> LxmlElement:
    """Parse ``markup`` as the content of an XHTML ``p`` element."""
    return etree.fromstring(f'<p xmlns="{XHTML}" xml:lang="fr">{markup}</p>')


def _apply(element: LxmlElement, pattern: re.Pattern[str], repl: str) -> bool:
    """Collect ``element``, apply one French substitution, write back."""
    block = collect_block(element, "fr")
    text = block.text
    text.active = "fr"
    text.sub(pattern, repl, one_node=True)
    return _write_back(block, text)


def _inner(element: LxmlElement) -> str:
    """Serialize the content of ``element`` without namespace declarations."""
    etree.cleanup_namespaces(element)
    xml = etree.tostring(element, encoding="unicode")
    return xml[xml.index(">") + 1 : xml.rindex("<")]


def test_sup_inserted_in_text_position():
    """A suffix in the element's text becomes a leading XHTML ``sup`` child."""
    p = _paragraph("Le 1er jour <i>x</i>")
    assert _apply(p, _ORDINAL, rf"\1{SUP_OPEN}\2{SUP_CLOSE}")
    assert p.text == "Le 1"
    sup = p[0]
    assert sup.tag == f"{{{XHTML}}}sup"
    assert sup.text == "er"
    assert sup.tail == " jour "
    assert dict(sup.attrib) == {}
    assert _inner(p) == "Le 1<sup>er</sup> jour <i>x</i>"


def test_sup_inserted_in_tail_position():
    """Suffixes in a tail become ``sup`` siblings right after the element."""
    p = _paragraph("<i>a</i> 2e et 3e <b>c</b>")
    assert _apply(p, _ORDINAL, rf"\1{SUP_OPEN}\2{SUP_CLOSE}")
    assert _inner(p) == "<i>a</i> 2<sup>e</sup> et 3<sup>e</sup> <b>c</b>"


def test_invalid_plain_run_reports_invariant(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A malformed run sequence cannot attach text to an unrelated element."""

    def runs(_chars: str) -> list[tuple[str, bool]]:
        return [("a", False), ("b", False)]

    monkeypatch.setattr(typographer, "_runs", runs)
    with pytest.raises(ValueError, match="plain run must follow a superscript run"):
        _apply(_paragraph("ab"), re.compile("absent"), "x")


def test_nfc_only_difference_is_not_a_change():
    """A node whose only difference is NFC keeps its original string."""
    decomposed = "Cafe\u0301 noir"
    p = _paragraph(decomposed)
    assert not _apply(p, re.compile("absent"), "x")
    assert p.text == decomposed


def test_changed_value_is_nfc():
    """An assigned value is the NFC form of the rewritten node."""
    p = _paragraph("Cafe\u0301 noir")
    assert _apply(p, re.compile("noir"), "blanc")
    assert p.text == "Café blanc"


def _alt_doc(body: str, *, quotes: bool = True) -> tuple[bool, list[str | None]]:
    """Typogrify a French document with ``body``; return changed and ``alt`` values."""
    tree = etree.ElementTree(
        etree.fromstring(
            f'<html xmlns="{XHTML}" xml:lang="fr"><body>{body}</body></html>'
        )
    )
    changed = typogrify_tree(tree, path=Path("t.xhtml"), quotes=quotes)
    return changed, [img.get("alt") for img in tree.iter(f"{{{XHTML}}}img")]


def test_alt_gets_french_rules_without_sup():
    """An ``alt`` in a Block_Text root is typogrified, ``1er`` gets no ``sup``."""
    changed, alts = _alt_doc('<p>Vue <img alt="Le 1er jour : &quot;ici&quot;"/></p>')
    assert changed
    assert alts == ["Le 1er jour\u00a0: «\u202fici\u202f»"]


def test_alt_unchanged_in_unregistered_language_and_in_code():
    """``alt`` in a ``de`` passage or below ``code`` is left unchanged."""
    changed, alts = _alt_doc(
        '<div xml:lang="de"><img alt="a : b"/></div>'
        '<p><code><img alt="a : b"/></code></p>'
    )
    assert not changed
    assert alts == ["a : b", "a : b"]


def test_alt_no_quotes_keeps_straight_quotes():
    """With ``quotes=False`` straight quotes stay, other rules still apply."""
    changed, alts = _alt_doc('<img alt="l\'eau : &quot;x&quot;"/>', quotes=False)
    assert changed
    assert alts == ['l\'eau\u00a0: "x"']


def _doc(body: str, root: str = 'xml:lang="fr"') -> tuple[bool, LxmlElement]:
    """Typogrify ``<html {root}><body>{body}</body></html>``; return changed, body."""
    tree = etree.ElementTree(
        etree.fromstring(f'<html xmlns="{XHTML}" {root}><body>{body}</body></html>')
    )
    changed = typogrify_tree(tree, path=Path("t.xhtml"), quotes=True)
    return changed, tree.getroot()[0]


@pytest.mark.parametrize(
    ("markup", "expected"),
    [
        ("<i>texte</i>:", "<i>texte</i>\u00a0:"),
        ("<i>texte</i>;", "<i>texte</i>\u202f;"),
        ("«<i>texte</i>»", "«\u202f<i>texte</i>\u202f»"),
        ("<i>texte </i> ;", "<i>texte\u202f</i>;"),
    ],
)
def test_space_placement_at_inline_boundaries(markup: str, expected: str):
    """An inserted space joins the punctuation's node; a replacement the first node."""
    changed, body = _doc(f"<p>{markup}</p>")
    assert changed
    assert _inner(body[0]) == expected


def test_protected_element_is_a_boundary():
    """A quote in ``code`` is not counted; ``code`` still precedes an NNBSP."""
    changed, body = _doc('<p>Il tape <code>"</code> puis "ok" <code>x</code> ;</p>')
    assert changed
    assert _inner(body[0]) == (
        'Il tape <code>"</code> puis «\u202fok\u202f» <code>x</code>\u202f;'
    )


def test_sup_inserted_by_rules_in_text_and_tail():
    """Ordinals in a text node and in a tail get ``sup`` elements in place."""
    changed, body = _doc("<p>Le 1er jour <i>x</i> et le 2e.</p>")
    assert changed
    assert _inner(body[0]) == "Le 1<sup>er</sup> jour <i>x</i> et le 2<sup>e</sup>."


@pytest.mark.parametrize("markup", ["Le 1<sup>er</sup> jour", "Le <i>1</i>er jour"])
def test_existing_or_split_ordinal_unchanged(markup: str):
    """A suffix already in ``sup`` or in another node than its number is kept."""
    changed, body = _doc(f"<p>{markup}</p>")
    assert not changed
    assert _inner(body[0]) == markup


def test_dialogue_dash_after_br():
    """Each line after a ``br`` in a ``p`` is a Paragraph_Start."""
    changed, body = _doc("<p>- Oui.<br/>-- Non.</p>")
    assert changed
    assert _inner(body[0]) == "—\u00a0Oui.<br/>—\u00a0Non."


def test_code_url_and_german_passage_unchanged():
    """``code``, a URL_Token and a ``de`` passage keep their text (Req 13.6)."""
    markup = (
        '<p>Voir <code>a : b ; "c"</code> et https://exemple.fr/a:b?x=1 ici. '
        '<span xml:lang="de">"Hallo" : ja !</span></p>'
    )
    changed, body = _doc(markup)
    assert not changed
    assert f"<p>{_inner(body[0])}</p>" == markup


def test_english_passage_nested_in_german():
    """A registered ``en`` passage inside an unregistered ``de`` one is typogrified."""
    changed, body = _doc(
        '<div xml:lang="de"><p>Er sagt : <span xml:lang="en">"Hello"</span> !</p></div>'
    )
    assert changed
    assert _inner(body[0][0]) == (
        'Er sagt : <span xml:lang="en">\u201cHello\u201d</span> !'
    )


@pytest.mark.parametrize("root", ["", 'xml:lang=""', 'xml:lang=" \t" lang=""'])
def test_root_without_language_warns_and_changes_nothing(
    root: str, caplog: pytest.LogCaptureFixture
):
    """A root with no non-blank language logs one warning and keeps the text."""
    with caplog.at_level(logging.WARNING):
        changed, body = _doc("<p>a : b</p>", root)
    assert not changed
    assert body[0].text == "a : b"
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "t.xhtml" in warnings[0]


def test_conflicting_root_languages_use_xml_lang(caplog: pytest.LogCaptureFixture):
    """``xml:lang`` wins over a conflicting ``lang``, with one warning."""
    with caplog.at_level(logging.WARNING):
        changed, body = _doc("<p>a : b</p>", 'xml:lang="fr-FR" lang="en"')
    assert changed
    assert body[0].text == "a\u00a0: b"
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert all(s in warnings[0] for s in ("t.xhtml", "fr-FR", "en"))


def test_same_primary_subtag_no_conflict(caplog: pytest.LogCaptureFixture):
    """``xml:lang="fr"`` with ``lang="fr-CA"`` is not a conflict."""
    with caplog.at_level(logging.WARNING):
        _doc("<p>a</p>", 'xml:lang="fr" lang="fr-CA"')
    assert not caplog.records


def test_tree_nfc_only_difference_returns_false():
    """A document whose only difference is NFC reports no change."""
    changed, body = _doc("<p>Cafe\u0301 noir.</p>")
    assert not changed
    assert body[0].text == "Cafe\u0301 noir."


def test_collect_block_exposes_nodes_and_text():
    """``collect_block`` tracks every text/tail node, a ``br`` as its sentinel."""
    p = _paragraph("a <i>b</i>c<br/>d")
    block = collect_block(p, "fr")
    assert [kind for _, kind in block.nodes] == ["text", "text", "tail", "tail"]
    assert block.originals == ["a ", "b", "c", "d"]
    assert block.text.text == "a bc\x01d"
    assert {meta.lang for meta in block.text.meta if meta.owner >= 0} == {"fr"}


def test_root_language_resolves_warnings_in_given_namespace(
    caplog: pytest.LogCaptureFixture,
):
    """The warning key is looked up in ``ns``, ``typogrify`` by default."""
    root = etree.fromstring(f'<html xmlns="{XHTML}"/>')
    with caplog.at_level(logging.WARNING):
        assert root_language(root, Path("t.xhtml")) is None
        assert root_language(root, Path("t.xhtml"), ns="no-such-ns") is None
    first, second = (r.getMessage() for r in caplog.records)
    assert "t.xhtml" in first
    assert second == MISSING_TRANSLATION


def test_collect_block_sentinels_url_and_tails():
    r"""``code`` is ``\x00``, ``br`` is ``\x01``, a URL_Token has no language."""
    p = _paragraph('a <i lang="en">b</i> c<code>x</code>d<br/>e https://x.org f')
    block = collect_block(p, "fr")
    assert block.originals == ["a ", "b", " c", "d", "e https://x.org f"]
    assert [kind for _, kind in block.nodes] == ["text", "text", "tail", "tail", "tail"]
    text = block.text
    assert text.text == "a b c\x00d\x01e https://x.org f"
    by_char = list(zip(text.text, text.meta, strict=True))
    sentinels = [(c, m.owner, m.lang) for c, m in by_char if c in "\x00\x01"]
    assert sentinels == [("\x00", -1, None), ("\x01", -1, None)]
    assert by_char[2][1].lang == "en"  # Inline ``i`` keeps its own language.
    assert by_char[3][1].lang == "fr"  # Its tail takes the parent's language.
    url_start = text.text.index("https")
    url = by_char[url_start : url_start + len("https://x.org")]
    assert all(m.lang is None and m.owner == 4 for _, m in url)
    assert by_char[-1][1].lang == "fr"


def test_root_language_semanticate_namespace(monkeypatch: pytest.MonkeyPatch):
    """With ``ns="semanticate"`` both warning keys are looked up there."""
    calls: list[tuple[str, str]] = []

    def record(key: str, ns: str) -> str:
        """Record the lookup and return a formattable message."""
        calls.append((key, ns))
        return key

    monkeypatch.setattr(typographer, "_", record)
    empty = etree.fromstring(f'<html xmlns="{XHTML}"/>')
    conflict = etree.fromstring(f'<html xmlns="{XHTML}" xml:lang="fr" lang="en"/>')
    assert root_language(empty, Path("t.xhtml"), ns="semanticate") is None
    assert root_language(conflict, Path("t.xhtml"), ns="semanticate") == "fr"
    assert calls == [
        ("warning.no-language", "semanticate"),
        ("warning.language-conflict", "semanticate"),
    ]


# --- code-quality-refactor: preservation oracle (task 2) ---------------------
# Copies of F's two block walkers (``typographer._walk`` and
# ``semanticator._walk``), recording the visited Block_Text roots instead of
# processing them. Task 4.12 replaces both with ``typographer.walk_blocks`` and
# adds the property comparing them. They use only public names that stay
# (``is_mixed``, ``is_protected``, ``language``); ``_old_is_semantic`` is inlined
# (Epub_Type split on XML whitespace, as F's ``semanticator._tokens``).

_OPS_TYPE = "{http://www.idpf.org/2007/ops}type"
Visited = list[tuple[LxmlElement, str | None]]


def _old_typographer_walk(
    element: LxmlElement, inherited: str | None, visited: Visited
) -> bool:
    """Walk as F's ``typographer._walk`` did, recording ``(root, lang)``."""
    if is_protected(element):
        return False
    lang = language(element, inherited)
    if is_mixed(element):
        visited.append((element, lang))
        return False
    changed = False
    for child in element:
        if isinstance(child.tag, str):
            changed |= _old_typographer_walk(child, lang, visited)
    return changed


def _old_is_semantic(element: LxmlElement) -> bool:
    """Tell whether an element is an ``abbr`` or a ``z3998:roman`` (F's copy)."""
    tokens = set(re.split(r"[ \t\r\n]+", element.get(_OPS_TYPE, ""))) - {""}
    return etree.QName(element).localname == "abbr" or "z3998:roman" in tokens


def _old_semanticator_walk(
    element: LxmlElement, inherited: str | None, visited: Visited
) -> bool:
    """Walk as F's ``semanticator._walk`` did, recording ``(root, lang)``."""
    if is_protected(element) or _old_is_semantic(element):
        return False
    lang = language(element, inherited)
    if is_mixed(element):
        visited.append((element, lang))
        return False
    changed = False
    for child in element.iterchildren(etree.Element):
        changed |= _old_semanticator_walk(child, lang, visited)
    return changed


_WALK_DOCUMENT = f"""<html xmlns="{XHTML}" xmlns:epub="http://www.idpf.org/2007/ops"
 xml:lang="fr">
<head><title>t</title></head>
<body>
<!-- c -->
<section lang="en">
<p>One <i xml:lang="de">zwei</i></p>
<pre>code</pre>
<div>
<blockquote xml:lang="">
<p>x</p>
</blockquote>
<?pi x?>
<span epub:type="z3998:roman">IV</span>
<abbr>M.</abbr>
<div>Mixed <p>inner</p></div>
</div>
</section>
<p>Fin.</p>
</body>
</html>
"""
"""Nested sections, protected, Semantic_Elements, languages, comments, PIs."""


def _walk_new(
    element: LxmlElement, inherited: str | None, *, semantic: bool
) -> tuple[Visited, bool]:
    """Run ``walk_blocks`` as typographer or semanticator call it, recording roots.

    The action reports a change for ``en`` roots only, so the ``changed``
    aggregation is checked too.
    """
    visited: Visited = []

    def action(root: LxmlElement, lang: str | None) -> bool:
        """Record the Block_Text root; report a change for ``en``."""
        visited.append((root, lang))
        return lang == "en"

    if semantic:
        changed = walk_blocks(element, inherited, action, skip=semanticator._skip)  # pyright: ignore[reportPrivateUsage]
    else:
        changed = walk_blocks(element, inherited, action)
    return visited, changed


def test_walk_blocks_on_fixed_document() -> None:
    """Both walks visit the expected roots of a hand-written document."""
    root = etree.fromstring(_WALK_DOCUMENT)
    body = root.find(f"{{{XHTML}}}body")
    assert body is not None
    old: Visited = []
    _old_typographer_walk(root, None, old)
    assert _walk_new(root, None, semantic=False)[0] == old
    assert len(old) >= 5
    old = []
    _old_semanticator_walk(body, "fr", old)
    assert _walk_new(body, "fr", semantic=True)[0] == old
    assert len(old) == 4  # the roman span and the abbr are Semantic_Elements


_LANG_ATTRS = st.sampled_from(
    ["", ' lang="en"', ' xml:lang="fr"', ' xml:lang=""', ' lang="de" xml:lang="en"']
)
_EPUB_ATTRS = st.sampled_from(
    [
        "",
        ' epub:type="z3998:roman"',
        ' epub:type=" z3998:roman\t"',
        ' epub:type="noteref z3998:roman"',
        ' epub:type="z3998:roman\u00a0x"',
        ' epub:type="chapter"',
    ]
)
_WALK_TAGS = st.sampled_from(
    ["section", "div", "p", "blockquote", "i", "em", "span", "abbr", "pre", "code"]
)
_WALK_LEAVES = st.sampled_from(
    ["", "x", " ", "\n\t", "<!-- c -->", "<?pi x?>", "<br/>"]
)


@st.composite
def _walk_element(draw: st.DrawFn, children: st.SearchStrategy[str]) -> str:
    """Draw one element with optional language and Epub_Type attributes."""
    tag = draw(_WALK_TAGS)
    content = "".join(draw(st.lists(children, max_size=4)))
    return f"<{tag}{draw(_LANG_ATTRS)}{draw(_EPUB_ATTRS)}>{content}</{tag}>"


_walk_bodies = st.lists(
    st.recursive(_WALK_LEAVES, _walk_element, max_leaves=12), max_size=5
).map(
    lambda items: (
        f'<html xmlns="{XHTML}" xmlns:epub="http://www.idpf.org/2007/ops"'
        f' xml:lang="fr"><head><title>t</title></head><body>{"".join(items)}'
        "</body></html>"
    )
)


# Feature: code-quality-refactor, Property 8: Shared helpers equal the code they replace
@settings(max_examples=100, deadline=None)
@given(_walk_bodies)
def test_walk_blocks_matches_old_walkers_property(markup: str) -> None:
    """``walk_blocks`` visits F's roots, in F's order, with F's languages.

    **Validates: Requirements 3.8**
    """
    root = etree.fromstring(markup)
    body = root.find(f"{{{XHTML}}}body")
    assert body is not None
    for start, inherited, semantic, old_walk in (
        (root, None, False, _old_typographer_walk),
        (body, "fr", True, _old_semanticator_walk),
    ):
        old: Visited = []
        old_walk(start, inherited, old)
        visited, changed = _walk_new(start, inherited, semantic=semantic)
        assert visited == old
        assert changed == any(lang == "en" for _root, lang in old)
