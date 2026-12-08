# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Interface for CLI Commands, Command Registry and command-side exit helpers."""

import logging
import sys
from abc import ABC, abstractmethod
from argparse import ArgumentParser, Namespace
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import NoReturn

from lxml import etree
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib import opf_project
from edition_tools.lib.cleaner import format_tree
from edition_tools.lib.errors import DraftBuilderError, ReportedError

# Messages come from the calling command's namespace (``_(key, ns)``).
t = I18n(None, None)
_ = t.gettranslation

CMD_REGISTRY: dict[str, type[ClefCommand]] = {}


def fail(message: str, *, logger: logging.Logger) -> NoReturn:
    """Log ``message`` as an error on ``logger`` and exit with status 1."""
    logger.error(message)
    sys.exit(1)


@contextmanager
def exit_on_error(logger: logging.Logger) -> Generator[None]:
    """Exit 1 on a DraftBuilderError raised in the block, logging it unless reported.

    Args:
        logger: The command module logger that receives the error record.
    """
    try:
        yield
    except ReportedError:
        sys.exit(1)
    except DraftBuilderError as error:
        fail(str(error), logger=logger)


def validate_projects(
    args: Namespace, *, ns: str, logger: logging.Logger
) -> list[Path]:
    """Validate and deduplicate project directories before processing."""
    directories = list(dict.fromkeys(Path(d) for d in args.directories))
    if args.stdout and len(directories) > 1:
        args.command_parser.error(_("error.stdout-multiple-directories", ns))
    missing = [path for path in directories if not path.is_dir()]
    for path in missing:
        logger.error(_("error.directory-missing", ns).format(path=path))
    if missing:
        sys.exit(1)
    return directories


def run_projects(
    directories: list[Path],
    build: Callable[[Path], tuple[Path, LxmlElementTree]],
    *,
    ns: str,
    logger: logging.Logger,
    stdout: bool = False,
    raw: bool = False,
) -> None:
    """Shared main of build-manifest, build-spine and build-toc.

    Builds every project in memory first, then writes the changed files, so an
    error never leaves a file rewritten.

    Args:
        directories: Validated project directories.
        build: Builds one project directory and returns its path and tree.
        ns: The command's translation namespace.
        logger: The command module logger.
        stdout: Print the result instead of rewriting a project file.
        raw: Serialize the manifest fragment without an XML declaration.
    """
    with exit_on_error(logger):
        queued: list[tuple[Path, LxmlElementTree]] = []
        for directory in directories:
            logger.debug(_("debug.directory", ns).format(path=directory))
            path, tree = build(directory)
            if stdout:
                output = (
                    etree.tostring(tree, encoding="unicode")
                    if raw
                    else format_tree(tree, path=path, ns=ns)
                )
                sys.stdout.write(output.rstrip("\n") + "\n")
                return
            queued.append((path, tree))
        rewritten = opf_project.write_changed(queued, ns=ns)
    for path in rewritten:
        logger.info(_("info.file-built", ns).format(path=path))
    if not rewritten:
        logger.info(_("info.no-change", ns))


class ClefCommand(ABC):
    """Interface for CLI Commands."""

    @abstractmethod
    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""

    @abstractmethod
    def get_description(self, short: bool = True) -> str:
        """Returns a description of the Command."""

    @abstractmethod
    def main(self, args: Namespace) -> None:
        """Entry point for the Command. This is where the code goes."""

    def validate_arguments(self, args: Namespace) -> object:
        """Validate and resolve command arguments."""
        return args


def register_command[C: ClefCommand](name: str) -> Callable[[type[C]], type[C]]:
    """Command Registry decorator."""

    def decorator(cls: type[C]) -> type[C]:
        CMD_REGISTRY[name] = cls
        return cls

    return decorator
