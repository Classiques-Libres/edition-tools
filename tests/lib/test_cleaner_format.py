# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Focused tests for the markup serializer of ``lib/cleaner.py`` (``format_markup``)."""

import socket
from pathlib import Path

import pytest
from lxml import etree

from classiques_libres_tools.lib.cleaner import format_markup
from classiques_libres_tools.lib.errors import CleanError

DECL = '<?xml version="1.0" encoding="utf-8"?>\n'
XHTML = Path("chapter.xhtml")
NS = 'xmlns="http://www.w3.org/1999/xhtml"'


def _fmt(body: str, path: Path = XHTML) -> str:
    """Format ``body`` and assert idempotence.

    Args:
        body: The markup to format.
        path: The file name, for the suffix rules.

    Returns:
        The Formatted_Output.
    """
    out = format_markup(body, path=path)
    assert format_markup(out, path=path) == out
    return out


def test_block_indentation_and_self_closing() -> None:
    """Block_Elements get one tab per level; empty elements self-close."""
    out = _fmt(
        f'<?xml version="1.0"?>\n<html {NS}><body>\n'
        "<div>  </div>\n<hr/>\n</body></html>"
    )
    assert out == (
        f"{DECL}<html {NS}>\n\t<body>\n\t\t<div/>\n\t\t<hr/>\n\t</body>\n</html>\n"
    )


def test_mixed_content_one_line_and_strip() -> None:
    """Mixed content is one line, whitespace collapsed, own edges stripped."""
    out = _fmt(f"<html {NS}><p>\n  Un   <i> mot </i>\n texte  </p></html>")
    assert "\t<p>Un <i> mot </i> texte</p>\n" in out


def test_adjacent_children_stay_on_one_line() -> None:
    """Two children with no whitespace between them make the element mixed."""
    out = _fmt(f"<html {NS}><p><i>a</i><b>b</b></p></html>")
    assert "\t<p><i>a</i><b>b</b></p>\n" in out


def test_mixed_with_block_descendant_on_one_line() -> None:
    """A mixed element keeps even a block-ish descendant on its line."""
    out = _fmt(f"<html {NS}><div>x<p>\n <i>a</i>\n</p></div></html>")
    assert "\t<div>x<p> <i>a</i> </p></div>\n" in out


def test_br_rule() -> None:
    """``br`` followed by content breaks the line; a final ``br`` does not."""
    out = _fmt(f"<html {NS}><body><p>vers un <br/> vers deux<br/> </p></body></html>")
    assert "\t\t<p>vers un<br/>\n\t\t\tvers deux<br/></p>\n" in out


def test_br_followed_by_element_only_is_idempotent() -> None:
    """``<p><br/><i>b</i></p>`` stays mixed after the inserted break."""
    out = _fmt(f"<html {NS}><p><br/> <i>b</i></p></html>")
    assert "\t<p><br/>\n\t\t<i>b</i></p>\n" in out


def test_br_nested_followed_by_outer_text() -> None:
    """A nested ``br`` breaks when text follows outside its parent."""
    out = _fmt(f"<html {NS}><p>a<i>b<br/></i>c</p>\n<p><i>a<br/></i></p></html>")
    assert "\t<p>a<i>b<br/>\n\t\t</i>c</p>\n" in out
    assert "\t<p>\n\t\t<i>a<br/></i>\n\t</p>\n" in out


def test_comments_and_pis() -> None:
    """Comments and PIs keep their text; own line in blocks, inline in mixed content."""
    out = _fmt(
        f"<!-- pro -->\n<html {NS}>\n<!-- a  b -->\n<?pi x?>\n"
        "<p>a <!--c--> b</p></html>\n<!--end-->"
    )
    assert out == (
        f"{DECL}<!-- pro -->\n<html {NS}>\n\t<!-- a  b -->\n\t<?pi x?>\n"
        "\t<p>a <!--c--> b</p>\n</html>\n<!--end-->\n"
    )


def test_preserved_elements_verbatim() -> None:
    """``pre`` and ``xml:space="preserve"`` content is kept verbatim."""
    src = (
        f"<html {NS}><body><pre>  a\n\t b  </pre>\n"
        '<div xml:space="preserve"> x  <i> y </i></div></body></html>'
    )
    out = _fmt(src)
    assert "\t\t<pre>  a\n\t b  </pre>\n" in out
    assert '\t\t<div xml:space="preserve"> x  <i> y </i></div>\n' in out


def test_protected_spaces_kept_next_to_tags() -> None:
    """U+00A0, U+202F and U+2009 next to tags are never touched."""
    out = _fmt(f"<html {NS}><p>«\u202f<i>texte</i>&#160;: \u2009</p></html>")
    assert "\t<p>«\u202f<i>texte</i>\u00a0: \u2009</p>\n" in out


def test_escaping() -> None:
    """Text escapes ``& < ]]>`` and CR; attributes also ``"``, TAB, LF."""
    out = _fmt(
        f'<html {NS}><p title="a&quot;b&#9;c&#10;d&#13;e">'
        "&#38; &lt; ]]&gt; &gt;&#13;x</p>\n<pre>&#13;</pre></html>"
    )
    assert '<p title="a&quot;b&#9;c&#10;d&#13;e">&amp; &lt; ]]&gt; > x</p>' in out
    assert "<pre>&#13;</pre>" in out
    assert "\r" not in out


def test_xhtml_attribute_order_and_namespaces() -> None:
    """Own namespace declarations first, then attributes sorted by (URI, name)."""
    src = (
        f'<html {NS} xmlns:epub="http://www.idpf.org/2007/ops">'
        '<p id="x" epub:type="z" class="b a" xml:lang="fr">t</p></html>'
    )
    out = _fmt(src)
    assert (
        f'<html {NS} xmlns:epub="http://www.idpf.org/2007/ops">' in out
        and '<p class="a b" id="x" epub:type="z" xml:lang="fr">t</p>' in out
    )


def test_xhtml_doctype_removed_other_doctype_kept() -> None:
    """``.xhtml`` drops the doctype; other files keep its identifiers."""
    out = _fmt(f"<!DOCTYPE html>\n<html {NS}/>")
    assert out == f"{DECL}<html {NS}/>\n"
    doctype = '<!DOCTYPE ncx PUBLIC "-//NISO//DTD ncx 2005-1//EN" "x.dtd">'
    out = _fmt(f'{doctype}\n<ncx b="2" a="1"/>', Path("toc.ncx"))
    assert out == f'{DECL}{doctype}\n<ncx b="2" a="1"/>\n'


def test_svg_style_formatted() -> None:
    """An SVG ``style`` is formatted as CSS, one tab deeper; empty style self-closes."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        "<style>a{fill:red}</style>\n<style> </style></svg>"
    )
    out = _fmt(svg, Path("cover.svg"))
    assert out == (
        f'{DECL}<svg xmlns="http://www.w3.org/2000/svg">\n\t<style>\n\t\ta {{\n'
        "\t\t\tfill: red;\n\t\t}\n\t</style>\n\t<style/>\n</svg>\n"
    )


def test_svg_style_multiline_comment_idempotent() -> None:
    """Continuation lines of a multi-line comment in an SVG ``style`` stay put."""
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg">'
        "<style>/* un\n  deux */ a{fill:red}</style></svg>"
    )
    out = _fmt(svg, Path("cover.svg"))
    assert "\t\t/* un\n\t\t  deux */\n" in out


def test_svg_style_css_error_names_line() -> None:
    """Invalid CSS in an SVG ``style`` raises a CleanError with the file and line."""
    svg = '<svg xmlns="http://www.w3.org/2000/svg">\n\n<style>a{</style></svg>'
    with pytest.raises(CleanError) as info:
        format_markup(svg, path=Path("cover.svg"))
    message = str(info.value)
    assert "cover.svg" in message
    assert "3" in message


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make any socket creation fail, so a network access breaks the test."""

    def refuse(*args: object, **kwargs: object) -> None:
        """Refuse to open a socket."""
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket, "socket", refuse)


def test_br_surrounded_by_spaces() -> None:
    """Whitespace on both sides of a middle ``br`` is removed."""
    out = _fmt(f"<html {NS}><p>a \n <br/> \n b</p></html>")
    assert "\t<p>a<br/>\n\t\tb</p>\n" in out


def test_attribute_strip_and_href_encoding() -> None:
    """Attribute values are stripped; ``href`` values are percent-encoded."""
    out = _fmt(f'<html {NS}><p><a title="  a  b " href=" é z%41#x ">l</a></p></html>')
    assert '<a href="%C3%A9%20z%41#x" title="a  b">l</a>' in out


def test_references_resolved_in_formatted_output() -> None:
    """Named, numeric and two-code-point references become characters, comments not."""
    out = _fmt(
        f'<html {NS}><p title="&nbsp;x&#xA0;y&#160;">a&nbsp;b&#160;c&#xA0;d'
        "&NotNestedGreaterGreater; &#38; &#60;<!-- &nbsp; --></p></html>"
    )
    assert (
        '<p title="\u00a0x\u00a0y\u00a0">a\u00a0b\u00a0c\u00a0d\u2aa2\u0338 &amp; &lt;'
        "<!-- &nbsp; --></p>"
    ) in out
    assert "&#" not in out


@pytest.mark.parametrize("ref", ["&NBSP;", "&#0;", "&#xD800;"])
def test_bad_reference_raises_naming_file(ref: str) -> None:
    """Unknown names and non-XML code points raise a CleanError naming the file."""
    with pytest.raises(CleanError) as info:
        format_markup(f"<html {NS}>\n<p>{ref}</p></html>", path=XHTML)
    assert str(XHTML) in str(info.value)


@pytest.mark.usefixtures("no_network")
def test_external_entity_raises_without_reading(tmp_path: Path) -> None:
    """A SYSTEM entity raises a CleanError naming the file and the entity."""
    secret = tmp_path / "secret.txt"
    secret.write_text("SECRET", encoding="utf-8")
    text = f'<!DOCTYPE r [<!ENTITY ext SYSTEM "{secret.as_uri()}">]>\n<r>&ext;</r>'
    with pytest.raises(CleanError) as info:
        format_markup(text, path=Path("book.opf"))
    message = str(info.value)
    assert "book.opf" in message
    assert "ext" in message
    assert "SECRET" not in message


@pytest.mark.usefixtures("no_network")
def test_undeclared_entity_with_external_dtd_raises() -> None:
    """An external DTD is never loaded, so its entities are undefined."""
    text = (
        '<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" '
        '"http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">\n'
        '<svg xmlns="http://www.w3.org/2000/svg">&undeclared;</svg>'
    )
    with pytest.raises(CleanError) as info:
        format_markup(text, path=Path("cover.svg"))
    assert "cover.svg" in str(info.value)
    assert "undeclared" in str(info.value)


def test_malformed_raises_naming_line() -> None:
    """Malformed markup raises a CleanError naming the file and the line."""
    with pytest.raises(CleanError, match=r"chapter\.xhtml, line 3"):
        format_markup(f"<html {NS}>\n<p>\n<i></b></p></html>", path=XHTML)


def test_xhtml_lowercasing_keeps_svg_case() -> None:
    """XHTML names are lower-cased; SVG names inside XHTML keep their case."""
    out = _fmt(
        f'<HTML {NS}><BODY CLASS="x"><svg xmlns="http://www.w3.org/2000/svg" '
        'viewBox="0 0 1 1"><linearGradient/></svg></BODY></HTML>'
    )
    assert '<body class="x">' in out
    assert 'viewBox="0 0 1 1"' in out
    assert "<linearGradient/>" in out
    assert "HTML" not in out


def test_id_clash_raises() -> None:
    """``ID`` and ``id`` on one element raise a CleanError with line and name."""
    with pytest.raises(CleanError) as info:
        format_markup(f'<html {NS}>\n\n<p ID="a" id="b">t</p></html>', path=XHTML)
    message = str(info.value)
    assert str(XHTML) in message
    assert "3" in message
    assert "id" in message


def test_opf_doctype_kept() -> None:
    """An OPF file keeps its document type declaration."""
    doctype = '<!DOCTYPE package SYSTEM "opf.dtd">'
    out = _fmt(f"{doctype}\n<package/>", Path("content.opf"))
    assert out == f"{DECL}{doctype}\n<package/>\n"


PROTECTED = "\u00a0\u202f\u2009"


def test_french_chapter_protected_spaces() -> None:
    """French spacing keeps every Protected_Space, in order, next to the same tags."""
    src = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        f'<html {NS} xml:lang="fr">\n<body>\n<section>\n'
        "<p>«&#160;Bonjour&nbsp;!&#xA0;»   dit-il.\n"
        "«\u202f<i>Vraiment</i>\u202f?\u202f» Oui\u00a0; voici\n"
        "<i>texte</i>&#160;: <em>\u202fsuite</em>.</p>\n"
        "</section>\n</body>\n</html>\n"
    )
    out = _fmt(src)
    expected = "\u00a0\u00a0\u00a0\u202f\u202f\u202f\u00a0\u00a0\u202f"
    text = "".join(etree.fromstring(out.encode()).itertext())
    assert "".join(c for c in text if c in PROTECTED) == expected
    for piece in (
        "«\u00a0Bonjour\u00a0!\u00a0»",
        "«\u202f<i>Vraiment</i>\u202f?\u202f»",
        "Oui\u00a0;",
        "<i>texte</i>\u00a0:",
        "<em>\u202fsuite</em>",
    ):
        assert piece in out
