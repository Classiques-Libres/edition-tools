# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build a draft ebook project atomically.

Adapted from the skeleton creation of ``se create-draft`` in Standard Ebooks tools
(https://github.com/standardebooks/tools). The whole project is built in a
temporary directory next to the target and renamed into place only on success.
"""

import dataclasses
import logging
import shutil
import tempfile
from pathlib import Path
from xml.sax.saxutils import escape

from lxml import etree

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import format_tree
from classiques_libres_tools.lib.errors import BuildError, DraftBuilderError
from classiques_libres_tools.lib.gutenberg_importer import (
    ImportResult,
    select_importer,
)
from classiques_libres_tools.lib.licenses import normalize_license
from classiques_libres_tools.lib.metadata_writer import (
    DraftMetadata,
    write_body,
    write_container,
    write_logo,
    write_metadata_files,
    write_mimetype,
)
from classiques_libres_tools.lib.slug import author_slug, slugify
from classiques_libres_tools.lib.typography.registry import apply_typography
from classiques_libres_tools.lib.xml_writer import parse_xml

logger = logging.getLogger(__name__)
t = I18n("create-draft", None)
_ = t.gettranslation


def resolve_source(source_url: str) -> ImportResult:
    """Fetch and convert ``source_url`` with the importer matching its host.

    Lets a caller read author/title from the import, then pass the result to
    :func:`build_draft` as ``imported`` without downloading twice.

    Args:
        source_url: A Gutenberg or Wikibooks URL.

    Returns:
        The import result.

    Raises:
        DraftBuilderError: On unsupported URLs or import failure.
    """
    return select_importer(source_url)(source_url)


def _typographify(body_xhtml: str, language_tag: str) -> str:
    """Apply typography once to the text nodes of ``body_xhtml``, keeping markup."""
    root = parse_xml(f"<body>{body_xhtml}</body>".encode())
    for el in root.iter(etree.Element):
        if el.text:
            el.text = apply_typography(language_tag, el.text)
        if el is not root and el.tail:
            el.tail = apply_typography(language_tag, el.tail)
    parts = [escape(root.text or "")]
    parts += [etree.tostring(c, encoding="unicode") for c in root]
    return "".join(parts)


def _build(tmp: Path, metadata: DraftMetadata, body: str | None) -> None:
    """Write the whole project skeleton into ``tmp``."""
    epub_dir = tmp / "src" / "epub"
    (epub_dir / "images").mkdir(parents=True)
    write_container(tmp / "src" / "META-INF")
    write_metadata_files(epub_dir, metadata)
    if body:
        body = _typographify(body, metadata.language_tag)
    write_body(epub_dir, metadata, body)
    write_mimetype(tmp)
    write_logo(epub_dir)
    _regenerate_toc(tmp)


def _regenerate_toc(project_dir: Path) -> None:
    """Make the Toc_File the ``build-toc`` output, so a fresh draft lints clean.

    A body whose headings give no ToC entry keeps the template's ToC.
    """
    from classiques_libres_tools.commands import build_toc

    try:
        written = build_toc._build(project_dir, stdout=False)
    except BuildError:
        return
    path, tree = written
    path.write_bytes(format_tree(tree, path=path, ns="create-draft").encode("utf-8"))


def _swap_in(tmp: Path, project_dir: Path, force: bool) -> None:
    """Move ``tmp`` to ``project_dir``, replacing an existing one when forced."""
    backup: Path | None = None
    if force and (project_dir.exists() or project_dir.is_symlink()):
        backup = project_dir.with_name(f".{project_dir.name}.old")
        shutil.rmtree(backup, ignore_errors=True)
        project_dir.rename(backup)
    try:
        tmp.replace(project_dir)
    except BaseException:
        if backup is not None:
            backup.rename(project_dir)
        raise
    if backup is not None:
        shutil.rmtree(backup, ignore_errors=True)


def build_draft(
    metadata: DraftMetadata,
    output_dir: Path,
    *,
    source_url: str | None,
    force: bool,
    imported: ImportResult | None = None,
) -> Path:
    """Create the project directory for ``metadata`` under ``output_dir``.

    Args:
        metadata: Draft metadata (author, title and language already resolved).
        output_dir: Existing directory that will contain the project.
        source_url: Optional Gutenberg/Wikibooks URL to import; recorded as
            ``dc:source``.
        force: Replace an existing project directory.
        imported: Already fetched import of ``source_url`` (see
            :func:`resolve_source`); skips the download.

    Returns:
        The final project directory path.

    Raises:
        DraftBuilderError: On any failure; nothing is left behind at the target.
    """
    try:
        metadata = dataclasses.replace(
            metadata, license=normalize_license(metadata.license)
        )
        project_dir = (
            output_dir / f"{author_slug(metadata.authors)}_{slugify(metadata.title)}"
        )
    except ValueError as e:
        raise DraftBuilderError(str(e)) from e
    if project_dir.exists() and not force:
        raise DraftBuilderError(_("error.dir-exists").format(path=project_dir))

    tmp: Path | None = None
    try:
        tmp = Path(tempfile.mkdtemp(dir=output_dir))
        body = None
        if source_url:
            result = imported or resolve_source(source_url)
            body = result.body_xhtml
            metadata = dataclasses.replace(metadata, source_url=source_url)
        _build(tmp, metadata, body)
        _swap_in(tmp, project_dir, force)
    except DraftBuilderError:
        _cleanup(tmp)
        raise
    except OSError as e:
        path = e.filename or e.filename2 or project_dir
        if tmp is None:  # mkdtemp itself failed: the output directory is at fault
            path = output_dir
        _cleanup(tmp)
        raise DraftBuilderError(
            _("error.output-dir").format(path=path, reason=e.strerror or e)
        ) from e
    except Exception:
        _cleanup(tmp)
        raise
    logger.info("Created draft in %s", project_dir)
    return project_dir


def _cleanup(tmp: Path | None) -> None:
    """Remove the temporary build directory, if any."""
    if tmp is not None:
        shutil.rmtree(tmp, ignore_errors=True)
