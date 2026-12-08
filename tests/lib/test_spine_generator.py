# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the spine generator."""

import re
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.lib.cleaner import format_tree, parse_markup
from edition_tools.lib.errors import BuildError
from edition_tools.lib.metadata_writer import DraftMetadata, write_metadata_files
from edition_tools.lib.spine_generator import (
    BACK_KINDS,
    BACK_LAST_KINDS,
    FRONT_KINDS,
    generate_spine,
)
from edition_tools.lib.spine_generator import splice_spine as _splice

_HTML = (
    '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
    '<head/><body epub:type="{matter}">{content}</body></html>'
)


def _file(
    name: str,
    kind: str = "chapter",
    matter: str = "bodymatter",
    ident: str | None = None,
    parent: str | None = None,
    toc: bool = False,
) -> tuple[Path, LxmlElementTree]:
    """Build a candidate file with one section of the given kind."""
    attrs = f' id="{ident}"' if ident else ""
    attrs += f' data-parent="{parent}"' if parent else ""
    if toc:
        content = '<nav epub:type="toc"><ol/></nav>'
    else:
        content = f'<section{attrs} epub:type="{kind}"/>'
    tree = etree.ElementTree(
        etree.fromstring(_HTML.format(matter=matter, content=content))
    )
    return Path("text") / name, tree


def _order(files: list[tuple[Path, LxmlElementTree]]) -> list[str]:
    """Return the idref sequence of the generated spine."""
    return [e.attrib["idref"] for e in generate_spine(files)]


def test_front_kinds_sequence() -> None:
    """Each fixed front kind appears once, in order, halftitlepage last."""
    kinds = [*reversed(FRONT_KINDS), "halftitlepage"]
    files = [_file(f"{k.replace(':', '-')}.xhtml", k, "frontmatter") for k in kinds]
    files.insert(1, _file("a.xhtml", "other", "frontmatter"))
    expected = [f"{k.replace(':', '-')}.xhtml" for k in FRONT_KINDS]
    assert _order(files) == [*expected, "a.xhtml", "halftitlepage.xhtml"]


def test_back_kinds_sequence() -> None:
    """Fixed back kinds go first in order; imprint, colophon, copyright last."""
    kinds = [*reversed(BACK_LAST_KINDS), *reversed(BACK_KINDS)]
    files = [_file(f"{k}.xhtml", k, "backmatter") for k in kinds]
    files.insert(2, _file("a.xhtml", "other", "backmatter"))
    assert _order(files) == [
        *[f"{k}.xhtml" for k in BACK_KINDS],
        "a.xhtml",
        *[f"{k}.xhtml" for k in BACK_LAST_KINDS],
    ]


def test_matter_groups_order() -> None:
    """Front matter precedes body, which precedes back matter."""
    files = [
        _file("z-back.xhtml", "other", "backmatter"),
        _file("m-body.xhtml"),
        _file("a-front.xhtml", "other", "frontmatter"),
    ]
    assert _order(files) == ["a-front.xhtml", "m-body.xhtml", "z-back.xhtml"]


def test_prologue_first_in_body() -> None:
    """A prologue is placed before the other body files."""
    files = [_file("chapter-1.xhtml"), _file("zzz.xhtml", "prologue")]
    assert _order(files) == ["zzz.xhtml", "chapter-1.xhtml"]


def test_data_parent_chain() -> None:
    """Children follow their parent chain, not their own file name."""
    files = [
        _file("a-child.xhtml", ident="child", parent="part"),
        _file("b-other.xhtml", ident="other"),
        _file("z-part.xhtml", ident="part", parent="book"),
        _file("y-book.xhtml", ident="book", parent="top"),
    ]
    # Chain of "child" is "top/book/part/child"; the chain ends at the unknown "top".
    assert _order(files) == [
        "b-other.xhtml",
        "y-book.xhtml",
        "z-part.xhtml",
        "a-child.xhtml",
    ]


def test_data_parent_cycle() -> None:
    """A data-parent cycle raises BuildError."""
    files = [
        _file("a.xhtml", ident="a", parent="b"),
        _file("b.xhtml", ident="b", parent="a"),
    ]
    with pytest.raises(BuildError):
        generate_spine(files)


def test_duplicate_names() -> None:
    """Two files with the same name raise BuildError."""
    files = [_file("a.xhtml"), (Path("other") / "a.xhtml", _file("a.xhtml")[1])]
    with pytest.raises(BuildError):
        generate_spine(files)


def test_toc_file_excluded() -> None:
    """A file with a toc nav is not in the spine."""
    files = [_file("toc.xhtml", toc=True, matter="frontmatter"), _file("a.xhtml")]
    assert _order(files) == ["a.xhtml"]


def test_template_spine_is_fresh_draft_order(
    project_root: Path, tmp_path: Path
) -> None:
    """Req 9.9: build-spine leaves the generated draft spine unchanged."""
    templates = project_root / "src/edition_tools/data/templates"
    write_metadata_files(tmp_path, DraftMetadata(["Hugo"], "Titre", "fr"))
    opf = etree.parse(tmp_path / "content.opf").getroot()
    ns = {"o": "http://www.idpf.org/2007/opf"}
    template = [e.get("idref") for e in opf.iterfind(".//o:spine/o:itemref", ns)]
    assert template == [
        "titlepage.xhtml",
        "body.xhtml",
        "imprint.xhtml",
        "colophon.xhtml",
        "uncopyright.xhtml",
    ]
    files = [
        (Path(name), etree.parse(templates / name))
        for name in (
            "titlepage.xhtml",
            "body.xhtml",
            "imprint.xhtml",
            "colophon.xhtml",
            "uncopyright.xhtml",
        )
    ]
    assert _order(files) == template


_ALL_KINDS: tuple[str, ...] = (
    *FRONT_KINDS,
    *BACK_KINDS,
    *BACK_LAST_KINDS,
    "halftitlepage",
    "prologue",
    "chapter",
    "part",
)
_RANK = {"frontmatter": 0, "bodymatter": 1, "backmatter": 2}


@st.composite
def _spine_inputs(draw: st.DrawFn) -> list[tuple[str, str, bool, list[str]]]:
    """Draw unique-named specs: (name, matter, is_toc, section kinds)."""
    size = draw(st.integers(0, 12))
    specs: list[tuple[str, str, bool, list[str]]] = []
    for i in range(size):
        matter = draw(st.sampled_from(sorted(_RANK)))
        kinds = draw(st.lists(st.sampled_from(_ALL_KINDS), max_size=3))
        specs.append(
            (
                f"f{i}-{draw(st.integers(0, 20))}.xhtml",
                matter,
                draw(st.booleans()),
                kinds,
            )
        )
    return specs


def _build(
    spec: tuple[str, str, bool, list[str]], parent: str | None, ident: str
) -> tuple[Path, LxmlElementTree]:
    """Build one file from a spec; body ones may link to an earlier id."""
    name, matter, toc, kinds = spec
    attrs = f' id="{ident}"' + (f' data-parent="{parent}"' if parent else "")
    if toc:
        content = '<nav epub:type="toc"><ol/></nav>'
    else:
        content = (
            "".join(
                f'<section{attrs if n == 0 else ""} epub:type="{k}"/>'
                for n, k in enumerate(kinds)
            )
            or f"<section{attrs}/>"
        )
    root = etree.fromstring(_HTML.format(matter=matter, content=content))
    return Path("text") / name, etree.ElementTree(root)


# Feature: build-commands, Property 9: Spine completeness, matter grouping and no linear attribute  # noqa: E501
@settings(max_examples=100)
@given(
    specs=_spine_inputs(),
    links=st.lists(st.integers(-1, 11), min_size=12, max_size=12),
    data=st.data(),
)
def test_property_spine_completeness_and_grouping(
    specs: list[tuple[str, str, bool, list[str]]],
    links: list[int],
    data: st.DataObject,
) -> None:
    """Property 9: one itemref per non-toc file, matter grouped, no linear.

    **Validates: Requirements 8.1, 8.2, 8.7, 8.8, 8.10**
    """
    # A parent is always an earlier index, so the data-parent graph is acyclic.
    files = [
        _build(s, f"id{links[i]}" if 0 <= links[i] < i else None, f"id{i}")
        for i, s in enumerate(specs)
    ]
    expected = {s[0]: _RANK[s[1]] for s in specs if not s[2]}
    spine = generate_spine(files)
    idrefs = [e.attrib["idref"] for e in spine]
    assert sorted(idrefs) == sorted(expected)
    assert all(set(e.attrib) == {"idref"} for e in spine)
    ranks = [expected[i] for i in idrefs]
    assert ranks == sorted(ranks)
    shuffled = data.draw(st.permutations(files))
    assert _order(shuffled) == idrefs


def _oracle_key(name: str) -> tuple[tuple[int, int, str], ...]:
    """Independent Natural_Order key: digit runs as integers, others by code point."""
    return tuple(
        (0, int(run), "") if run.isdigit() else (1, 0, run)
        for run in re.findall(r"\d+|\D+", name)
    )


def _oracle_matter(
    items: list[tuple[str, list[str]]], first: tuple[str, ...], last: tuple[str, ...]
) -> list[str]:
    """Place each file once under its first matching fixed kind, else in the middle."""
    slots = [*first, None, *last]
    buckets: dict[str | None, list[str]] = {slot: [] for slot in slots}
    for name, kinds in items:
        slot = next((k for k in slots if k is not None and k in kinds), None)
        buckets[slot].append(name)
    return [n for slot in slots for n in sorted(buckets[slot], key=_oracle_key)]


@st.composite
def _matter_files(draw: st.DrawFn, prefix: str) -> list[tuple[str, list[str]]]:
    """Draw unique file names, each with zero or more section kinds."""
    kinds = st.lists(st.sampled_from([*_ALL_KINDS, "other"]), max_size=3)
    return [
        (f"{prefix}{draw(st.integers(0, 120))}-{i}.xhtml", draw(kinds))
        for i in range(draw(st.integers(0, 12)))
    ]


# Feature: build-commands, Property 10: Fixed-kind matter ordering
@settings(max_examples=100)
@given(
    front=_matter_files("f"),
    back=_matter_files("b"),
    data=st.data(),
)
def test_property_fixed_kind_matter_ordering(
    front: list[tuple[str, list[str]]],
    back: list[tuple[str, list[str]]],
    data: st.DataObject,
) -> None:
    """Property 10: fixed kinds first, halftitlepage or trailing kinds last.

    **Validates: Requirements 8.4, 8.6**
    """
    files = [
        _build((n, "frontmatter", False, k), None, f"id{i}")
        for i, (n, k) in enumerate(front)
    ] + [
        _build((n, "backmatter", False, k), None, f"idb{i}")
        for i, (n, k) in enumerate(back)
    ]
    expected = _oracle_matter(front, FRONT_KINDS, ("halftitlepage",)) + _oracle_matter(
        back, BACK_KINDS, BACK_LAST_KINDS
    )
    shuffled = data.draw(st.permutations(files))
    assert _order(shuffled) == expected


def _oracle_chain(parents: dict[str, str], ident: str) -> str:
    """Root-to-self id chain; ends at an unknown or parentless id."""
    ids = [ident]
    while ids[-1] in parents:
        ids.append(parents[ids[-1]])
    return "/".join(reversed(ids))


# Feature: build-commands, Property 11: Body matter data-parent hierarchy and Sort_Key ordering  # noqa: E501
@settings(max_examples=100)
@given(
    kinds=st.lists(
        st.sampled_from([["chapter"], ["prologue"], []]), min_size=0, max_size=12
    ),
    links=st.lists(st.integers(-2, 11), min_size=12, max_size=12),
    numbers=st.lists(st.integers(0, 120), min_size=12, max_size=12),
    data=st.data(),
)
def test_property_body_hierarchy_and_sort_key(
    kinds: list[list[str]],
    links: list[int],
    numbers: list[int],
    data: st.DataObject,
) -> None:
    """Property 11: prologue first, then Natural_Order of the id chain.

    **Validates: Requirements 8.5, 9.1, 9.2, 9.3, 9.4**
    """
    # link >= 0 and < i: earlier file (acyclic); -1: unknown parent; else: no pair.
    files: list[tuple[Path, LxmlElementTree]] = []
    keys: dict[str, tuple[bool, str]] = {}
    parents: dict[str, str] = {}
    for i, k in enumerate(kinds):
        name = f"b{numbers[i]}-{i}.xhtml"
        link = links[i]
        parent = f"id{link}" if 0 <= link < i else "unknown" if link == -1 else None
        if parent:
            parents[f"id{i}"] = parent
        files.append(_build((name, "bodymatter", False, k), parent, f"id{i}"))
        keys[name] = ("prologue" in k, f"id{i}" if parent else name)
    expected = sorted(
        keys,
        key=lambda n: (
            not keys[n][0],
            _oracle_key(_oracle_chain(parents, keys[n][1]) if keys[n][1] != n else n),
            n,
        ),
    )
    assert _order(data.draw(st.permutations(files))) == expected


# Feature: build-commands, Property 11: Body matter data-parent hierarchy and Sort_Key ordering  # noqa: E501
@settings(max_examples=100)
@given(ring=st.integers(1, 5), extra=st.integers(0, 4), data=st.data())
def test_property_body_data_parent_cycle(
    ring: int, extra: int, data: st.DataObject
) -> None:
    """Property 11: a data-parent cycle raises BuildError naming file and id.

    **Validates: Requirements 9.3, 9.4**
    """
    files = [
        _build(
            (f"c{i}.xhtml", "bodymatter", False, []), f"id{(i + 1) % ring}", f"id{i}"
        )
        for i in range(ring)
    ] + [
        _build((f"e{i}.xhtml", "bodymatter", False, []), None, f"ide{i}")
        for i in range(extra)
    ]
    with pytest.raises(BuildError) as info:
        generate_spine(data.draw(st.permutations(files)))
    message = str(info.value)
    assert any(f"c{i}.xhtml" in message for i in range(ring))
    assert any(f"id{i}" in message for i in range(ring))


# Feature: build-commands, Property 12: Spine duplicate file name guard
@settings(max_examples=100)
@given(
    names=st.lists(st.integers(0, 30), min_size=1, max_size=10, unique=True),
    dup=st.data(),
)
def test_property_spine_duplicate_file_name_guard(
    names: list[int], dup: st.DataObject
) -> None:
    """Property 12: a repeated file name raises BuildError naming both paths.

    **Validates: Requirements 8.9**
    """
    specs = [(f"n{n}.xhtml", "bodymatter", False, ["chapter"]) for n in names]
    files = [_build(s, None, f"id{i}") for i, s in enumerate(specs)]
    assert sorted(_order(files)) == sorted(s[0] for s in specs)  # unique: no error
    victim = dup.draw(st.sampled_from(files))
    other = (Path("other") / victim[0].name, victim[1])
    with pytest.raises(BuildError) as info:
        generate_spine(dup.draw(st.permutations([*files, other])))
    message = str(info.value).replace("\\", "/")
    assert str(victim[0]).replace("\\", "/") in message
    assert str(other[0]).replace("\\", "/") in message


# --- Property 13 (spine half) ------------------------------------------------

_P13_OPF = "http://www.idpf.org/2007/opf"
_P13_NAMES = ["a.xhtml", "b.xhtml", "c.xhtml"]


@st.composite
def _p13_package(draw: st.DrawFn) -> tuple[str, list[str]]:
    """Draw an OPF document and the child tags in document order."""
    tags = draw(
        st.lists(
            st.sampled_from(["spine", "manifest", "guide", "bindings", "metadata"]),
            max_size=7,
        ).filter(lambda ts: ts.count("spine") <= 3)
    )
    text = st.text(alphabet="abc é", max_size=5)
    parts: list[str] = []
    for tag in tags:
        attrs = f' id="{draw(st.sampled_from(["i", "j"]))}" x="{draw(text)}"'
        if tag == "spine":
            refs = "".join(
                f'<itemref idref="{draw(st.sampled_from([*_P13_NAMES, "z"]))}"'
                f' linear="{draw(st.sampled_from(["no", "yes"]))}"'
                f' x="{draw(text)}"/>'
                for _n in range(draw(st.integers(0, 4)))
            )
            parts.append(f"<spine{attrs}>{refs}</spine>")
        else:
            parts.append(f'<{tag}{attrs}><item id="o" href="o"/></{tag}>')
    xml = f'<package xmlns="{_P13_OPF}">' + "".join(parts) + "</package>"
    return xml, tags


def _p13_run(tree: LxmlElementTree) -> LxmlElement:
    """Generate a spine and splice it the way ``build-spine`` does."""
    files = [_file(n) for n in _P13_NAMES]
    spine = generate_spine(files)
    _splice(tree.getroot(), spine)
    return spine


# Feature: build-commands, Property 13: Manifest and spine splice touch only their own element  # noqa: E501
@settings(max_examples=200)
@given(case=_p13_package())
def test_property_spine_splice_touches_only_spine(case: tuple[str, list[str]]) -> None:
    """One spine at the expected place, other nodes intact, second run idempotent.

    **Validates: Requirements 9.5, 9.6, 9.7, 9.8**
    """
    xml, tags = case
    path = Path("package.opf")
    tree = parse_markup(xml, path=path, ns="build-spine")
    root = tree.getroot()
    q = f"{{{_P13_OPF}}}"
    old = root.findall(f"{q}spine")
    old_attrs = dict(old[0].attrib) if old else {}
    previous: dict[str, dict[str, str]] = {}
    for ref in root.iterfind(f"{q}spine/{q}itemref"):
        idref = ref.get("idref")
        assert idref is not None
        previous.setdefault(idref, dict(ref.attrib))
    others_before = [etree.tostring(c, with_tail=False) for c in root if c not in old]
    if old:
        expected: list[str] = []
        for tag in tags:
            if tag != "spine" or "spine" not in expected:
                expected.append(tag)
    else:
        expected = list(tags)
        for anchor in ("manifest", "metadata"):
            if anchor in tags:
                expected.insert(tags.index(anchor) + 1, "spine")
                break
        else:
            expected.append("spine")
    spine = _p13_run(tree)
    assert [etree.QName(c).localname for c in root] == expected
    assert dict(spine.attrib) == old_attrs
    for ref in spine:
        idref = ref.get("idref")
        assert idref is not None
        want = {**previous.get(idref, {}), "idref": idref}
        assert dict(ref.attrib) == want
    others_after = [etree.tostring(c, with_tail=False) for c in root if c is not spine]
    assert others_after == others_before
    first = format_tree(tree, path=path, ns="build-spine")
    again = parse_markup(first, path=path, ns="build-spine")
    _p13_run(again)
    assert format_tree(again, path=path, ns="build-spine") == first
