# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Steps shared by the commands that rewrite files in place.

``clean``, ``typogrify``, ``semanticate`` and ``build-title`` all discover their
targets, compute every result in memory, then write only what changed. The
discovery, read/transform and write phases live here; each command supplies its
transform.
Failures are logged here, then raised as ``ReportedError`` so the command exits 1
without logging them again.
"""

import logging
from collections.abc import Callable, Iterable, Iterator, Sequence
from pathlib import Path

from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib.cleaner import format_tree, parse_markup
from edition_tools.lib.errors import CleanError, ReportedError
from edition_tools.lib.files import (
    SUPPORTED_SUFFIXES,
    discover,
    read_text,
    replace_file,
)

_logger = logging.getLogger(__name__)
# Messages come from the calling command's namespace (``_(key, ns)``).
t = I18n(None, None)
_ = t.gettranslation


def discover_files(
    targets: Iterable[str],
    *,
    ns: str,
    suffixes: frozenset[str] = SUPPORTED_SUFFIXES,
) -> list[Path]:
    """Discover the files to process, logging the missing targets.

    Args:
        targets: Files or directories given on the command line.
        ns: The command's i18n namespace.
        suffixes: The supported file suffixes.

    Returns:
        The files to process (empty, after a warning, if there are none).

    Raises:
        ReportedError: A target does not exist (already logged).
    """
    found = discover([Path(target) for target in targets], suffixes)
    for path in found.missing:
        _logger.error(_("error.target-missing", ns).format(path=path))
    if found.missing:
        raise ReportedError
    for path in found.skipped:
        _logger.warning(_("warning.unsupported", ns).format(path=path))
    if not found.files:
        _logger.warning(_("warning.no-files", ns))
    return found.files


def read_files(
    files: Iterable[Path], *, ns: str, log: logging.Logger = _logger
) -> Iterator[tuple[Path, str, bytes]]:
    """Read each file lazily, logging ``debug.file`` just before reading it.

    Being a generator, it keeps both historical orders: consumed lazily, each
    file is read then computed; wrapped in ``list()``, every file is read first.

    Args:
        files: The files to read.
        ns: The command's i18n namespace.
        log: The logger receiving the debug line (the caller's historical one).

    Yields:
        ``(path, text, bytes on disk)``.

    Raises:
        CleanError: A file cannot be read as strict UTF-8.
    """
    for path in files:
        log.debug(_("debug.file", ns).format(path=path))
        yield path, *read_text(path, ns=ns)


def transform_files(
    files: Iterable[Path],
    transform: Callable[[LxmlElementTree, Path], bool],
    *,
    ns: str,
    log: logging.Logger = _logger,
) -> list[tuple[Path, bytes, bytes]]:
    """Read, parse, transform and format each file in memory, one at a time.

    Args:
        files: The markup files to process.
        transform: Edits the tree in place; returns whether it changed anything.
        ns: The command's i18n namespace.
        log: The logger receiving the per-file debug line.

    Returns:
        ``(path, new bytes, bytes on disk)`` for each file the transform changed.

    Raises:
        DraftBuilderError: A file cannot be read, parsed, transformed or formatted.
    """
    outputs: list[tuple[Path, bytes, bytes]] = []
    for path, text, data in read_files(files, ns=ns, log=log):
        tree = parse_markup(text, path=path, ns=ns)
        if transform(tree, path):
            encoded = format_tree(tree, path=path, ns=ns).encode("utf-8")
            outputs.append((path, encoded, data))
    return outputs


def log_rewritten(
    rewritten: Sequence[Path], *, ns: str, log: logging.Logger = _logger
) -> None:
    """Warn about a partial write: list the files already rewritten, or none.

    Args:
        rewritten: The files replaced before the failure.
        ns: The command's i18n namespace.
        log: The logger receiving the warning (the caller's historical one).
    """
    if rewritten:
        paths = ", ".join(str(path) for path in rewritten)
        log.warning(_("warning.rewritten", ns).format(paths=paths))
    else:
        log.warning(_("warning.none-rewritten", ns))


def write_changed(
    outputs: Iterable[tuple[Path, bytes, bytes]],
    *,
    ns: str,
    log_error: bool = True,
    log: logging.Logger = _logger,
) -> list[Path]:
    """Replace each file whose new content differs, in order.

    Args:
        outputs: ``(path, new bytes, bytes on disk)`` triples.
        ns: The command's i18n namespace.
        log_error: Whether a write error is logged here (then raised as
            ``ReportedError``) or left to the caller (re-raised as is).
        log: The logger receiving the records (the caller's historical one).

    Returns:
        The rewritten paths.

    Raises:
        ReportedError: A write failed and ``log_error`` is true (the error and
            the partial-write warning are already logged).
        CleanError: A write failed and ``log_error`` is false (only the
            partial-write warning is logged).
    """
    rewritten: list[Path] = []
    try:
        for path, encoded, data in outputs:
            if encoded != data:
                replace_file(path, encoded, ns=ns)
                rewritten.append(path)
    except CleanError as error:
        # ponytail: two historical log orders kept on purpose. File commands
        # (clean, typogrify, semanticate, build-title) log error then warning;
        # project commands (build-manifest/-spine/-toc, via opf_project) log the
        # warning here and the error later in the command. Unifying is a visible change.
        if not log_error:
            log_rewritten(rewritten, ns=ns, log=log)
            raise
        log.error(str(error))
        log_rewritten(rewritten, ns=ns, log=log)
        raise ReportedError from error
    return rewritten
