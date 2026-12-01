# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Steps shared by the commands that rewrite files in place.

``clean``, ``typogrify``, ``semanticate`` and ``build-title`` all discover their
targets, compute every result in memory, then write only what changed. The
discovery and write phases live here; each command keeps its own compute phase.
"""

import logging
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import NoReturn

from classiques_libres_tools.lib.cleaner import (
    SUPPORTED_SUFFIXES,
    discover,
    replace_file,
)
from classiques_libres_tools.lib.errors import CleanError

logger = logging.getLogger(__name__)


def discover_files(
    targets: Iterable[str],
    translate: Callable[[str], str],
    suffixes: frozenset[str] = SUPPORTED_SUFFIXES,
) -> list[Path]:
    """Discover the files to process, logging and exiting on missing targets.

    Args:
        targets: Files or directories given on the command line.
        translate: The command's ``_`` translation function.
        suffixes: The supported file suffixes.

    Returns:
        The files to process (empty, after a warning, if there are none).
    """
    found = discover([Path(target) for target in targets], suffixes)
    for path in found.missing:
        logger.error(translate("error.target-missing").format(path=path))
    if found.missing:
        sys.exit(1)
    for path in found.skipped:
        logger.warning(translate("warning.unsupported").format(path=path))
    if not found.files:
        logger.warning(translate("warning.no-files"))
    return found.files


def write_changed(
    outputs: Iterable[tuple[Path, bytes, bytes]],
    translate: Callable[[str], str],
    ns: str,
) -> list[Path]:
    """Replace each file whose new content differs, exiting 1 on a write error.

    Args:
        outputs: ``(path, new bytes, bytes on disk)`` triples.
        translate: The command's ``_`` translation function.
        ns: The command's i18n namespace (for error messages).

    Returns:
        The rewritten paths.
    """
    rewritten: list[Path] = []
    try:
        for path, encoded, data in outputs:
            if encoded != data:
                replace_file(path, encoded, ns=ns)
                rewritten.append(path)
    except CleanError as error:
        logger.error(str(error))
        if rewritten:
            paths = ", ".join(str(path) for path in rewritten)
            logger.warning(translate("warning.rewritten").format(paths=paths))
        else:
            logger.warning(translate("warning.none-rewritten"))
        sys.exit(1)
    return rewritten


def fail(message: str, *, logger: logging.Logger = logger) -> NoReturn:
    """Log ``message`` as an error on ``logger`` and exit with status 1."""
    logger.error(message)
    sys.exit(1)
