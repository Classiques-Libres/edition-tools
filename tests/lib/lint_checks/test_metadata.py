# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property test of the metadata checks ``m-001`` to ``m-007``."""

import re
import string
from copy import deepcopy
from datetime import datetime
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]

from edition_tools.lib import linter
from edition_tools.lib.language_tag import is_valid_language_tag
from edition_tools.lib.lint_checks import metadata
from edition_tools.lib.opf_project import Project
from edition_tools.lib.xhtml import DC_NAMESPACE, OPF_NAMESPACE

DC = f"{{{DC_NAMESPACE}}}"
OPF = f"{{{OPF_NAMESPACE}}}"
CONTENT = Path("/p/src/epub")
OPF_PATH = CONTENT / "content.opf"

FIXTURE = etree.fromstring(
    f"""<package xmlns="{OPF_NAMESPACE}" xmlns:dc="{DC_NAMESPACE}" version="3.0"
 unique-identifier="uid"><metadata>
<dc:identifier id="uid">urn:x:1</dc:identifier>
<dc:title id="t">Titre</dc:title>
<meta property="file-as" refines="#t">Titre</meta>
<dc:language>fr-CA</dc:language>
<dc:rights>Public domain</dc:rights>
<dc:creator id="c">Auteur</dc:creator>
<meta property="role" refines="#c">aut</meta>
<meta property="dcterms:modified">2026-01-02T03:04:05Z</meta>
</metadata></package>"""
)

REQUIRED = ["identifier", "title", "language", "rights", "creator"]
ALL_CODES = [f"m-00{n}" for n in range(1, 8)]
PRINTABLE = st.text(
    alphabet=string.ascii_letters + string.digits + "-_ .:/", max_size=12
)


def _loaded(root: LxmlElement, texts: dict[Path, str] | None = None):
    """Wrap a package tree into a LoadedProject, without touching the disk."""
    tree = etree.ElementTree(root)
    project = Project(Path("/p"), OPF_PATH, tree, CONTENT)
    return linter.LoadedProject(project, (), texts or {}, {}, "fr", frozenset(), ())


def _run(root: LxmlElement, texts: dict[Path, str] | None = None):
    """Run every ``m-00x`` function and return ``{code: [messages]}``."""
    loaded = _loaded(root, texts)
    return {
        code: getattr(metadata, code.replace("-", "_"))(loaded) for code in ALL_CODES
    }


def _find(root: LxmlElement, xpath: str) -> LxmlElement:
    """Return the one element of ``root`` matching a namespaced xpath."""
    return root.xpath(xpath, namespaces={"o": OPF_NAMESPACE, "dc": DC_NAMESPACE})[0]


def _valid_timestamp(value: str) -> bool:
    """Independent oracle for ``YYYY-MM-DDThh:mm:ssZ`` real timestamps."""
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value) is not None


def _only(results: dict[str, list[linter.LintMessage]], code: str) -> None:
    """Assert that ``code`` fired exactly once."""
    assert len(results[code]) == 1, (code, results)


@pytest.fixture(autouse=True)
def real_getlocale(monkeypatch: pytest.MonkeyPatch) -> None:
    """Undo conftest's zero-argument ``getlocale`` stub, which breaks strptime."""

    def getlocale(*_a: object, **_k: object) -> tuple[str, str]:
        return "en_US", "UTF-8"

    monkeypatch.setattr("locale.getlocale", getlocale)


def test_unmodified_fixture_is_clean() -> None:
    """The fixture raises none of m-001 to m-007."""
    assert all(not messages for messages in _run(deepcopy(FIXTURE)).values())


# Feature: lint-and-build-commands, Property 10: Metadata checks fire on their defect
@settings(max_examples=100)
@given(st.sampled_from([*REQUIRED, "modified"]))
def test_m001_missing_required_element(name: str) -> None:
    """Removing one required element gives one m-001."""
    root = deepcopy(FIXTURE)
    path = (
        "//o:meta[@property='dcterms:modified']"
        if name == "modified"
        else (f"//dc:{name}")
    )
    element = _find(root, path)
    parent = element.getparent()
    assert parent is not None
    parent.remove(element)
    _only(_run(root), "m-001")


# Feature: lint-and-build-commands, Property 10: Metadata checks fire on their defect
@settings(max_examples=100)
@given(st.sampled_from(["missing", "dangling"]), PRINTABLE)
def test_m002_unique_identifier(kind: str, junk: str) -> None:
    """A missing or dangling unique-identifier gives one m-002."""
    root = deepcopy(FIXTURE)
    if kind == "missing":
        del root.attrib["unique-identifier"]
    else:
        root.set("unique-identifier", "zz" + junk.replace(" ", ""))
    _only(_run(root), "m-002")


# Feature: lint-and-build-commands, Property 10: Metadata checks fire on their defect
@settings(max_examples=100)
@given(
    st.sampled_from(["title", "language", "rights", "creator"]),
    st.sampled_from(["", " ", "\n\t "]),
)
def test_m003_empty_element(name: str, blank: str) -> None:
    """Blanking one metadata element gives one m-003."""
    root = deepcopy(FIXTURE)
    _find(root, f"//dc:{name}").text = blank
    _only(_run(root), "m-003")


# Feature: lint-and-build-commands, Property 10: Metadata checks fire on their defect
@settings(max_examples=100)
@given(PRINTABLE, st.booleans())
def test_m004_bad_refines(junk: str, hashed: bool) -> None:
    """A refines that is not ``#`` plus an existing id gives one m-004."""
    root = deepcopy(FIXTURE)
    bad = ("#" if hashed else "") + "zz" + junk
    _find(root, "//o:meta[@property='role']").set("refines", bad)
    _only(_run(root), "m-004")


# Feature: lint-and-build-commands, Property 10: Metadata checks fire on their defect
@settings(max_examples=100)
@given(PRINTABLE)
def test_m005_matches_language_tag_validator(tag: str) -> None:
    """m-005 reports a language exactly when the validator rejects it."""
    root = deepcopy(FIXTURE)
    _find(root, "//dc:language").text = tag
    expected = 0 if is_valid_language_tag(tag.strip()) else 1
    assert len(_run(root)["m-005"]) == expected


# Feature: lint-and-build-commands, Property 10: Metadata checks fire on their defect
@settings(max_examples=100)
@given(st.from_regex(r"[a-z]{2,3}(-[A-Za-z0-9]{1,8}){0,3}", fullmatch=True))
def test_m005_accepts_valid_tags(tag: str) -> None:
    """A tag the validator accepts is not reported."""
    root = deepcopy(FIXTURE)
    _find(root, "//dc:language").text = tag
    assert is_valid_language_tag(tag)
    assert not _run(root)["m-005"]


# Feature: lint-and-build-commands, Property 10: Metadata checks fire on their defect
@settings(max_examples=100)
@given(
    st.one_of(
        st.datetimes(min_value=datetime(1000, 1, 1)).map(
            lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")
        ),
        st.text(alphabet="0123456789-:TZ ", max_size=22),
        st.sampled_from(["2026-02-30T00:00:00Z", "2026-01-01T24:00:00Z", "x"]),
    )
)
def test_m006_modified_format(value: str) -> None:
    """m-006 reports a dcterms:modified exactly when it is not a real timestamp."""
    root = deepcopy(FIXTURE)
    _find(root, "//o:meta[@property='dcterms:modified']").text = value
    expected = 0 if _valid_timestamp(value.strip()) else 1
    assert len(_run(root)["m-006"]) == expected


# Feature: lint-and-build-commands, Property 10: Metadata checks fire on their defect
@settings(max_examples=100)
@given(
    st.text(alphabet=string.ascii_letters + " \n", max_size=20),
    st.text(alphabet=string.ascii_letters, min_size=1, max_size=8),
    st.text(alphabet=string.ascii_letters + " \n", max_size=20),
    st.booleans(),
)
def test_m007_placeholder(before: str, name: str, after: str, dirty: bool) -> None:
    """Only a text file holding ``{{...}}`` gets an m-007, naming it."""
    clean = Path("/p/src/epub/a.xhtml")
    marked = Path("/p/src/epub/b.xhtml")
    body = before + ("{{" + name + "}}" if dirty else "") + after
    messages = _run(deepcopy(FIXTURE), {clean: before + after, marked: body})["m-007"]
    if dirty:
        assert [m.path for m in messages] == [marked]
        assert [e.text for e in messages[0].excerpts] == ["{{" + name + "}}"]
        assert messages[0].excerpts[0].line == before.count("\n") + 1
    else:
        assert messages == []
