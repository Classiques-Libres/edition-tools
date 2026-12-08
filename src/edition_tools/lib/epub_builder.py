# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Epub_Builder: package an ebook project into an EPUB 3 archive in memory.

Adapted from the Standard Ebooks tools ``se build`` (``se/se_epub_build.py``),
narrowed to one EPUB 3 output. The project is only read; the build
transformations (release timestamp, Proof_Mode) apply to in-memory copies, and
the archive is returned as bytes for the caller to write.
"""

import datetime
import io
import logging
import re
import zipfile
from collections.abc import Mapping
from pathlib import Path
from time import time
from urllib.parse import unquote, urlsplit

from lxml import etree
from lxml.etree import _Element as LxmlElement  # pyright: ignore[reportPrivateUsage]
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib import opf_project, slug
from edition_tools.lib.cleaner import format_tree, parse_markup
from edition_tools.lib.errors import BuildError, CleanError
from edition_tools.lib.files import read_text
from edition_tools.lib.xhtml import (
    DC_NAMESPACE,
    OPF_NAMESPACE,
    XHTML_NAMESPACE,
    localname,
)

_logger = logging.getLogger(__name__)
t = I18n("build", None)
_ = t.gettranslation

PROOF_CSS = """
.proof-nbsp {
\tbackground-color: #ffe0a0;
}

.proof-nnbsp {
\tbackground-color: #a0e0ff;
}

.proof-wj {
\tbackground-color: #c0ffa0;
}

.proof-nbh {
\tbackground-color: #ffa0d0;
}
"""
"""Rules appended to every ``.css`` file in Proof_Mode (Requirement 15.3)."""

_PROOF_CLASSES = {
    "\u00a0": "proof-nbsp",
    "\u202f": "proof-nnbsp",
    "\u2060": "proof-wj",
    "\u2011": "proof-nbh",
}
_PROOF_SPLIT = re.compile("([\u00a0\u202f\u2060\u2011])")
_PROOF_SKIPPED = frozenset({"head", "style", "script", "title"})
_MIMETYPE = b"application/epub+zip"
_ZIP_MIN = (1980, 1, 1, 0, 0, 0)
_ZIP_MAX = (2107, 12, 31, 23, 59, 58)
_DC_IDENTIFIER = f"{{{DC_NAMESPACE}}}identifier"
_DC_TITLE = f"{{{DC_NAMESPACE}}}title"
_OPF = f"{{{OPF_NAMESPACE}}}"


def _utc(timestamp: int, value: str, *, ns: str) -> datetime.datetime:
    """Convert a timestamp to a UTC datetime or raise ``BuildError``."""
    try:
        return datetime.datetime.fromtimestamp(timestamp, datetime.UTC)
    except (OverflowError, OSError, ValueError) as error:
        raise BuildError(
            _("error.invalid-source-date-epoch", ns).format(value=value)
        ) from error


def release_timestamp(env: Mapping[str, str], *, ns: str = "build") -> int:
    """Return the Release_Timestamp (Requirements 14.2, 14.3).

    Args:
        env: The environment (``os.environ``).
        ns: The locale namespace of the error messages.

    Returns:
        ``SOURCE_DATE_EPOCH`` when set, else the current UTC time in seconds.

    Raises:
        BuildError: ``SOURCE_DATE_EPOCH`` is set but is not a non-negative
            decimal integer.
    """
    value = env.get("SOURCE_DATE_EPOCH")
    if value is None:
        return int(time())
    if not (value.isascii() and value.isdecimal()):
        raise BuildError(_("error.invalid-source-date-epoch", ns).format(value=value))
    _utc(int(value), value, ns=ns)
    return int(value)


def _identifier(project: opf_project.Project, *, ns: str) -> str:
    """Return the first non-empty ``dc:identifier`` text or raise."""
    text = next(
        (
            e.text.strip()
            for e in project.metadata_tree.getroot().iter(_DC_IDENTIFIER)
            if e.text and e.text.strip()
        ),
        None,
    )
    if text is None:
        raise BuildError(
            _("error.missing-element", ns).format(
                path=project.metadata_path, element="dc:identifier"
            )
        )
    return text


def epub_stem(project: opf_project.Project, *, ns: str = "build") -> str:
    """Build the Epub_Stem from the first ``dc:identifier`` (Requirement 12.2).

    Args:
        project: The loaded project.
        ns: The locale namespace of the error messages.

    Returns:
        The slugified path segments of the identifier (scheme and host removed
        for a URL), joined by ``_``.

    Raises:
        BuildError: No identifier, or an empty stem.
    """
    identifier = _identifier(project, ns=ns)
    parts = urlsplit(identifier)
    text = parts.path if parts.netloc else identifier
    segments: list[str] = []
    for segment in text.split("/"):
        try:
            segments.append(slug.slugify(segment))
        except ValueError:
            continue  # a segment with no letter or digit adds nothing
    stem = "_".join(segments)
    if not stem:
        raise BuildError(_("error.empty-stem", ns).format(identifier=identifier))
    return stem


def _split_proof(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Cut a text into its lead and ``(no-break char, text after it)`` pairs."""
    parts = _PROOF_SPLIT.split(text)
    return parts[0], list(zip(parts[1::2], parts[2::2], strict=True))


def _proof_span(char: str, after: str) -> LxmlElement:
    """Make the ``proof-*`` span of one no-break character."""
    span = etree.Element(f"{{{XHTML_NAMESPACE}}}span")
    span.set("class", _PROOF_CLASSES[char])
    span.text = char
    span.tail = after or None
    return span


def _proof_children(element: LxmlElement) -> None:
    """Wrap the no-break characters below ``element`` (text and children tails)."""
    for child in list(element):
        if isinstance(child.tag, str) and localname(child) not in _PROOF_SKIPPED:
            _proof_children(child)
        if child.tail:
            lead, pairs = _split_proof(child.tail)
            child.tail = lead or None
            for offset, (char, after) in enumerate(pairs, 1):
                element.insert(element.index(child) + offset, _proof_span(char, after))
    if element.text:
        lead, pairs = _split_proof(element.text)
        element.text = lead or None
        for index, (char, after) in enumerate(pairs):
            element.insert(index, _proof_span(char, after))


def apply_proof_mode(tree: LxmlElementTree) -> None:
    """Wrap each no-break character in its ``proof-*`` span, in place.

    The text and tails of every element except ``head``, ``style``, ``script``
    and ``title`` are processed; attribute values are never touched
    (Requirement 15.2).

    Args:
        tree: The parsed XHTML_File.
    """
    root = tree.getroot()
    if localname(root) not in _PROOF_SKIPPED:
        _proof_children(root)


def _stamp(tree: LxmlElementTree, moment: str, *, path: Path, ns: str) -> None:
    """Set every ``dcterms:modified`` text, or add one (Requirements 14.1, 14.4)."""
    root = tree.getroot()
    metas = [
        m for m in root.iter(f"{_OPF}meta") if m.get("property") == "dcterms:modified"
    ]
    if not metas:
        metadata = root.find(f"{_OPF}metadata")
        if metadata is None:
            raise BuildError(
                _("error.missing-element", ns).format(path=path, element="metadata")
            )
        meta = etree.SubElement(metadata, f"{_OPF}meta")
        meta.set("property", "dcterms:modified")
        metas = [meta]
    for meta in metas:
        meta.text = moment


def _check_manifest(project: opf_project.Project, *, ns: str) -> None:
    """Raise if a local manifest item has no file (Requirement 12.3)."""
    manifest = project.metadata_tree.getroot().iterfind(f"{_OPF}manifest/{_OPF}item")
    for item in manifest:
        parts = urlsplit(item.get("href", ""))
        if parts.scheme or parts.netloc:
            continue  # remote resource
        path = project.content_dir / unquote(parts.path)
        if not path.is_file():
            raise BuildError(_("error.manifest-file-missing", ns).format(path=path))


def _read(path: Path, *, ns: str) -> bytes:
    """Read a file's bytes, turning ``OSError`` into ``BuildError``."""
    try:
        return path.read_bytes()
    except OSError as error:
        raise BuildError(
            _("error.read", ns).format(path=path, reason=error.strerror or str(error))
        ) from error


def _proof_xhtml(path: Path, *, ns: str) -> bytes:
    """Return an XHTML_File in Proof_Mode, in Formatted_Output form."""
    text, _data = read_text(path, ns=ns)
    tree = parse_markup(text, path=path, ns=ns)
    apply_proof_mode(tree)
    return format_tree(tree, path=path, ns=ns).encode("utf-8")


def _zip_date(moment: datetime.datetime) -> tuple[int, int, int, int, int, int]:
    """Return the ZIP ``date_time`` of a moment, clamped to the ZIP range."""
    value = moment.timetuple()[:6]
    return max(_ZIP_MIN, min(_ZIP_MAX, value))


def _build_entries(
    directory: Path, *, proof: bool, moment: datetime.datetime, ns: str
) -> dict[str, bytes]:
    """Read every file of ``src`` into ``{Archive_Path: bytes}`` (Req 12, 14, 15)."""
    project = opf_project.load_project(directory, ns=ns)
    _identifier(project, ns=ns)
    if not any(
        e.text and e.text.strip()
        for e in project.metadata_tree.getroot().iter(_DC_TITLE)
    ):
        raise BuildError(
            _("error.missing-element", ns).format(
                path=project.metadata_path, element="dc:title"
            )
        )
    epub_stem(project, ns=ns)
    _check_manifest(project, ns=ns)
    _stamp(
        project.metadata_tree,
        moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
        path=project.metadata_path,
        ns=ns,
    )
    source = (directory / "src").resolve()
    entries: dict[str, bytes] = {}
    for path in opf_project.content_files(source):
        name = path.relative_to(source).as_posix()
        if name == "mimetype":
            continue  # constant entry, Requirement 13.8
        if path == project.metadata_path:
            data = format_tree(project.metadata_tree, path=path, ns=ns).encode("utf-8")
        elif proof and path.suffix == ".xhtml":
            data = _proof_xhtml(path, ns=ns)
        elif proof and path.suffix == ".css":
            data = _read(path, ns=ns)
            if data and not data.endswith(b"\n"):
                data += b"\n"
            data += PROOF_CSS.encode("utf-8")
        else:
            data = _read(path, ns=ns)
        entries[name] = data
    return entries


def build_project(
    directory: Path, *, proof: bool, timestamp: int, ns: str = "build"
) -> bytes:
    """Build the Epub_File bytes in memory (Requirements 12 to 15).

    The Project_Directory is only read.

    Args:
        directory: The Project_Directory.
        proof: Build the Proof_Mode variant.
        timestamp: The Release_Timestamp.
        ns: The locale namespace of the error messages.

    Returns:
        The ZIP archive.

    Raises:
        BuildError: A precondition fails or a file cannot be read or parsed.
    """
    moment = _utc(timestamp, str(timestamp), ns=ns)
    try:
        entries = _build_entries(directory, proof=proof, moment=moment, ns=ns)
    except CleanError as error:
        raise BuildError(str(error)) from error
    date_time = _zip_date(moment)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data, stored in [("mimetype", _MIMETYPE, True)] + [
            (n, entries[n], False) for n in sorted(entries)
        ]:
            info = zipfile.ZipInfo(name, date_time)
            info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3  # same bytes on every platform
            archive.writestr(info, data)
    return buffer.getvalue()
