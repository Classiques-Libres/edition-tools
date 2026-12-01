# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Project loader and write helper shared by the Project_Commands.

Locates the package file (Metadata_File) from ``src/META-INF/container.xml``,
exposes its content directory, manifest and spine, and writes the changed trees
of a run. Used by ``build-manifest``, ``build-spine`` and ``build-toc``.
"""

import logging
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote

from lxml import etree

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import (
    format_tree,
    parse_markup,
    read_text,
    replace_file,
)
from classiques_libres_tools.lib.errors import BuildError, CleanError

logger = logging.getLogger(__name__)
t = I18n("build-manifest", None)
_ = t.gettranslation

OPF_NAMESPACE = "http://www.idpf.org/2007/opf"
CONTAINER_NAMESPACE = "urn:oasis:names:tc:opendocument:xmlns:container"

_OPF = f"{{{OPF_NAMESPACE}}}"
_XML_WS = re.compile(r"[ \t\r\n]+")


@dataclass(frozen=True)
class Project:
    """A located ebook project.

    Attributes:
        directory: The Project_Directory, as given.
        metadata_path: The resolved Metadata_File.
        metadata_tree: The parsed Metadata_File.
        content_dir: The Content_Directory (parent of the Metadata_File).
    """

    directory: Path
    metadata_path: Path
    metadata_tree: etree._ElementTree
    content_dir: Path


def _read_tree(path: Path, *, ns: str) -> etree._ElementTree:
    """Read and parse a markup file, letting ``CleanError`` through.

    Args:
        path: The file.
        ns: The locale namespace of the error messages.

    Returns:
        The parsed document.
    """
    text, _data = read_text(path, ns=ns)
    return parse_markup(text, path=path, ns=ns)


def load_project(directory: Path, *, ns: str) -> Project:
    """Locate and parse the Container_File and the Metadata_File.

    Args:
        directory: The Project_Directory.
        ns: The locale namespace of the error messages.

    Returns:
        The loaded project.

    Raises:
        BuildError: If the Container_File or the Metadata_File is unusable; the
            message names the directory or the Metadata_File and the cause.
    """
    container = directory / "src" / "META-INF" / "container.xml"
    try:
        root = _read_tree(container, ns=ns).getroot()
    except CleanError as error:
        raise BuildError(
            _("error.container-missing", ns).format(path=directory, reason=error)
        ) from error
    full_path = next(
        (
            value
            for rootfile in root.iter(f"{{{CONTAINER_NAMESPACE}}}rootfile")
            if (value := rootfile.get("full-path"))
        ),
        None,
    )
    if full_path is None:
        raise BuildError(
            _("error.container-missing", ns).format(
                path=directory,
                reason=_("error.no-rootfile", ns).format(path=container),
            )
        )
    metadata_path = (directory / "src" / full_path).resolve()
    try:
        tree = _read_tree(metadata_path, ns=ns)
    except CleanError as error:
        raise BuildError(
            _("error.metadata-missing", ns).format(path=metadata_path, reason=error)
        ) from error
    if tree.getroot().tag != f"{_OPF}package":
        raise BuildError(
            _("error.metadata-missing", ns).format(
                path=metadata_path,
                reason=_("error.not-package", ns).format(path=metadata_path),
            )
        )
    return Project(directory, metadata_path, tree, metadata_path.parent)


def content_files(content_dir: Path, *, exclude: Path | None = None) -> list[Path]:
    """List the Content_Files under the Content_Directory.

    Args:
        content_dir: The Content_Directory.
        exclude: The Metadata_File, left out of the result.

    Returns:
        Resolved paths in ascending order; dot-named directories are not entered
        and dot-named files are left out.
    """
    files: list[Path] = []
    for root, dirnames, filenames in os.walk(content_dir):
        dirnames[:] = [name for name in dirnames if not name.startswith(".")]
        files.extend(
            path
            for name in filenames
            if not name.startswith(".")
            and (path := (Path(root) / name).resolve()) != exclude
        )
    return sorted(files)


def manifest_item(tree: etree._ElementTree, idref: str) -> etree._Element | None:
    """Find the manifest ``item`` whose ``id`` is ``idref``.

    Args:
        tree: The parsed Metadata_File.
        idref: The ``id`` to find.

    Returns:
        The first matching ``item``, or ``None``.
    """
    return next(
        (
            item
            for item in tree.getroot().iterfind(f"{_OPF}manifest/{_OPF}item")
            if item.get("id") == idref
        ),
        None,
    )


def _item_path(project: Project, item: etree._Element) -> Path:
    """Resolve the ``href`` of a manifest item against the Content_Directory.

    Args:
        project: The project.
        item: A manifest ``item``.

    Returns:
        The resolved path (percent escapes decoded).
    """
    return (project.content_dir / unquote(item.get("href", ""))).resolve()


def spine_files(project: Project, *, ns: str) -> list[tuple[str, Path]]:
    """List the Spine_Files in spine order.

    Args:
        project: The project.
        ns: The locale namespace of the error messages.

    Returns:
        ``(idref, resolved path)`` for each ``itemref`` of the first ``spine``.

    Raises:
        BuildError: If there is no ``spine`` or an ``idref`` has no manifest item.
    """
    path = project.metadata_path
    spine = project.metadata_tree.getroot().find(f"{_OPF}spine")
    if spine is None:
        raise BuildError(_("error.no-spine", ns).format(path=path))
    files = []
    for itemref in spine.iterfind(f"{_OPF}itemref"):
        idref = itemref.get("idref", "")
        item = manifest_item(project.metadata_tree, idref)
        if item is None:
            raise BuildError(
                _("error.unknown-idref", ns).format(path=path, idref=idref)
            )
        files.append((idref, _item_path(project, item)))
    return files


def toc_path(project: Project, *, ns: str) -> Path:
    """Find the Toc_File.

    Args:
        project: The project.
        ns: The locale namespace of the error messages.

    Returns:
        The resolved path of the first manifest ``item`` with the property ``nav``.

    Raises:
        BuildError: If no ``item`` has that property.
    """
    for item in project.metadata_tree.getroot().iterfind(f"{_OPF}manifest/{_OPF}item"):
        if "nav" in _XML_WS.split(item.get("properties", "")):
            return _item_path(project, item)
    raise BuildError(_("error.no-nav-item", ns).format(path=project.metadata_path))


def replace_or_insert(
    package: etree._Element,
    tag: str,
    new_element: etree._Element,
    *,
    after: str | Sequence[str] | None,
    at_start: bool = False,
) -> None:
    """Put ``new_element`` where the ``tag`` element(s) of ``package`` are.

    Every existing OPF ``tag`` child is replaced, the first in place and the
    others removed. With none, the element goes after the first existing child
    named by ``after`` (tried in order), else first (``at_start``) or last.

    Args:
        package: The ``package`` element.
        tag: The local name of the element to replace.
        new_element: The generated element.
        after: Local name(s) of the sibling(s) to insert after.
        at_start: Insert as first child when no ``after`` sibling exists.
    """
    existing = package.findall(f"{_OPF}{tag}")
    if existing:
        new_element.tail = existing[0].tail
        package.replace(existing[0], new_element)
        for extra in existing[1:]:
            package.remove(extra)
        return
    names = [after] if isinstance(after, str) else list(after or ())
    anchor = next(
        (a for name in names if (a := package.find(f"{_OPF}{name}")) is not None),
        None,
    )
    # The new element takes the whitespace that followed its neighbour, so an
    # indented package is not turned into mixed content (written on one line).
    indent = package.text if len(package) else None
    if anchor is not None:
        tail = anchor.tail
        anchor.addnext(new_element)
        anchor.tail = indent if new_element.getnext() is None else tail
        new_element.tail = tail
    elif at_start:
        package.insert(0, new_element)
        new_element.tail = indent
    else:
        last = package[-1] if len(package) else None
        tail = last.tail if last is not None else None
        package.append(new_element)
        if last is not None:
            last.tail = indent
        new_element.tail = tail


def write_changed(
    queued: Sequence[tuple[Path, etree._ElementTree]], *, ns: str
) -> list[Path]:
    """Write the queued trees whose formatted bytes differ from the disk.

    Every tree is formatted and compared before the first write, so a failure
    there writes nothing. Files are replaced atomically, permission bits kept.

    Args:
        queued: ``(path, tree)`` pairs of the whole run.
        ns: The locale namespace of the messages.

    Returns:
        The files written.

    Raises:
        CleanError: If a tree cannot be formatted or a file cannot be written;
            on a write failure a warning lists the files already rewritten.
    """
    outputs = []
    for path, tree in queued:
        encoded = format_tree(tree, path=path, ns=ns).encode("utf-8")
        if encoded != read_text(path, ns=ns)[1]:
            outputs.append((path, encoded))
    rewritten: list[Path] = []
    try:
        for path, encoded in outputs:
            replace_file(path, encoded, ns=ns)
            rewritten.append(path)
    except CleanError:
        if rewritten:
            paths = ", ".join(str(path) for path in rewritten)
            logger.warning(_("warning.rewritten", ns).format(paths=paths))
        else:
            logger.warning(_("warning.none-rewritten", ns))
        raise
    return rewritten
