# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the semanticate Rule_Sets, their registry and shared helpers."""

from pathlib import Path

import pytest
from lxml import etree

from edition_tools.lib.semanticator import semanticate_tree
from edition_tools.lib.semantics import (
    ROMAN,
    blocked_after,
    boundary_after,
    boundary_before,
    english,
    french,
    is_upper,
    is_word_char,
)
from edition_tools.lib.semantics.registry import rule_key, rule_set

# --- Registry (Req 3.1, 3.2) -------------------------------------------------


@pytest.mark.parametrize(
    ("tag", "key"),
    [
        ("fr", "fr"),
        ("FR", "fr"),
        ("fr-FR", "fr"),
        (" fr-CA\n", "fr"),
        ("en", "en"),
        ("EN-us", "en"),
        ("en-GB", "en"),
        ("de", None),
        ("la", None),
        ("frx", None),
        ("", None),
        (" ", None),
        (" \t", None),
        (None, None),
    ],
)
def test_rule_key(tag: str | None, key: str | None):
    """Primary subtag dispatch is case-insensitive; unknown or blank gives None."""
    assert rule_key(tag) == key


def test_rule_set_returns_language_rules():
    """Each key maps to its language module's RULES."""
    assert rule_set("fr") is french.RULES
    assert rule_set("en") is english.RULES


# --- Character classes and word boundaries (Req 4.1, 4.5) --------------------


def test_character_classes():
    """Letters and decimal digits are word chars; sentinels and marks are not."""
    assert all(is_word_char(c) for c in "aÉ7ß")
    assert not any(is_word_char(c) for c in " .\u2019-\x00\x01\u202f")
    assert is_upper("É")
    assert not is_upper("é")
    assert not is_upper("1")


@pytest.mark.parametrize(
    ("text", "start", "expected"),
    [
        ("XIV", 0, True),
        (" XIV", 1, True),
        ("LXIV", 1, False),  # XIV inside LXIV
        ("CMme", 1, False),  # Mme inside CMme
        ("\x00XIV", 1, True),  # sentinels count as boundaries
        ("\x01Mme", 1, True),
    ],
)
def test_boundary_before(text: str, start: int, expected: bool):
    """A boundary precedes ``text[start]`` at the start or after a non-word char."""
    assert boundary_before(text, start) is expected


@pytest.mark.parametrize(
    ("text", "end", "expected"),
    [
        ("XIV", 3, True),
        ("XIV.", 3, True),
        ("XIV\x00", 3, True),
        ("XIVe", 3, False),
        ("Mme7", 3, False),
    ],
)
def test_boundary_after(text: str, end: int, expected: bool):
    """A boundary follows ``text[:end]`` at the end or before a non-word char."""
    assert boundary_after(text, end) is expected


@pytest.mark.parametrize(
    ("text", "end", "expected"),
    [
        ("XIV-XV", 3, True),
        ("XIV\u2011XV", 3, True),
        ("MCM\u2019s", 3, True),
        ("MCM's", 3, True),
        ("Mmes", 3, True),
        ("XIV", 3, False),
        ("XIV.", 3, False),
        ("XIV ", 3, False),
        ("XIV\x00", 3, False),
    ],
)
def test_blocked_after(text: str, end: int, expected: bool):
    """A word char, apostrophe or hyphen after the Match rejects it (Req 4.4)."""
    assert blocked_after(text, end) is expected


# --- Roman numerals -----------------------------------------------------------


@pytest.mark.parametrize("numeral", ["I", "IV", "XIX", "MCMXIV", "MMMMCMXCIX"])
def test_roman_contains_canonical(numeral: str):
    """Canonical subtractive numerals of 1..4999 are in ROMAN."""
    assert numeral in ROMAN


@pytest.mark.parametrize("numeral", ["IIII", "VX", "IC", "", "iv"])
def test_roman_rejects_non_canonical(numeral: str):
    """Non-canonical forms, empty and lowercase strings are not in ROMAN."""
    assert numeral not in ROMAN


# --- French Rule_Set examples through semanticate_tree (Req 4-7, 9, 13.2) -----

_HTML_OPEN = (
    '<html xmlns="http://www.w3.org/1999/xhtml"'
    ' xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="{lang}"><body><p>'
)
_P_OPEN = (
    '<p xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
)


def _semanticate_fr(inner: str, lang: str = "fr") -> tuple[bool, str]:
    """Run ``semanticate_tree`` on a ``p`` holding ``inner`` (French root by default).

    Returns:
        The changed flag and the inner markup of the ``p`` after the run.
    """
    source = f"{_HTML_OPEN.format(lang=lang)}{inner}</p></body></html>"
    tree = etree.ElementTree(etree.fromstring(source))
    changed = semanticate_tree(tree, path=Path("chapter-1.xhtml"))
    paragraph = tree.find(".//{*}p")
    assert paragraph is not None
    markup = etree.tostring(paragraph, encoding="unicode")
    assert markup.startswith(_P_OPEN)
    assert markup.endswith("</p>")
    return changed, markup[len(_P_OPEN) : -len("</p>")]


_NT = '<abbr epub:type="z3998:name-title">'
_ROM = '<span epub:type="z3998:roman">'


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # Req 5.1: M. + Space_Run + uppercase / de, du, des, le, la / d' + letter.
        ("M. Dupont arrive", f"{_NT}M.</abbr> Dupont arrive"),
        ("il voit M. Dupont ici", f"il voit {_NT}M.</abbr> Dupont ici"),
        (
            "il voit M. d\u2019Artagnan ici",
            f"il voit {_NT}M.</abbr> d\u2019Artagnan ici",
        ),
        ("il voit M. de Tréville", f"il voit {_NT}M.</abbr> de Tréville"),
        ("il voit M. le duc", f"il voit {_NT}M.</abbr> le duc"),
        # Req 5.2: MM., Mme, Mmes, Mlle, Mgr, Dr, Pr, optional period.
        ("MM. Dupont et Durand", f"{_NT}MM.</abbr> Dupont et Durand"),
        ("Mme Bovary", f"{_NT}Mme</abbr> Bovary"),
        ("Mme. Bovary", f"{_NT}Mme.</abbr> Bovary"),
        ("Mmes Bovary", f"{_NT}Mmes</abbr> Bovary"),
        ("Mlle Rose", f"{_NT}Mlle</abbr> Rose"),
        ("Mgr Myriel", f"{_NT}Mgr</abbr> Myriel"),
        ("le Dr Rieux", f"le {_NT}Dr</abbr> Rieux"),
        ("le Pr Tournesol", f"le {_NT}Pr</abbr> Tournesol"),
        # Req 5.3: St, Ste, Sts + hyphen or Space_Run + uppercase, no Epub_Type.
        ("St-Jean", "<abbr>St</abbr>-Jean"),
        ("Ste\u2011Anne", "<abbr>Ste</abbr>\u2011Anne"),
        ("Sts Pierre", "<abbr>Sts</abbr> Pierre"),
        ("St\u00a0Louis", "<abbr>St</abbr>\u00a0Louis"),
        # Req 5.4: etc., cf., c.-à-d., ibid., éd.
        ("voici etc. ici", "voici <abbr>etc.</abbr> ici"),
        ("voir cf. ici", "voir <abbr>cf.</abbr> ici"),
        ("c.-à-d. ici", "<abbr>c.-à-d.</abbr> ici"),
        ("ibid. ici", "<abbr>ibid.</abbr> ici"),
        ("éd. ici", "<abbr>éd.</abbr> ici"),
        # Req 5.5: p., pp., t., vol., chap. + number (Roman numeral stays eligible).
        ("le t. II ici", f"le <abbr>t.</abbr> {_ROM}II</span> ici"),
        ("pp. 12 ici", "<abbr>pp.</abbr> 12 ici"),
        ("vol. 3 ici", "<abbr>vol.</abbr> 3 ici"),
        ("chap. IV ici", f"<abbr>chap.</abbr> {_ROM}IV</span> ici"),
        # Req 5.6: av./apr. J.-C. in one se:era abbr.
        (
            "en 52 av. J.-C. ici",
            'en 52 <abbr epub:type="se:era">av. J.-C.</abbr> ici',
        ),
        (
            "apr. J.\u2011C. ici",
            '<abbr epub:type="se:era">apr. J.\u2011C.</abbr> ici',
        ),
        # Req 5.7: N.B., P.-S., P.S.
        ("N.B. ici", '<abbr epub:type="z3998:initialism">N.B.</abbr> ici'),
        ("P.-S. ici", '<abbr epub:type="z3998:initialism">P.-S.</abbr> ici'),
        ("P.S. ici", '<abbr epub:type="z3998:initialism">P.S.</abbr> ici'),
        # Req 6.1, 6.8: two or more letters, word boundary or Ordinal_Sup.
        ("Louis XIV ici", f"Louis {_ROM}XIV</span> ici"),
        ("Louis XIV.", f"Louis {_ROM}XIV</span>."),
        ("LXIV", f"{_ROM}LXIV</span>"),  # Req 4.1: XIV inside LXIV not separate.
        ("le XIX<sup>e</sup> siècle", f"le {_ROM}XIX</span><sup>e</sup> siècle"),
        # Req 6.2: single V or X.
        ("Charles V ici", f"Charles {_ROM}V</span> ici"),
        ("le X<sup>e</sup> siècle", f"le {_ROM}X</span><sup>e</sup> siècle"),
        # Req 6.3: single I before an Ordinal_Sup.
        ("François I<sup>er</sup> ici", f"François {_ROM}I</span><sup>er</sup> ici"),
        # Req 7.1: digits, optional Space_Run, unit; one NBSP.
        ("5 km ici", "5\u00a0<abbr>km</abbr> ici"),
        ("5km ici", "5\u00a0<abbr>km</abbr> ici"),
        ("12\u202fkg ici", "12\u00a0<abbr>kg</abbr> ici"),
        # Req 9.3 (a): end of Block_Text gets eoc.
        ("etc.", '<abbr class="eoc">etc.</abbr>'),
        ("N.B.", '<abbr epub:type="z3998:initialism" class="eoc">N.B.</abbr>'),
        # Req 9.3 (b): Space_Run (+ optional «) + uppercase letter.
        ("il dit etc. Puis", 'il dit <abbr class="eoc">etc.</abbr> Puis'),
        ("il dit etc. « Puis", 'il dit <abbr class="eoc">etc.</abbr> « Puis'),
        # Req 9.3: form (b) excludes name titles and number-preceding abbrs.
        ("voir t. II. Puis", f"voir <abbr>t.</abbr> {_ROM}II</span>. Puis"),
    ],
)
def test_french_rules_wrap(source: str, expected: str):
    """French rules produce the exact markup of their WHEN clause."""
    changed, markup = _semanticate_fr(source)
    assert markup == expected
    assert changed is True


@pytest.mark.parametrize(
    "source",
    [
        # Req 5.1, 5.8: preceding-context exclusions and other non-matches.
        "Jean M. Dupont",
        "J. M. Dupont",
        "il voit M. dupont",
        "il voit M Dupont",
        "il voit Me Dupont",
        # Req 4.2, 5.4: case-sensitive, final period required.
        "Etc. ici",
        "etc ici",
        "Cf. ici",
        "la MME Bovary",
        # Req 5.8: p. without a number, words without the required context.
        "la p. ici",
        "le Dr arrive",
        "la Mme est là",
        "av. midi",
        # Req 4.1: no Word_Boundary_Before.
        "la CMme Bovary",
        # Req 6.4: single I, C, D, L, M; non-canonical runs; non-ordinal sup.
        "I C D L M",
        "IIII VX",
        "Xi Mix",
        "XIX<sup>1</sup>",
        # Req 6.5: exclusion list, also before an Ordinal_Sup.
        "CC MIX",
        "CC<sup>e</sup> MIX<sup>e</sup>",
        # Req 6.6: initials, word joiner, obscured names.
        "X.Y. ici",
        "X\u2e3a ici",
        "X\u2060 ici",
        # Req 6.7, 4.4: directly followed by a letter or hyphen.
        "XIXe ici",
        "XIX<em>e</em> ici",
        "XIV-long",
        # Req 4.6: Match across nodes.
        "M<i>me</i> Bovary",
        # Req 7.6: plural, hyphen, case, no number.
        "5 kms ici",
        "5 km-long",
        "5 KM",
        "des km ici",
        # Req 7.7: unit after a node boundary.
        "5<i> km</i>",
    ],
)
def test_french_rules_leave_unchanged(source: str):
    """French "leave unchanged" clauses keep the markup and report no change."""
    changed, markup = _semanticate_fr(source)
    assert markup == source
    assert changed is False


# --- English Rule_Set examples through semanticate_tree (Req 7-9, 13.2) -------


def _semanticate_en(inner: str) -> tuple[bool, str]:
    """Run ``semanticate_tree`` on an English ``p`` holding ``inner``.

    Returns:
        The changed flag and the inner markup of the ``p`` after the run.
    """
    return _semanticate_fr(inner, lang="en")


_INIT = '<abbr epub:type="z3998:initialism">'
_ERA = '<abbr epub:type="se:era z3998:initialism">'


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # Req 8.1: name titles with their period; M. before a capitalized name.
        ("the Dr. Watson came", f"the {_NT}Dr.</abbr> Watson came"),
        ("M. Poirot came", f"{_NT}M.</abbr> Poirot came"),
        ("then M. de Villefort came", f"then {_NT}M.</abbr> de Villefort came"),
        # Req 8.2: St. + NBSP is a name title; St. + Space_Run has no Epub_Type
        # (and gets form (b) eoc, Req 9.3).
        ("St.\u00a0Paul came", f"{_NT}St.</abbr>\u00a0Paul came"),
        ("St. Paul came", '<abbr class="eoc">St.</abbr> Paul came'),
        # Req 8.3: initialisms and compass points, rewritten to dotted form.
        ("the MP said", f"the {_INIT}M.P.</abbr> said"),
        ("the M.P said", f"the {_INIT}M.P.</abbr> said"),
        ("the M.P. said", f"the {_INIT}M.P.</abbr> said"),
        ("the SS sailed", f"the {_INIT}S.S.</abbr> sailed"),
        ("go NE now", 'go <abbr epub:type="se:compass">N.E.</abbr> now'),
        (
            "the USA is",
            'the <abbr epub:type="z3998:initialism z3998:place">U.S.A.</abbr> is',
        ),
        # Req 8.4: plain abbreviations, months, numbered words, inst.
        ("fruit etc. here", "fruit <abbr>etc.</abbr> here"),
        ("on Jan. 5 here", "on <abbr>Jan.</abbr> 5 here"),
        ("by Sept. 3 here", "by <abbr>Sept.</abbr> 3 here"),
        ("of the inst. here", 'of the <abbr xml:lang="la">inst.</abbr> here'),
        ("No. 5 here", "<abbr>No.</abbr> 5 here"),
        # Req 8.5: Latin initialisms, Ph. D., given names, dimensions.
        ("i.e. here", f"{_INIT}i.e.</abbr> here"),
        ("a Ph.D. here", f"a {_NT}Ph. D.</abbr> here"),
        ("a PhD here", f"a {_NT}Ph. D.</abbr> here"),
        ("and Wm. said", 'and <abbr epub:type="z3998:given-name">Wm.</abbr> said'),
        ("a 3D film", f"a {_INIT}3D</abbr> film"),
        # Req 8.6: times, TV, eras, money, book formats.
        ("the a.m. hours", "the <abbr>a.m.</abbr> hours"),
        ("at 5pm here", "at 5 <abbr>p.m.</abbr> here"),
        ("at 10 A.M. here", "at 10 <abbr>a.m.</abbr> here"),
        ("the TV here", f"the {_INIT}TV</abbr> here"),
        ("the T.V. here", f"the {_INIT}TV</abbr> here"),
        ("in 1066 A.D.", f"in 1066 {_ERA}AD</abbr>."),
        ("in 1066 A.D. Then", f"in 1066 {_ERA}AD</abbr>. Then"),
        ("in 1066 A.D. here", f"in 1066 {_ERA}AD</abbr> here"),
        ("cost 5s. here", "cost 5<abbr>s.</abbr> here"),
        ("an 8vo volume", "an <abbr>8vo</abbr> volume"),
        # Req 7.1 to 7.5: units get one NBSP; ml is a measurement, not a numeral.
        ("3 ft here", "3\u00a0<abbr>ft.</abbr> here"),
        ("3 ft. here", "3\u00a0<abbr>ft.</abbr> here"),
        ("12 in. here", "12\u00a0<abbr>in.</abbr> here"),
        ("No. 12 in. here", "<abbr>No.</abbr> 12 in. here"),
        ("60 mph here", "60\u00a0<abbr>mph</abbr> here"),
        ("60 m.p.h. here", "60\u00a0<abbr>mph</abbr> here"),
        ("5 ml here", "5\u00a0<abbr>ml</abbr> here"),
        # Req 8.7: Roman numerals, lowercase forms, ordinal suffix outside.
        ("Louis XIV here", f"Louis {_ROM}XIV</span> here"),
        ("Charles V here", f"Charles {_ROM}V</span> here"),
        ("chapter iv here", f"chapter {_ROM}iv</span> here"),
        ("the XIXth century", f"the {_ROM}XIX</span>th century"),
        ("and i here", f"and {_ROM}i</span> here"),
    ],
)
def test_english_rules_wrap(source: str, expected: str):
    """English rules produce the exact markup of their WHEN clause."""
    changed, markup = _semanticate_en(source)
    assert markup == expected
    assert changed is True


@pytest.mark.parametrize(
    "source",
    [
        # Req 8.1, 8.8: no period, letter case, M. preceding-context exclusions.
        "the Dr arrives",
        "the mr. Smith",
        "Jean M. Poirot",
        "J. M. Poirot",
        "the M. Poirot",
        "an M. Poirot",
        "letter M. Poirot",
        "then M. poirot",
        "then M Poirot",
        # Req 8.8: St, etc without period; ETC.; No./p./Chap. without a number.
        "the St here",
        "fruit etc here",
        "fruit ETC. here",
        "the No. here",
        "the p. here",
        "the Chap. here",
        # Req 8.8: am/pm not after a number.
        "I am here",
        "the pm here",
        # Req 7.6: unit case variant.
        "3 Ft here",
        # Req 8.7, 8.8: suffix on a lowercase run, single letters, mixed case,
        # exclusion list, non-canonical runs, word joiner + obscured name.
        "the list here",
        "I C D L M",
        "c d l m",
        "Xi Mix",
        "the MI here",
        "IIII VX",
        "V\u2060\u2e3a here",
    ],
)
def test_english_rules_leave_unchanged(source: str):
    """English "leave unchanged" clauses keep the markup and report no change."""
    changed, markup = _semanticate_en(source)
    assert markup == source
    assert changed is False
