# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Example tests for edition_tools.lib.semanticator."""

import json
import logging
import re
from pathlib import Path

import pytest
from lxml import etree
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.lib.cleaner import parse_markup
from edition_tools.lib.errors import SemanticateError
from edition_tools.lib.semanticator import (
    NS,
    _splice,  # pyright: ignore[reportPrivateUsage]
    is_ignored,
    semanticate_tree,
)
from edition_tools.lib.semantics import Edit, Piece
from edition_tools.lib.typographer import collect_block

XHTML = "http://www.w3.org/1999/xhtml"
OPS = "http://www.idpf.org/2007/ops"
PATH = Path("chapitre-1.xhtml")
EPUB_ROOT = f'xmlns:epub="{OPS}" xml:lang="fr"'
NNBSP = "\u202f"
ROMAN = '<span epub:type="z3998:roman">{}</span>'
_XMLNS = re.compile(r' xmlns(?::\w+)?="[^"]*"')


def _doc(body: str, *, root: str = 'xml:lang="fr"', head: str = "") -> str:
    """Return an XHTML document whose ``body`` content is ``body``."""
    return (
        f'<html xmlns="{XHTML}" {root}><head><title>t</title>{head}</head>'
        f"<body>{body}</body></html>"
    )


def _tree(markup: str) -> LxmlElementTree:
    """Parse a whole document with the ``clean`` parser."""
    return parse_markup(markup, path=PATH, ns=NS)


def _first(tree: LxmlElementTree, tag: str, n: int = 0) -> str:
    """Serialize the ``n``-th ``tag`` element, without its namespace declarations."""
    element = list(tree.getroot().iter(f"{{{XHTML}}}{tag}"))[n]
    xml = etree.tostring(element, encoding="unicode", with_tail=False)
    head, rest = xml.split(">", 1)
    return _XMLNS.sub("", head) + ">" + rest


def _run(body: str, tag: str = "p", **kwargs: str) -> tuple[bool, str]:
    """Semanticate a document with ``body``; return changed and the ``tag`` markup."""
    tree = _tree(_doc(body, **kwargs))
    changed = semanticate_tree(tree, path=PATH)
    return changed, _first(tree, tag)


def _root(tree: LxmlElementTree) -> str:
    """Serialize a whole tree."""
    return etree.tostring(tree.getroot(), encoding="unicode")


# --- Placement (Req 3.4 to 3.7, 3.8, 4.5, 4.6) --------------------------------


def test_splice_multiple_mixed_pieces() -> None:
    """Multiple edits preserve the text between inserted elements and their tails."""
    root = etree.fromstring("<p>abcdefghij</p>")
    block = collect_block(root, "fr")
    edits = [
        Edit(
            1,
            4,
            (
                Piece("B", None, (), None),
                Piece("C", "abbr", (), None),
                Piece("D", None, (), None),
                Piece("E", "span", (), None),
                Piece("F", None, (), None),
            ),
        ),
        Edit(
            6,
            8,
            (Piece("G", None, (), None), Piece("H", "abbr", (), None)),
        ),
    ]
    assert _splice(block, edits)
    assert etree.tostring(root, encoding="unicode") == (
        "<p>aB<abbr>C</abbr>D<span>E</span>FefG<abbr>H</abbr>ij</p>"
    )


def test_match_in_text_node():
    """A Match in an element's text becomes its child; the rest is the tail."""
    assert _run("<p>Louis XIV régna.</p>") == (
        True,
        f"<p>Louis {ROMAN.format('XIV')} régna.</p>",
    )


def test_match_in_tail():
    """A Match in a tail becomes the next sibling of the tail's owner."""
    assert _run("<p><i>texte</i> XIV</p>") == (
        True,
        f"<p><i>texte</i> {ROMAN.format('XIV')}</p>",
    )


def test_match_split_across_nodes_is_left_unchanged():
    """``M<i>me</i>`` spans two nodes, so nothing is wrapped (Req 4.6)."""
    assert _run("<p>M<i>me</i> Bovary</p>") == (False, "<p>M<i>me</i> Bovary</p>")


def test_numeral_after_abbr_letter_is_left_unchanged():
    """The letter ``r`` inside a Semantic_Element is read as context (Req 4.5)."""
    assert _run("<p><abbr>Dr</abbr>XIV</p>") == (False, "<p><abbr>Dr</abbr>XIV</p>")


def test_text_nested_in_semantic_element_without_direct_text_is_left_unchanged():
    """The walk does not descend into a Semantic_Element (Req 3.3, 3.4, 3.11)."""
    markup = f"<p>{ROMAN.format('<i>M. Dupont</i>')}</p>"
    assert _run(markup, root=EPUB_ROOT) == (False, markup)


def test_numeral_after_code_is_wrapped():
    """A Protected_Element before a candidate is a Word_Boundary_Before."""
    assert _run("<p><code>x</code>XIV</p>") == (
        True,
        f"<p><code>x</code>{ROMAN.format('XIV')}</p>",
    )


def test_attributes_unchanged():
    """Existing attributes, including ones holding candidate text, stay as is."""
    assert _run('<p class="a" id="b"><i title="Louis XIV">Louis XIV</i></p>') == (
        True,
        f'<p class="a" id="b"><i title="Louis XIV">Louis {ROMAN.format("XIV")}</i></p>',
    )


def test_rule_order_abbreviation_then_numeral():
    """``t. II`` gets the abbreviation, then the Roman numeral (Req 3.8, 5.5)."""
    assert _run("<p>Voir t. II, p. 3.</p>") == (
        True,
        f"<p>Voir <abbr>t.</abbr> {ROMAN.format('II')}, <abbr>p.</abbr> 3.</p>",
    )


# --- Abbreviation semantics (Req 9) ---------------------------------------------


def test_era_abbr_gets_initialism():
    """``se:era`` blocks no ``z3998:`` check, so ``AD`` becomes an initialism."""
    body = '<p>En <abbr epub:type="se:era">AD</abbr> 1066</p>'
    assert _run(body, root=EPUB_ROOT) == (
        True,
        '<p>En <abbr epub:type="se:era z3998:initialism">AD</abbr> 1066</p>',
    )


def test_uppercase_abbr_gets_acronym():
    """An all-uppercase ``abbr`` with no blocking token becomes an acronym."""
    assert _run("<p>La <abbr>CIA</abbr> agit</p>") == (
        True,
        '<p>La <abbr epub:type="z3998:acronym">CIA</abbr> agit</p>',
    )


def test_eoc_form_a_before_closing_guillemet():
    """Form (a): a Space_Run and ``»`` then the end of the Block_Text."""
    assert _run(f"<p>« Des pommes, etc.{NNBSP}»</p>") == (
        True,
        f'<p>« Des pommes, <abbr class="eoc">etc.</abbr>{NNBSP}»</p>',
    )


def test_eoc_form_b_before_opening_guillemet():
    """Form (b): a Space_Run, ``«``, a Space_Run and an uppercase letter."""
    assert _run(f"<p>Des pommes, etc. «{NNBSP}Viens{NNBSP}»</p>") == (
        True,
        f'<p>Des pommes, <abbr class="eoc">etc.</abbr> «{NNBSP}Viens{NNBSP}»</p>',
    )


def test_eoc_form_b_excludes_name_title_and_number_abbr():
    """``M. Dupont`` and ``t. II`` get no ``eoc`` from form (b) (Req 9.3)."""
    assert _run("<p>il voit M. Dupont, t. II</p>") == (
        True,
        (
            '<p>il voit <abbr epub:type="z3998:name-title">M.</abbr> Dupont, '
            f"<abbr>t.</abbr> {ROMAN.format('II')}</p>"
        ),
    )


def test_eoc_appended_to_existing_class():
    """An existing ``class`` keeps its tokens; ``eoc`` comes after one space."""
    assert _run('<p>Des pommes, <abbr class="x">etc.</abbr></p>') == (
        True,
        '<p>Des pommes, <abbr class="x eoc">etc.</abbr></p>',
    )


def test_abbr_before_code_gets_no_eoc():
    """The context stops at a Protected_Element (Req 9.6)."""
    assert _run("<p>Voir <abbr>etc.</abbr><code>x</code></p>") == (
        False,
        "<p>Voir <abbr>etc.</abbr><code>x</code></p>",
    )


def test_second_pass_adds_nothing():
    """A second pass changes nothing (Req 9.7, 10.1)."""
    body = (
        '<p>En <abbr epub:type="se:era">AD</abbr> 1066, la <abbr>CIA</abbr>, '
        "Mme Bovary, Louis XIV, etc.</p>"
    )
    tree = _tree(_doc(body, root=EPUB_ROOT))
    assert semanticate_tree(tree, path=PATH)
    first = _root(tree)
    assert not semanticate_tree(tree, path=PATH)
    assert _root(tree) == first


# --- Namespaces (Req 3.9, 3.10) ---------------------------------------------------


def test_epub_namespace_added_once_on_root():
    """A missing ``xmlns:epub`` is declared once, on the root."""
    tree = _tree(_doc("<p>Louis XIV</p><p>Louis XV</p>"))
    assert semanticate_tree(tree, path=PATH)
    xml = _root(tree)
    assert xml.count("xmlns:epub") == 1
    assert xml.startswith(f'<html xmlns="{XHTML}" xmlns:epub="{OPS}" xml:lang="fr">')
    assert tree.getroot().nsmap["epub"] == OPS


def test_existing_epub_binding_kept():
    """An existing binding on the root is reused, not redeclared."""
    tree = _tree(_doc("<p>Louis XIV</p>", root=EPUB_ROOT))
    assert semanticate_tree(tree, path=PATH)
    xml = _root(tree)
    assert xml.count("xmlns:epub") == 1
    assert xml.startswith(f'<html xmlns="{XHTML}" {EPUB_ROOT}>')


def test_unused_prefixes_kept():
    """Declared but unused prefixes survive the namespace fix."""
    tree = _tree(_doc("<p>Louis XIV</p>", root='xmlns:foo="urn:foo" xml:lang="fr"'))
    assert semanticate_tree(tree, path=PATH)
    assert tree.getroot().nsmap == {None: XHTML, "foo": "urn:foo", "epub": OPS}
    assert _root(tree).count("xmlns:epub") == 1


def test_epub_bound_elsewhere_raises():
    """``epub`` bound to another namespace in the body is an error naming it."""
    tree = _tree(_doc('<div xmlns:epub="urn:x"><p>Louis XIV</p></div>'))
    with pytest.raises(SemanticateError, match="urn:x"):
        semanticate_tree(tree, path=PATH)


# --- Root language and body warnings (Req 2.5 to 2.7) ---------------------------


def _warnings(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the WARNING records of the semanticate and typographer loggers."""
    return [r for r in caplog.records if r.levelno == logging.WARNING]


def test_no_root_language_warns(caplog: pytest.LogCaptureFixture):
    """No root language: one warning naming the file, nothing changed."""
    tree = _tree(_doc("<p>Louis XIV</p>", root='lang=" "'))
    with caplog.at_level(logging.WARNING):
        assert not semanticate_tree(tree, path=PATH)
    [record] = _warnings(caplog)
    assert str(PATH) in record.getMessage()
    assert _first(tree, "p") == "<p>Louis XIV</p>"


def test_language_conflict_warns_and_uses_xml_lang(caplog: pytest.LogCaptureFixture):
    """Conflicting root languages: a warning with both values; ``xml:lang`` wins."""
    tree = _tree(_doc("<p>Mme Bovary</p>", root='xml:lang="fr" lang="en"'))
    with caplog.at_level(logging.WARNING):
        assert semanticate_tree(tree, path=PATH)
    [record] = _warnings(caplog)
    message = record.getMessage()
    assert str(PATH) in message
    assert '"fr"' in message
    assert '"en"' in message
    assert _first(tree, "p") == (
        '<p><abbr epub:type="z3998:name-title">Mme</abbr> Bovary</p>'
    )


def test_no_body_warns(caplog: pytest.LogCaptureFixture):
    """No XHTML ``body``: one warning naming the file, nothing changed."""
    markup = (
        f'<html xmlns="{XHTML}" xml:lang="fr"><head><title>XIV</title></head></html>'
    )
    tree = _tree(markup)
    with caplog.at_level(logging.WARNING):
        assert not semanticate_tree(tree, path=PATH)
    [record] = _warnings(caplog)
    assert str(PATH) in record.getMessage()


@pytest.mark.parametrize(
    "key",
    [
        "warning.no-language",
        "warning.language-conflict",
        "warning.no-body",
        "error.epub-prefix",
    ],
)
def test_semanticator_keys_in_locales(project_root: Path, key: str):
    """The keys used by the Semanticator exist in both locale files."""
    locales = project_root / "src" / "edition_tools" / "locales"
    for name in ("en.json", "fr.json"):
        data = json.loads((locales / name).read_text(encoding="utf-8"))
        assert data["semanticate"][key]


# --- Ignored files (Req 2.3) ------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ('<body epub:type="frontmatter toc"><p>x</p></body>', True),
        ('<body><section epub:type="imprint"><p>x</p></section></body>', True),
        ('<body><section epub:type="copyright-page"/></body>', True),
        ('<body><div><section epub:type="loi"/></div></body>', False),
        ('<body epub:type="TOC"><p>x</p></body>', False),
        ("<body><p>x</p></body>", False),
    ],
)
def test_is_ignored(body: str, expected: bool):
    """Tokens on the body or a body child, compared case-sensitively."""
    markup = (
        f'<html xmlns="{XHTML}" xmlns:epub="{OPS}" xml:lang="fr">'
        f"<head><title>t</title></head>{body}</html>"
    )
    assert is_ignored(_tree(markup)) is expected


# --- Combined scope test (Req 13.6, 3.2, 3.3, 10.4) -------------------------------


def test_protected_url_head_and_foreign_passage_unchanged():
    """Only the ``fr`` descendant of the ``de`` passage receives French rules."""
    body = (
        "<p>Voir <code>Louis XIV</code> et https://exemple.org/Louis_XIV ici.</p>"
        '<p xml:lang="de">Ludwig XIV und <span xml:lang="fr">Louis XIV</span></p>'
    )
    tree = _tree(_doc(body, head="<meta name='x' content='XIV'/>"))
    title = tree.getroot().find(f"{{{XHTML}}}head/{{{XHTML}}}title")
    assert title is not None
    title.text = "Louis XIV"
    assert semanticate_tree(tree, path=PATH)
    assert [_first(tree, "p", i) for i in range(2)] == [
        "<p>Voir <code>Louis XIV</code> et https://exemple.org/Louis_XIV ici.</p>",
        (
            '<p xml:lang="de">Ludwig XIV und '
            f'<span xml:lang="fr">Louis {ROMAN.format("XIV")}</span></p>'
        ),
    ]
    assert _first(tree, "head") == (
        '<head><title>Louis XIV</title><meta name="x" content="XIV"/></head>'
    )
