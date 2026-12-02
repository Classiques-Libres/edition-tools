# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Discovery, strict UTF-8 reading and atomic replacement of Supported_Files.

Shared by the commands that rewrite files in place (``clean``, ``typogrify``,
``semanticate``, ``interactive-replace``, ``build-*``).
"""

import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.errors import CleanError

t = I18n("clean", None)
_ = t.gettranslation

SUPPORTED_SUFFIXES = frozenset({".xhtml", ".svg", ".opf", ".ncx", ".xml", ".css"})


@dataclass(frozen=True)
class Discovery:
    """The outcome of target discovery.

    Attributes:
        files: Supported_Files to process, resolved, unique and ascending.
        missing: Targets that do not exist, as given.
        skipped: File Targets that are not Supported_Files, as given.
    """

    files: list[Path]
    missing: list[Path]
    skipped: list[Path]


def discover(
    targets: list[Path], suffixes: frozenset[str] = SUPPORTED_SUFFIXES
) -> Discovery:
    """Find the Supported_Files named by the Targets (Requirements 1.4 to 1.9).

    Directories are walked recursively, skipping subdirectories whose name starts
    with ``.`` (the Target itself is never skipped). Any other existing Target,
    including a broken symbolic link, is a file Target.

    Args:
        targets: The Targets, as given on the command line.
        suffixes: The lower-case suffixes of the files to keep.

    Returns:
        The files to process, the missing Targets and the skipped file Targets.
    """
    files: set[Path] = set()
    missing: list[Path] = []
    skipped: list[Path] = []
    for target in targets:
        if not os.path.lexists(target):
            missing.append(target)
        elif target.is_dir():
            for root, dirnames, filenames in os.walk(target):
                dirnames[:] = [name for name in dirnames if not name.startswith(".")]
                files.update(
                    (Path(root) / name).resolve()
                    for name in filenames
                    if Path(name).suffix.lower() in suffixes
                )
        elif target.suffix.lower() in suffixes:
            files.add(target.resolve())
        else:
            skipped.append(target)
    return Discovery(files=sorted(files), missing=missing, skipped=skipped)


def read_text(path: Path, *, ns: str = "clean") -> tuple[str, bytes]:
    """Read a Supported_File as strict UTF-8 (Requirement 2).

    Line endings are kept as stored; one leading byte order mark is removed.

    Args:
        path: The file.
        ns: The locale namespace of the error messages.

    Returns:
        The decoded text and the raw bytes on disk.

    Raises:
        CleanError: If the file cannot be read or is not valid UTF-8.
    """
    try:
        data = path.read_bytes()
    except OSError as error:
        raise CleanError(
            _("error.read", ns).format(path=path, reason=error.strerror or str(error))
        ) from error
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CleanError(
            _("error.invalid-utf8", ns).format(path=path, offset=error.start)
        ) from error
    return text.removeprefix("\ufeff"), data


def replace_file(path: Path, data: bytes, *, ns: str = "clean") -> None:
    """Replace a file's content atomically, keeping its permission bits.

    The data is written to a temporary file in the same directory, which then
    replaces the file (Requirements 7.4, 7.5).

    Args:
        path: The file to replace.
        data: The new content.
        ns: The locale namespace of the error messages.

    Raises:
        CleanError: If the file cannot be written; the file is then unchanged.
    """
    # ponytail: a process killed between mkstemp and os.replace leaves the
    # ".<name>.*.tmp" file behind; every failure the process survives removes it.
    tmp: str | None = None
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
        fd, tmp = tempfile.mkstemp(
            dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
        )
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError as error:
        if tmp is not None:
            Path(tmp).unlink(missing_ok=True)
        raise CleanError(
            _("error.write", ns).format(path=path, reason=error.strerror or str(error))
        ) from error
