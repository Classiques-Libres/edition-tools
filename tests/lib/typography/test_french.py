# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Example tests for the French Rule_Set (Requirements 4 to 8.3, 13.2)."""

import pytest

from edition_tools.lib.typography import french
from edition_tools.lib.typography.tracked import TrackedText

NB = "\u00a0"
NN = "\u202f"


def _render(text: TrackedText) -> str:
    """Render ``text`` with its ``sup`` runs written as ``<sup>…</sup>``."""
    out: list[str] = []
    in_sup = False
    for char, meta in zip(text.text, text.meta, strict=True):
        if meta.sup != in_sup:
            out.append("<sup>" if meta.sup else "</sup>")
            in_sup = meta.sup
        out.append(char)
    if in_sup:
        out.append("</sup>")
    return "".join(out)


def _run(source: str, **kwargs: bool) -> tuple[str, bool]:
    """Apply the French rules to one French node; return the rendering and ``odd``."""
    text = TrackedText.from_string(source, "fr")
    odd = french.typogrify(text, **kwargs)
    return _render(text), odd


CASES: list[tuple[str, str, dict[str, bool]]] = [
    # Req 4.1: Space_Run before ; ! ? becomes one NNBSP.
    ("Quoi ?", f"Quoi{NN}?", {}),
    (f"Quoi{NB};", f"Quoi{NN};", {}),
    ("Ah  !", f"Ah{NN}!", {}),
    # Req 4.2: NNBSP inserted after a letter, digit, », ), ], …, ”.
    ("Quoi?", f"Quoi{NN}?", {}),
    ("(x)!", f"(x){NN}!", {}),
    ("3;", f"3{NN};", {}),
    # Req 4.3: two marks written together.
    ("Quoi?!", f"Quoi{NN}?!", {}),
    ("Quoi ? !", f"Quoi{NN}?!", {}),
    # Req 4.4: NBSP before :.
    ("Note : oui", f"Note{NB}: oui", {}),
    ("Note: oui", f"Note{NB}: oui", {}),
    (f"Note{NN}: oui", f"Note{NB}: oui", {}),
    # Req 4.5: colon between digits.
    ("10:30", "10:30", {}),
    # Req 4.6 and 4.7: NNBSP inside guillemets.
    ("«oui »", f"«{NN}oui{NN}»", {}),
    ("« oui»", f"«{NN}oui{NN}»", {}),
    # Req 4.8 and 4.9: no space before , . …
    ("mot , et", "mot, et", {}),
    ("fin .", "fin.", {}),
    ("mais …", "mais…", {}),
    # Req 4.10: no space change inside brackets.
    ("( x )", "( x )", {}),
    ("[ x ]", "[ x ]", {}),
    # Req 4.11: marks at Block_Text edges or after other characters.
    ("dit «", "dit «", {}),
    ("; non", "; non", {}),
    ("» fin", "» fin", {}),
    ("a=;", "a=;", {}),
    # Req 5.1: straight double quotes become guillemets.
    ('Il dit "oui".', f"Il dit «{NN}oui{NN}».", {}),
    # Req 5.2: quotes inside guillemets become curly quotes.
    ('« Il dit "oui" »', f"«{NN}Il dit \u201coui\u201d{NN}»", {}),
    ('« a " b " c »', f"«{NN}a \u201cb\u201d c{NN}»", {}),
    # Req 5.4: apostrophe between letters only.
    ("l'homme", "l\u2019homme", {}),
    ("'tis", "'tis", {}),
    ("a' b", "a' b", {}),
    # Req 5.5: no-quotes mode.
    ('l\'a "b"', 'l\'a "b"', {"quotes": False}),
    # Req 5.6: three periods become an ellipsis.
    ("Et...", "Et…", {}),
    ("a... b", "a… b", {}),
    # Req 5.7: etc. with one period.
    ("etc...", "etc.", {}),
    ("etc…", "etc.", {}),
    ("etc. …", "etc.", {}),
    ("etc....", "etc.", {}),
    ("etc. et", "etc. et", {}),
    # Req 5.8: two or four periods unchanged.
    ("a..", "a..", {}),
    ("a....", "a....", {}),
    # Req 6.1: dialogue dash at Paragraph_Start.
    ("- Oui", f"\u2014{NB}Oui", {"paragraph": True}),
    ("--Oui", f"\u2014{NB}Oui", {"paragraph": True}),
    ("--- Oui", f"\u2014{NB}Oui", {"paragraph": True}),
    ("\u2013 Oui", f"\u2014{NB}Oui", {"paragraph": True}),
    ("\u2015Oui", f"\u2014{NB}Oui", {"paragraph": True}),
    (f"\u2014{NB}Oui", f"\u2014{NB}Oui", {"paragraph": True}),
    ("  - Oui", f"  \u2014{NB}Oui", {"paragraph": True}),
    ("- Oui", "- Oui", {}),
    # Req 6.2: negative number.
    ("-5 degrés", "-5 degrés", {"paragraph": True}),
    # Req 6.3 to 6.5: incise dashes, numbered, opening then closing.
    ("Il vint -- dit-il -- hier.", f"Il vint \u2013{NB}dit-il{NB}\u2013 hier.", {}),
    ("a - b - c", f"a \u2013{NB}b{NB}\u2013 c", {}),
    ("a--b--c", f"a \u2013{NB}b{NB}\u2013 c", {}),
    ("a --- b --- c", f"a \u2013{NB}b{NB}\u2013 c", {}),
    # Req 6.4 and 6.5: closing before punctuation or end, nothing in between.
    ("Il vint -- dit-il -- .", f"Il vint \u2013{NB}dit-il{NB}\u2013.", {}),
    ("oui -- ,", f"oui{NB}\u2013,", {}),
    ("y --.", "y --.", {}),
    ("y -- .", f"y{NB}\u2013.", {}),
    # Req 6.6: existing en dashes count as incises; correct ones are kept.
    ("a \u2013 b \u2013 c", f"a \u2013{NB}b{NB}\u2013 c", {}),
    (f"a \u2013{NB}b{NB}\u2013 c", f"a \u2013{NB}b{NB}\u2013 c", {}),
    ("a \u2013.", f"a{NB}\u2013.", {}),
    # Req 6.7: hyphens, spaceless en dashes and em dashes unchanged.
    ("1914\u20131918", "1914\u20131918", {}),
    ("porte-monnaie", "porte-monnaie", {}),
    ("1-2", "1-2", {}),
    ("a \u2014 b", "a \u2014 b", {}),
    # Req 7.1: 1re and 1er.
    ("la 1ère fois", "la 1<sup>re</sup> fois", {}),
    ("la 1ere fois", "la 1<sup>re</sup> fois", {}),
    ("la 1re fois", "la 1<sup>re</sup> fois", {}),
    ("le 1er mai", "le 1<sup>er</sup> mai", {}),
    ("le 1er mai", "le 1er mai", {"elements": False}),
    # Req 7.2: e ordinals, digits and Roman numerals.
    ("le 2e jour", "le 2<sup>e</sup> jour", {}),
    ("le 2ème jour", "le 2<sup>e</sup> jour", {}),
    ("le 2ieme jour", "le 2<sup>e</sup> jour", {}),
    ("XIXe siècle", "XIX<sup>e</sup> siècle", {}),
    ("les 2èmes", "les 2èmes", {}),
    # Req 7.3: Ier.
    ("François Ier,", "François I<sup>er</sup>,", {}),
    # Req 7.4: numéro.
    ("N° 5", f"N<sup>o</sup>{NB}5", {}),
    ("nº5", f"n<sup>o</sup>{NB}5", {}),
    ("N° un", "N° un", {}),
    # Req 7.5: Mr.
    ("Mr Dupont", "M. Dupont", {}),
    ("Mr. Dupont", "M. Dupont", {}),
    ("Mrs Smith", "Mrs Smith", {}),
    # Req 7.6: abbreviation periods before a capital.
    ("Mme. Dupont", "Mme Dupont", {}),
    ("Mme. dupont", "Mme. dupont", {}),
    ("Dr. Knock", "Dr Knock", {}),
    ("Mgr. Myriel", "Mgr Myriel", {}),
    # Req 8.1: ligature list.
    ("chef-d'oeuvre", "chef-d\u2019œuvre", {}),
    ("mon coeur", "mon cœur", {}),
    ("ex aequo", "ex æquo", {}),
    ("aequo", "aequo", {}),
    # Req 8.2: ligature case.
    ("Oeuvre", "Œuvre", {}),
    ("OEUVRE", "ŒUVRE", {}),
    # Req 8.3: other words unchanged.
    ("coexister", "coexister", {}),
    ("moelle", "moelle", {}),
    ("poète", "poète", {}),
    ("Noël", "Noël", {}),
    ("œuvre", "œuvre", {}),
]


@pytest.mark.parametrize(("source", "expected", "kwargs"), CASES)
def test_french_rule(source: str, expected: str, kwargs: dict[str, bool]):
    """Each French rule gives the exact expected string."""
    result, odd = _run(source, **kwargs)
    assert result == expected
    assert odd is False


def test_odd_quotes_are_kept_and_reported():
    """An odd count of straight double quotes is left unchanged (Req 5.3)."""
    result, odd = _run("un \"deux, l'a")
    assert result == 'un "deux, l\u2019a'
    assert odd is True


def test_no_quotes_mode_skips_odd_quote_report():
    """With quotes off, odd quotes are not reported (Req 5.5)."""
    assert _run('un "deux', quotes=False) == ('un "deux', False)


@pytest.mark.parametrize(("source", "expected", "kwargs"), CASES)
def test_french_rule_is_idempotent(source: str, expected: str, kwargs: dict[str, bool]):
    """A second pass leaves each expected output unchanged (Req 9.1)."""
    text = TrackedText.from_string(source, "fr")
    french.typogrify(text, **kwargs)
    once = _render(text)
    french.typogrify(text, **kwargs)
    assert _render(text) == once
