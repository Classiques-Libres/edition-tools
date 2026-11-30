# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Interface for CLI Commands and Command Registry."""

from abc import ABC, abstractmethod
from argparse import ArgumentParser, Namespace

CMD_REGISTRY: dict[str, Command] = {}


class Command(ABC):
    """Interface for CLI Commands."""

    @abstractmethod
    def build_parser(self: Command, parser: ArgumentParser) -> ArgumentParser:
        """Builds the ArgumentParser for the Command."""

    @abstractmethod
    def get_description(self: Command) -> str:
        """Returns a description of the Command."""

    @abstractmethod
    def main(self: Command, args: Namespace) -> None:
        """Entry point for the Command. This is where the code goes."""


def register_command(name: str) -> Command:
    """Command Registry decorator."""

    def decorator(cls: Command):
        CMD_REGISTRY[name] = cls
        return cls

    return decorator
