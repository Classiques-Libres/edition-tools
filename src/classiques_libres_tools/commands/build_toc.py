# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Build ToC Command.

Adapted from ``se build-toc`` of Standard Ebooks tools
(https://github.com/standardebooks/tools, ``se/commands/build_toc.py``).
"""

import logging
import sys
from argparse import ArgumentParser, Namespace
from functools import partial
from pathlib import Path

from lxml import etree

from classiques_libres_tools.commands.command import (
    Command,
    register_command,
    run_projects,
)
from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib.cleaner import format_tree, parse_markup
from classiques_libres_tools.lib.errors import BuildError, CleanError
from classiques_libres_tools.lib.files import read_text
from classiques_libres_tools.lib.opf_project import load_project, toc_path
from classiques_libres_tools.lib.template_strings import load_strings
from classiques_libres_tools.lib.toc_generator import (
    Landmark,
    TocItem,
    book_language,
    generate_toc,
    load_spine,
)
from classiques_libres_tools.lib.xhtml import (
    EPUB_TYPE,
    XHTML_NAMESPACE,
    fix_epub_namespace,
)

# Configure logging
logger = logging.getLogger(__name__)

# Configure i18n translations
NS = "build-toc"
t = I18n(NS, None)
_ = t.gettranslation

_LI = f"{{{XHTML_NAMESPACE}}}li"
_OL = f"{{{XHTML_NAMESPACE}}}ol"
_NAV = f"{{{XHTML_NAMESPACE}}}nav"


def _toc_list(items: list[TocItem]) -> etree._Element:
    """Build the nested ``ol``/``li`` list of the ToC items (Req 12.4, 12.5, 12.6).

    An item whose level is deeper than the open lists opens nested ``ol`` in the
    last ``li``; a shallower one closes lists, never more than were opened.
    """
    if not items:
        raise BuildError(_("error.no-toc-items"))
    root = etree.Element(_OL)
    stack = [root]
    for item in items:
        level = max(item.level, 1)
        while len(stack) < level:
            parent = (
                stack[-1][-1] if len(stack[-1]) else etree.SubElement(stack[-1], _LI)
            )
            stack.append(etree.SubElement(parent, _OL))
        del stack[level:]
        item.entry.set("href", item.href)
        etree.SubElement(stack[-1], _LI).append(item.entry)
    return root


def _indent(ol: etree._Element, depth: int) -> None:
    """Indent a list with tabs, ``depth`` being the tabs before its ``ol``."""
    pad = "\n" + "\t" * (depth + 1)
    ol.text = pad
    for li in ol:
        li.tail = pad
        nested = li.find(_OL)
        if nested is not None:
            li.text = pad + "\t"
            nested.tail = pad
            if len(li) > 1:
                li[0].tail = pad + "\t"
            _indent(nested, depth + 2)
    if len(ol):
        ol[-1].tail = "\n" + "\t" * depth


def _landmark_list(landmarks: list[Landmark]) -> etree._Element:
    """Build the flat landmarks ``ol`` (Req 13.7); ``epub_type`` is final."""
    root = etree.Element(_OL)
    for landmark in landmarks:
        a = etree.SubElement(etree.SubElement(root, _LI), f"{{{XHTML_NAMESPACE}}}a")
        a.set("href", landmark.href)
        a.set(EPUB_TYPE, landmark.epub_type)
        a.text = landmark.title
    return root


def _replace_ol(nav: etree._Element, new: etree._Element) -> None:
    """Replace the ``ol`` children of a ``nav`` by ``new``, in place of the first."""
    old = [c for c in nav if c.tag == _OL]
    _indent(new, len(list(nav.iterancestors())) + 1)
    if old:
        old[0].addprevious(new)
        new.tail = old[0].tail
        for child in old:
            nav.remove(child)
    else:
        nav.append(new)


@register_command("build-toc")
class BuildToc(Command):
    """Build ToC Command."""

    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""
        parser.add_argument("directories", nargs="+", help=_("directories.help"))
        parser.add_argument(
            "-s", "--stdout", action="store_true", help=_("stdout.help")
        )
        # Lets main() raise usage errors (exit 2) through the parser.
        parser.set_defaults(command_parser=parser)
        return parser

    def get_description(self) -> str:
        """Returns a description of the Command."""
        return _("description")

    def main(self, args: Namespace) -> None:
        """Entry point for the Command."""
        run_projects(args, partial(_build, stdout=args.stdout), ns=NS, logger=logger)


def _build(directory: Path, *, stdout: bool) -> tuple[Path, etree._ElementTree] | None:
    """Generate the ToC and landmarks of one project into its Toc_File tree.

    Returns:
        ``(Toc_File path, tree)`` to write, or None after printing the Toc_File
        (``--stdout``).
    """
    project = load_project(directory, ns=NS)
    spine = load_spine(project)
    strings = load_strings(book_language(project))
    items, landmarks = generate_toc(project, spine, strings)
    toc_list = _toc_list(items)
    landmark_list = _landmark_list(landmarks)
    path = toc_path(project, ns=NS)
    try:
        text, _data = read_text(path, ns=NS)
        tree = parse_markup(text, path=path, ns=NS)
    except CleanError as error:
        raise BuildError(str(error)) from error
    navs = [e for e in tree.getroot().iter(_NAV)][:2]
    _replace_ol(navs[0], toc_list)
    _replace_ol(navs[1], landmark_list)
    fix_epub_namespace(tree)
    if stdout:
        output = format_tree(tree, path=path, ns=NS)
        sys.stdout.write(output.rstrip("\n") + "\n")
        return None
    return path, tree
