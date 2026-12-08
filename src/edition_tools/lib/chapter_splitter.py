# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Split an HTML/XHTML text into chapters at ``<!--file-split-->`` markers.

Adapted from ``se split-file`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/split_file.py``).
"""

import contextlib
import logging
import os
import re
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from edition_tools.i18n import I18n
from edition_tools.lib.errors import SplitFileError
from edition_tools.lib.language_tag import is_valid_language_tag

_logger = logging.getLogger(__name__)
t = I18n("split-file", None)
_ = t.gettranslation

SPLIT_MARKER = "<!--file-split-->"

# What may follow a marker that is alone on its line: horizontal blanks then the break.
_LONE_TAIL = re.compile(r"[ \t]*\r?\n")


@dataclass(frozen=True)
class Chapter:
    """One chapter to render.

    Attributes:
        number: The Chapter_Number.
        chapter_id: The output file name without its ``.xhtml`` suffix.
        filename: The Filename_Format with every ``%n`` replaced by ``number``.
        text: The Chapter_Text, verbatim.
    """

    number: int
    chapter_id: str
    filename: str
    text: str


def _is_blank(text: str) -> bool:
    """Return True if ``text`` is empty or whitespace only."""
    return not text.strip()


def split_into_chapters(text: str, *, source: str = "") -> list[str]:
    """Cut ``text`` at each ``SPLIT_MARKER`` into Chapter_Texts.

    A marker is "alone on its line" when only spaces/tabs separate it from the
    previous LF (or the start of the text) and from the next line break; such a
    marker is removed together with those trailing spaces/tabs and that line
    break (LF or CRLF). Any other marker is removed alone. Every other character
    is kept verbatim, CR bytes included.

    Args:
        text: The source text, already decoded and stripped of its BOM.
        source: The source path, used only in error messages.

    Returns:
        The non-blank Chapter_Texts in document order. A whitespace-only leading
        or trailing part is dropped; without any marker, the whole text.

    Raises:
        SplitFileError: If the text has no non-blank part, or if two markers are
            separated by whitespace only (the message names the 1-based line of
            the second marker).
    """
    parts: list[str] = []
    marker_lines: list[int] = []  # 1-based line of each marker, in order
    start = 0
    while (pos := text.find(SPLIT_MARKER, start)) != -1:
        parts.append(text[start:pos])
        marker_lines.append(text.count("\n", 0, pos) + 1)
        end = pos + len(SPLIT_MARKER)
        line_start = text.rfind("\n", 0, pos) + 1
        tail = _LONE_TAIL.match(text, end)
        if tail and not text[line_start:pos].strip(" \t"):
            end = tail.end()
        start = end
    parts.append(text[start:])

    # Parts strictly between two markers must hold text (Req 4.4, 4.5).
    for index in range(1, len(parts) - 1):
        if _is_blank(parts[index]):
            raise SplitFileError(
                _("error.consecutive-markers").format(
                    path=source, line=marker_lines[index]
                )
            )

    # Drop a blank leading or trailing part (Req 4.2, 4.3).
    chapters = [
        part
        for index, part in enumerate(parts)
        if not (index in (0, len(parts) - 1) and _is_blank(part))
    ]
    if not chapters:
        raise SplitFileError(_("error.source-empty").format(path=source))
    return chapters


_ROMAN = (
    (1000, "M"),
    (900, "CM"),
    (500, "D"),
    (400, "CD"),
    (100, "C"),
    (90, "XC"),
    (50, "L"),
    (40, "XL"),
    (10, "X"),
    (9, "IX"),
    (5, "V"),
    (4, "IV"),
    (1, "I"),
)
_MAX_NUMBER = 4999  # upstream Roman_Numeral limit (semanticate)
_MAX_CHAPTER = 3999  # split-file's chapter range, named in its error message


def _check_number(number: int, maximum: int = _MAX_CHAPTER) -> None:
    """Raise ``SplitFileError`` if ``number`` is outside 1..``maximum``."""
    if not 1 <= number <= maximum:
        raise SplitFileError(_("error.number-out-of-range").format(number=number))


def to_roman(number: int) -> str:
    """Return the upper-case subtractive Roman numeral of ``number``.

    Args:
        number: An integer from 1 to 4999.

    Returns:
        The Roman numeral, e.g. ``IV`` for 4 or ``MCMXCIV`` for 1994.

    Raises:
        SplitFileError: If ``number`` is outside 1..4999.
    """
    _check_number(number, _MAX_NUMBER)
    numeral: list[str] = []
    for value, letters in _ROMAN:
        count, number = divmod(number, value)
        numeral.append(letters * count)
    return "".join(numeral)


def plan_chapters(
    segments: list[str], start_at: int, filename_format: str
) -> list[Chapter]:
    """Number the segments from ``start_at`` and build their file names and ids.

    Args:
        segments: The Chapter_Texts in document order.
        start_at: The number of the first chapter.
        filename_format: The file name pattern; every ``%n`` becomes the number.

    Returns:
        One ``Chapter`` per segment, in document order.

    Raises:
        SplitFileError: If any chapter number is outside 1..3999, before any
            chapter is planned.
    """
    numbers = range(start_at, start_at + len(segments))
    for number in (numbers[0], numbers[-1]) if numbers else ():
        _check_number(number)
    chapters: list[Chapter] = []
    for number, text in zip(numbers, segments, strict=True):
        filename = filename_format.replace("%n", str(number))
        chapter_id = filename.removesuffix(".xhtml")
        chapters.append(Chapter(number, chapter_id, filename, text))
    return chapters


_PLACEHOLDER = re.compile(r"\{\{([A-Z]+)\}\}")


def render_chapter(template: str, chapter: Chapter, language: str) -> str:
    """Fill the ``{{NAME}}`` Placeholders of ``template`` for ``chapter``.

    The template is scanned once, so placeholder-like text inside the inserted
    values (e.g. ``{{ID}}`` in the chapter text) is never replaced. A function
    replacement is used so backslashes in the values are never interpreted.

    Args:
        template: The Chapter_Template text.
        chapter: The chapter to render.
        language: The Language_Tag, used verbatim.

    Returns:
        The rendered chapter; unknown ``{{NAME}}`` tokens are left unchanged.
    """
    values = {
        "LANGUAGE": language,
        "ID": chapter.chapter_id,
        "NUMBER": str(chapter.number),
        "NUMERAL": to_roman(chapter.number),
        "TEXT": chapter.text,
    }
    return _PLACEHOLDER.sub(lambda m: values.get(m[1], m[0]), template)


class _RootAttributes(HTMLParser):
    """Collect the attributes of the first start tag (the root element)."""

    def __init__(self) -> None:
        """Start with no root attributes found."""
        super().__init__(convert_charrefs=True)
        self.attrs: dict[str, str | None] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Keep the attributes of the first start tag only."""
        if self.attrs is None:
            self.attrs = dict(attrs)


def detect_language(text: str) -> str | None:
    """Return the Language_Tag declared on the root element of ``text``.

    Args:
        text: The source text.

    Returns:
        The root ``xml:lang`` value if it is a well-formed Language_Tag, else
        the ``lang`` value if well-formed, else None. Values are not stripped.
    """
    parser = _RootAttributes()
    # ponytail: parses the whole text to find the first tag; fine for book-sized files.
    parser.feed(text)
    parser.close()
    attrs = parser.attrs or {}
    for name in ("xml:lang", "lang"):
        value = attrs.get(name)
        if value and is_valid_language_tag(value):
            return value
    return None


def _rollback(created: list[Path], backups: dict[Path, Path]) -> list[Path]:
    """Remove ``created`` files and move ``backups`` back; return unrestored targets."""
    for path in created:
        path.unlink(missing_ok=True)
    unrestored: list[Path] = []
    for target, backup in backups.items():
        try:
            os.replace(backup, target)
        except OSError:
            unrestored.append(target)
    return unrestored


def write_chapters(
    output_dir: Path,
    rendered: list[tuple[str, str]],
    *,
    force: bool,
    source: Path | None = None,
) -> list[Path]:
    """Write the rendered chapters all-or-nothing as UTF-8, LF, no BOM.

    Every check runs before anything touches the disk. With ``force``, each
    existing target is first renamed to a backup next to it; on success the
    backups are deleted, on failure the files created this run are removed and
    the backups are moved back.

    Args:
        output_dir: The directory to write into; created with its parents.
        rendered: ``(filename, content)`` pairs in chapter order.
        force: Overwrite existing target files.
        source: The Source_File, which must never be a target.

    Returns:
        The written paths, in chapter order.

    Raises:
        SplitFileError: If a target is the source file, the output directory
            is not a directory or cannot be created, a target exists without
            ``force``, or a write fails (the message then also names any
            overwritten file that could not be restored).
    """
    targets = [output_dir / name for name, _content in rendered]
    if source is not None:
        source_path = source.resolve()
        for target in targets:
            if target.resolve() == source_path:
                raise SplitFileError(_("error.source-is-target").format(path=source))
    if output_dir.exists() and not output_dir.is_dir():
        raise SplitFileError(_("error.output-dir-not-dir").format(path=output_dir))
    existing = [target for target in targets if target.exists()]
    if existing and not force:
        raise SplitFileError(_("error.target-exists").format(path=existing[0]))

    created_dir = not output_dir.exists()
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise SplitFileError(
            _("error.output-dir").format(path=output_dir, reason=error.strerror)
        ) from error

    # ponytail: best-effort rollback; a crash between two operations can leave a
    # ".split-file-backup" file behind (the error names what was not restored).
    backups: dict[Path, Path] = {}
    created: list[Path] = []
    current = output_dir
    try:
        for target in existing:
            current = target
            backup = target.with_name(f".{target.name}.split-file-backup")
            os.replace(target, backup)
            backups[target] = backup
        for target, (_name, content) in zip(targets, rendered, strict=True):
            current = target
            created.append(target)
            text = content.replace("\r\n", "\n").replace("\r", "\n")
            target.write_bytes(text.encode("utf-8"))
    except OSError as error:
        unrestored = _rollback(created, backups)
        if created_dir:
            # Only removes the leaf directory, and only if it is empty.
            with contextlib.suppress(OSError):
                output_dir.rmdir()
        message = _("error.write-failed").format(path=current, reason=error.strerror)
        if unrestored:
            message += " " + _("error.unrestorable-backups").format(
                paths=", ".join(str(path) for path in unrestored)
            )
        raise SplitFileError(message) from error

    for backup in backups.values():
        backup.unlink(missing_ok=True)
    return targets
