# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Interface for CLI Commands, Command Registry and command-side exit helpers."""

import logging
import sys
from abc import ABC, abstractmethod
from argparse import ArgumentParser, Namespace
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import NoReturn

from lxml import etree

from classiques_libres_tools.i18n import I18n
from classiques_libres_tools.lib import opf_project
from classiques_libres_tools.lib.errors import DraftBuilderError, ReportedError

# Messages come from the calling command's namespace (``_(key, ns)``).
t = I18n(None, None)
_ = t.gettranslation

CMD_REGISTRY: dict[str, type[Command]] = {}


def fail(message: str, *, logger: logging.Logger) -> NoReturn:
    """Log ``message`` as an error on ``logger`` and exit with status 1."""
    logger.error(message)
    sys.exit(1)


@contextmanager
def exit_on_error(logger: logging.Logger) -> Iterator[None]:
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


def run_projects(
    args: Namespace,
    build: Callable[[Path], tuple[Path, etree._ElementTree] | None],
    *,
    ns: str,
    logger: logging.Logger,
) -> None:
    """Shared main of build-manifest, build-spine and build-toc.

    Builds every project in memory first, then writes the changed files, so an
    error never leaves a file rewritten.

    Args:
        args: Parsed arguments (``directories``, ``stdout``, ``command_parser``).
        build: Builds one project directory; returns ``(path, tree)`` to queue,
            or None after printing the result (``--stdout``).
        ns: The command's translation namespace.
        logger: The command module logger.
    """
    # dict keys dedupe while keeping the order given
    directories = list(dict.fromkeys(Path(d) for d in args.directories))
    if args.stdout and len(directories) > 1:
        args.command_parser.error(_("error.stdout-multiple-directories", ns))
    missing = [path for path in directories if not path.is_dir()]
    for path in missing:
        logger.error(_("error.directory-missing", ns).format(path=path))
    if missing:
        sys.exit(1)
    with exit_on_error(logger):
        queued = []
        for directory in directories:
            logger.debug(_("debug.directory", ns).format(path=directory))
            if (item := build(directory)) is None:
                return
            queued.append(item)
        rewritten = opf_project.write_changed(queued, ns=ns)
    for path in rewritten:
        logger.info(_("info.file-built", ns).format(path=path))
    if not rewritten:
        logger.info(_("info.no-change", ns))


class Command(ABC):
    """Interface for CLI Commands."""

    @abstractmethod
    def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""

    @abstractmethod
    def get_description(self) -> str:
        """Returns a description of the Command."""

    @abstractmethod
    def main(self, args: Namespace) -> None:
        """Entry point for the Command. This is where the code goes."""


def register_command(name: str) -> Callable[[type[Command]], type[Command]]:
    """Command Registry decorator."""

    def decorator(cls: type[Command]) -> type[Command]:
        CMD_REGISTRY[name] = cls
        return cls

    return decorator
