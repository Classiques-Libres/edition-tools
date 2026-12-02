# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""The Linter of the ``lint`` and ``build`` commands.

Holds the Lint_Message models, the project loading (every file read once, nothing
written), the ``check`` decorator with its registry, and ``lint_project``.
Adapted from ``se/se_epub_lint.py`` of Standard Ebooks tools.
"""

import contextlib
import importlib
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from lxml import etree

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib import opf_project
from classiques_libres_tools.lib.cleaner import parse_markup
from classiques_libres_tools.lib.css_formatter import Rule, parse_css
from classiques_libres_tools.lib.errors import BuildError, CleanError
from classiques_libres_tools.lib.files import read_text
from classiques_libres_tools.lib.language_tag import primary_subtag
from classiques_libres_tools.lib.xhtml import DC_NAMESPACE

logger = logging.getLogger(__name__)
t = I18n("lint", None)
_ = t.gettranslation

IGNORE_CODES = ("i-001", "i-002", "i-003", "i-004")
"""Lint_Codes of the Ignore_File, produced outside the registered checks."""

_PARSED_SUFFIXES = frozenset({".xhtml", ".svg", ".xml"})
_CLASS_RE = re.compile(r"\.(-?[A-Za-z_][\w-]*)")


@dataclass(frozen=True)
class Excerpt:
    """A piece of text quoted by a Lint_Message.

    Attributes:
        text: The quoted text.
        line: The line number of the excerpt, if known.
    """

    text: str
    line: int | None = None


@dataclass(frozen=True)
class LintMessage:
    """One finding of the Linter.

    Attributes:
        code: The Lint_Code, for example ``"f-007"``.
        severity: ``"error"`` or ``"review"`` (Manual Review).
        path: The file the message is about, if any.
        line: The line number of the finding, if known.
        text: The message text, already translated.
        excerpts: Quoted text shown under the message.
    """

    code: str
    severity: Literal["error", "review"]
    path: Path | None = None
    line: int | None = None
    text: str = ""
    excerpts: tuple[Excerpt, ...] = ()


@dataclass(frozen=True)
class LoadedProject:
    """The shared inputs every check needs, computed once.

    Attributes:
        project: The located project (Container_File to Metadata_File).
        files: Every Content_File, resolved, in ascending order.
        texts: Strict UTF-8 text of the Metadata_File and of every readable
            XHTML, SVG, XML and CSS file.
        trees: Parsed XHTML, SVG and XML files and the Toc_File. A file that
            cannot be read or parsed is absent (it has an ``f-009`` message).
        book_language: Primary subtag of the first ``dc:language``, if any.
        css_classes: Every class selector of every CSS file.
        spine: ``(idref, path)`` in spine order; empty when the package has no
            usable spine (a later check reports it).
        ns: The locale namespace of the message texts.
    """

    project: opf_project.Project
    files: tuple[Path, ...]
    texts: dict[Path, str]
    trees: dict[Path, etree._ElementTree]
    book_language: str | None
    css_classes: frozenset[str]
    spine: tuple[tuple[str, Path], ...]
    ns: str = "lint"


type Check = Callable[[LoadedProject], list[LintMessage]]

CHECKS: list[Check] = []
"""The registered checks, in registration order (the order they run)."""

CHECK_CODES: dict[str, str] = {}
"""Check function name to Lint_Code, e.g. ``"f_001"`` to ``"f-001"``."""


def check(code: str) -> Callable[[Check], Check]:
    """Register a check under a Lint_Code.

    Args:
        code: The Lint_Code the check emits, e.g. ``"f-001"``.

    Returns:
        A decorator that appends the function to ``CHECKS`` and returns it.
    """

    def register(function: Check) -> Check:
        """Record ``function`` in the registry."""
        CHECKS.append(function)
        CHECK_CODES[function.__name__] = code
        return function

    return register


def known_codes() -> frozenset[str]:
    """Return every Lint_Code: the registered checks and ``i-001`` to ``i-004``."""
    _register_checks()
    return frozenset(CHECK_CODES.values()) | frozenset(IGNORE_CODES)


def _register_checks() -> None:
    """Import the check modules so their ``@check`` decorators run."""
    importlib.import_module("classiques_libres_tools.lib.lint_checks")


def _class_names(items: list, found: set[str]) -> None:
    """Collect the class selectors of the style rules of ``items``."""
    for item in items:
        if isinstance(item, Rule):
            if not item.prelude.lstrip().startswith("@"):
                found.update(_CLASS_RE.findall(item.prelude))
            _class_names(item.children, found)


def _book_language(project: opf_project.Project) -> str | None:
    """Return the primary subtag of the first non-empty ``dc:language``."""
    for element in project.metadata_tree.getroot().iter(f"{{{DC_NAMESPACE}}}language"):
        if element.text and element.text.strip():
            return primary_subtag(element.text.strip())
    return None


def load(
    directory: Path, *, ns: str = "lint"
) -> tuple[LoadedProject, list[LintMessage]]:
    """Load a project and the shared inputs; read each file once, write none.

    Args:
        directory: The Project_Directory.
        ns: The locale namespace of the message texts.

    Returns:
        The loaded project and the ``f-009`` messages of files that could not
        be read or parsed.

    Raises:
        BuildError: If the Container_File or the Metadata_File is unusable.
    """
    project = opf_project.load_project(directory, ns=ns)
    files = opf_project.content_files(
        project.content_dir, exclude=project.metadata_path
    )
    try:
        toc = opf_project.toc_path(project, ns=ns)
    except BuildError:  # a missing nav item is a later check's finding
        toc = None
    try:
        spine = tuple(opf_project.spine_files(project, ns=ns))
    except BuildError:  # a missing spine is a later check's finding
        spine = ()
    texts: dict[Path, str] = {}
    trees: dict[Path, etree._ElementTree] = {}
    messages: list[LintMessage] = []
    classes: set[str] = set()
    # load_project just read it; a race here is not worth a message.
    with contextlib.suppress(CleanError):
        texts[project.metadata_path] = read_text(project.metadata_path, ns=ns)[0]
    for path in files:
        suffix = path.suffix.lower()
        parsed = suffix in _PARSED_SUFFIXES or path == toc
        if not (parsed or suffix == ".css"):
            continue
        try:
            text = read_text(path, ns=ns)[0]
            texts[path] = text
            if parsed:
                trees[path] = parse_markup(text, path=path, ns=ns)
            else:
                _class_names(parse_css(text, path=path), classes)
        except CleanError as error:
            if parsed:
                messages.append(
                    LintMessage(
                        "f-009",
                        "error",
                        path,
                        text=_("f-009", ns).format(path=path.name, reason=error),
                    )
                )
    loaded = LoadedProject(
        project=project,
        files=tuple(files),
        texts=texts,
        trees=trees,
        book_language=_book_language(project),
        css_classes=frozenset(classes),
        spine=spine,
        ns=ns,
    )
    return loaded, messages


def lint_project(directory: Path, *, ns: str = "lint") -> list[LintMessage]:
    """Run every registered check on a project (Requirement 3).

    Nothing is written in the project. The result is not filtered by the
    Ignore_File and not sorted; ``lint_report.sort_key`` orders it.

    Args:
        directory: The Project_Directory.
        ns: The locale namespace of the message texts.

    Returns:
        The ``f-009`` messages, then the messages of each check in registry order.

    Raises:
        BuildError: If the project cannot be loaded.
    """
    _register_checks()
    loaded, messages = load(directory, ns=ns)
    for run_check in CHECKS:
        messages.extend(run_check(loaded))
    return messages
