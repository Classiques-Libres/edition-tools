# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Fill the packaged draft templates with book metadata and write them to disk.

Adapted from the template substitution done by Standard Ebooks'
``se create-draft``, but using lxml trees instead of text substitution so that
any metadata value is escaped correctly.
"""

import re
import uuid
from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib.cleaner import format_markup
from edition_tools.lib.css_formatter import format_css
from edition_tools.lib.errors import DraftBuilderError
from edition_tools.lib.licenses import (
    DEFAULT_LICENSE,
    LICENSE_KEY_SUFFIXES,
    LICENSE_URLS,
    is_attribution,
    normalize_license,
)
from edition_tools.lib.template_strings import load_strings
from edition_tools.lib.typography.registry import apply_typography
from edition_tools.lib.xhtml import XHTML_NAMESPACE
from edition_tools.lib.xml_writer import parse_xml

t = I18n("create-draft", None)
_ = t.gettranslation

_PLACEHOLDER_RE = re.compile(r"\{\{([A-Z_]+|T:[^{}]+)\}\}")

# Templates written under ``text/`` (all but toc.xhtml and content.opf).
_TEXT_TEMPLATES = ("titlepage", "colophon", "imprint", "uncopyright")
_OPTIONAL_IDS = {
    "translator": ("translator", "translator-role"),
    "illustrator": ("illustrator", "illustrator-role"),
    "source_url": ("source", "source-credit"),
    "email": ("email",),
}
_UNAVAILABLE_OPF_VALUES = frozenset(
    {
        "TITLE_WIKI_URL",
        "AUTHOR_FILE_AS",
        "AUTHOR_WIKI_URL",
        "DESCRIPTION_SHORT",
        "DESCRIPTION_LONG",
        "SOURCE_NAME",
        "PRODUCER",
        "PRODUCER_FILE_AS",
        "ARTIST",
        "ARTIST_FILE_AS",
        "ARTIST_URL",
        "SUBJECT",
        "CREATED",
        "CODE_REPOSITORY_URL",
    }
)


@dataclass(frozen=True)
class DraftMetadata:
    """Metadata describing a draft ebook."""

    authors: list[str]
    title: str
    language_tag: str
    translator: str | None = None
    illustrator: str | None = None
    email: str | None = None
    source_url: str | None = None
    license: str = DEFAULT_LICENSE


def _load(name: str) -> bytes:
    """Return the bytes of the packaged template ``name``."""
    return (files("edition_tools") / "data" / "templates" / name).read_bytes()


def _write_markup(path: Path, root: LxmlElement) -> None:
    """Write ``root`` to ``path`` in ``clean``'s formatted output.

    The tree is serialized then re-parsed by ``format_markup`` (rules chosen by
    the ``path`` suffix), so the template's leading comment is dropped and
    ``clean`` leaves the file unchanged.

    Raises:
        CleanError: If the markup cannot be formatted.
    """
    text = format_markup(etree.tostring(root, encoding="unicode"), path=path)
    path.write_bytes(text.encode("utf-8"))


def _parse_template(name: str) -> LxmlElement:
    """Parse template ``name``; the leading comment lies outside the root."""
    return parse_xml(_load(name))


def _values(metadata: DraftMetadata) -> dict[str, str]:
    """Map placeholder names to values (absent optional fields map to ``""``)."""
    license_id = normalize_license(metadata.license)
    return {
        "TITLE": metadata.title,
        "TITLE_FILE_AS": metadata.title,
        "AUTHOR": ", ".join(metadata.authors),
        "LANGUAGE": metadata.language_tag,
        "IDENTIFIER": f"urn:uuid:{uuid.uuid4()}",
        "MODIFIED": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "TRANSLATOR": metadata.translator or "",
        "ILLUSTRATOR": metadata.illustrator or "",
        "SOURCE_URL": metadata.source_url or "",
        "EMAIL": metadata.email or "",
        "LICENSE_URL": LICENSE_URLS[license_id],
    }


def _fill(root: LxmlElement, values: dict[str, str], metadata: DraftMetadata) -> None:
    """Replace every ``{{NAME}}`` and ``{{T:key}}`` in one pass.

    Covers element text, tails and attribute values. Values are inserted as is;
    translated strings get the typography of the book language once. The
    ``license-<id>-*`` strings of the selected license override the generic
    ``uncopyright-*`` keys.

    Raises:
        DraftBuilderError: If a ``{{T:key}}`` has no string.
    """
    language_tag = metadata.language_tag
    strings = load_strings(language_tag)
    license_id = normalize_license(metadata.license)
    for suffix in LICENSE_KEY_SUFFIXES:
        generic = "license-name" if suffix == "name" else suffix
        strings[f"uncopyright-{generic}"] = strings[f"license-{license_id}-{suffix}"]

    def lookup(m: re.Match[str]) -> str:
        name = m.group(1)
        if name.startswith("T:"):
            key = name[2:]
            if key not in strings:
                raise DraftBuilderError(_("error.unresolved-key").format(key=key))
            return apply_typography(language_tag, strings[key])
        if name == "LICENSE":
            return apply_typography(language_tag, strings[f"license-{license_id}-name"])
        return values[name]

    def sub(text: str) -> str:
        return _PLACEHOLDER_RE.sub(lookup, text)

    for el in root.iter(etree.Element):
        if el.text:
            el.text = sub(el.text)
        if el is not root and el.tail:
            el.tail = sub(el.tail)
        for key, val in el.attrib.items():
            el.set(key, sub(val))


def _remove_absent(root: LxmlElement, metadata: DraftMetadata) -> None:
    """Remove optional elements whose field is empty, and the CC0 source credit."""
    for field, ids in _OPTIONAL_IDS.items():
        if getattr(metadata, field):
            continue
        for el_id in ids:
            for el in root.xpath(f"//*[@id='{el_id}']"):
                el.getparent().remove(el)
    if not is_attribution(normalize_license(metadata.license)):
        for el in root.xpath("//*[@id='source-credit']"):
            el.getparent().remove(el)


def _render(name: str, metadata: DraftMetadata) -> LxmlElement:
    """Return template ``name`` with optional elements pruned and values filled."""
    root = _parse_template(name)
    _remove_absent(root, metadata)
    return root


def _opf_with_authors(metadata: DraftMetadata, values: dict[str, str]) -> LxmlElement:
    """Build the filled OPF tree, with one creator/role pair per author."""
    root = _render("content.opf", metadata)
    for el in list(root.iter(etree.Element)):
        text = " ".join((el.text or "", *el.attrib.values()))
        if not any(
            m.group(1) in _UNAVAILABLE_OPF_VALUES
            for m in _PLACEHOLDER_RE.finditer(text)
        ):
            continue
        el_id = el.get("id")
        if el_id:
            for refinement in root.xpath("//*[@refines=$ref]", ref=f"#{el_id}"):
                refinement.getparent().remove(refinement)
        parent = el.getparent()
        if parent is not None:
            parent.remove(el)
    for el in root.xpath(
        "//*[@id='cover.xhtml' or @idref='cover.xhtml' "
        "or (@name='cover' and @content='cover.xhtml')]"
    ):
        el.getparent().remove(el)
    _fill(root, values, metadata)
    creator = root.xpath("//*[@id='author-1']")[0]
    role = creator.getnext()
    creator.text = metadata.authors[0]
    anchor = role
    for n, author in enumerate(metadata.authors[1:], start=2):
        new_creator, new_role = deepcopy(creator), deepcopy(role)
        new_creator.set("id", f"author-{n}")
        new_creator.text = author
        new_role.set("refines", f"#author-{n}")
        anchor.addnext(new_creator)
        new_creator.addnext(new_role)
        anchor = new_role
    return root


def write_metadata_files(epub_dir: Path, metadata: DraftMetadata) -> None:
    """Write content.opf, toc, titlepage, colophon, imprint, uncopyright, core.css.

    Args:
        epub_dir: The ``src/epub`` directory (created if missing, with ``css``
            and ``text`` subdirectories).
        metadata: Values to fill into the templates.
    """
    text_dir = epub_dir / "text"
    css_dir = epub_dir / "css"
    text_dir.mkdir(parents=True, exist_ok=True)
    css_dir.mkdir(parents=True, exist_ok=True)
    values = _values(metadata)

    _write_markup(epub_dir / "content.opf", _opf_with_authors(metadata, values))

    toc = _render("toc.xhtml", metadata)
    _fill(toc, values, metadata)
    _write_markup(epub_dir / "toc.xhtml", toc)

    for name in _TEXT_TEMPLATES:
        root = _render(f"{name}.xhtml", metadata)
        _fill(root, values, metadata)
        _write_markup(text_dir / f"{name}.xhtml", root)

    css_path = css_dir / "core.css"
    css = format_css(_load("core.css").decode("utf-8"), path=css_path)
    css_path.write_bytes(css.encode("utf-8"))


def write_body(
    epub_dir: Path, metadata: DraftMetadata, body_xhtml: str | None = None
) -> None:
    """Write ``text/body.xhtml``, a stub section or the given body content.

    Args:
        epub_dir: The ``src/epub`` directory.
        metadata: Supplies the language and title.
        body_xhtml: Well-formed XHTML (no namespace declaration needed) to place
            inside ``<body>``, or ``None`` to keep the template's stub section.

    Raises:
        lxml.etree.XMLSyntaxError: If ``body_xhtml`` is not well-formed.
    """
    root = _parse_template("body.xhtml")
    _fill(root, _values(metadata), metadata)
    if body_xhtml:
        wrapper = parse_xml(
            f'<body xmlns="{XHTML_NAMESPACE}">{body_xhtml}</body>'.encode()
        )
        body = root.find(f"{{{XHTML_NAMESPACE}}}body")
        if body is None:
            raise DraftBuilderError("Body template has no body element")
        for stub in list(body):
            body.remove(stub)  # drop the template's stub section
        body.text = wrapper.text
        body.extend(list(wrapper))
    text_dir = epub_dir / "text"
    text_dir.mkdir(parents=True, exist_ok=True)
    _write_markup(text_dir / "body.xhtml", root)


def write_logo(epub_dir: Path) -> None:
    """Write ``images/logo.svg``, the publisher logo the colophon and imprint show."""
    path = epub_dir / "images" / "logo.svg"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = format_markup(_load("logo.svg").decode("utf-8"), path=path)
    path.write_bytes(text.encode("utf-8"))


def write_mimetype(directory: Path) -> None:
    """Write the ``mimetype`` file (no trailing newline) into ``directory``."""
    (directory / "mimetype").write_bytes(b"application/epub+zip")


def write_container(meta_inf_dir: Path) -> None:
    """Write ``container.xml`` into ``meta_inf_dir`` (created if missing)."""
    meta_inf_dir.mkdir(parents=True, exist_ok=True)
    _write_markup(meta_inf_dir / "container.xml", _parse_template("container.xml"))
