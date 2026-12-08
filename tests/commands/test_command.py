# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the command registry and the per-command contract."""

import logging
from argparse import ArgumentParser, Namespace
from collections.abc import Callable
from pathlib import Path

import pytest

from edition_tools.commands import clef_command as command_module
from edition_tools.commands.clef_command import (
    CMD_REGISTRY,
    ClefCommand,
    exit_on_error,
    fail,
    register_command,
)
from edition_tools.i18n import MISSING_TRANSLATION
from edition_tools.lib.errors import (
    BuildError,
    DraftBuilderError,
    ReportedError,
)

EXPECTED_NAMES = [
    "clean",
    "create-draft",
    "find-unusual-characters",
    "interactive-replace",
    "semanticate",
    "split-file",
    "typogrify",
]


def test_register_maps_name_to_class(
    make_command: Callable[..., type[ClefCommand]],
) -> None:
    """The decorated name maps to the exact class."""
    cls = make_command("alpha")
    assert CMD_REGISTRY["alpha"] is cls


def test_register_returns_same_class() -> None:
    """The decorator returns the class it was given."""

    class Dummy(ClefCommand):
        """Complete ClefCommand."""

        def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
            """Return the parser."""
            return parser

        def get_description(self, short: bool = True) -> str:
            """Return a description."""
            return "d"

        def main(self, args: object) -> None:
            """Do nothing."""

    assert register_command("alpha")(Dummy) is Dummy


def test_incomplete_subclass_raises_type_error() -> None:
    """A subclass missing abstract methods cannot be instantiated."""

    class Incomplete(ClefCommand):
        """Only implements one method."""

        def get_description(self, short: bool = True) -> str:
            """Return a description."""
            return "d"

    with pytest.raises(TypeError):
        Incomplete()  # pyright: ignore[reportAbstractUsage]


@pytest.mark.parametrize("name", EXPECTED_NAMES)
def test_expected_commands_registered(name: str) -> None:
    """Each expected name is a registered ClefCommand subclass."""
    assert name in CMD_REGISTRY
    assert issubclass(CMD_REGISTRY[name], ClefCommand)


@pytest.mark.parametrize("name", EXPECTED_NAMES)
def test_expected_commands_instantiate(name: str) -> None:
    """Each expected command instantiates with zero arguments."""
    assert isinstance(CMD_REGISTRY[name](), ClefCommand)


def test_reregister_replaces_mapping(
    make_command: Callable[..., type[ClefCommand]],
) -> None:
    """Registering a name twice keeps one entry holding the newer class."""
    make_command("alpha")
    size = len(CMD_REGISTRY)
    second = make_command("alpha")
    assert CMD_REGISTRY["alpha"] is second
    assert len(CMD_REGISTRY) == size
    assert list(CMD_REGISTRY).count("alpha") == 1


def check_description(name: str, cls: type[ClefCommand]) -> None:
    """Description is a non-blank string and not the missing marker."""
    description = cls().get_description()
    assert isinstance(description, str)
    assert description.strip()
    assert description != MISSING_TRANSLATION


def check_parser_identity(name: str, cls: type[ClefCommand]) -> None:
    """build_parser returns the very parser it was given."""
    parser = ArgumentParser()
    assert cls().build_parser(parser) is parser


def check_main_returns_none(name: str, cls: type[ClefCommand]) -> None:
    """Calling main with the empty-argument Namespace returns None."""
    command = cls()
    if name.startswith("build-") or name in {
        "build",
        "clean",
        "interactive-replace",
        "lint",
        "semanticate",
        "split-file",
        "typogrify",
    }:  # required positional missing: exit 2
        with pytest.raises(SystemExit) as exc:
            command.build_parser(ArgumentParser()).parse_args([])
        assert exc.value.code == 2
        return
    args = command.build_parser(ArgumentParser()).parse_args([])
    if name == "create-draft":  # required options missing: exits 1, nothing created
        with pytest.raises(SystemExit) as exc:
            command.main(args)
        assert exc.value.code == 1
        return
    assert command.main(args) is None


def check_module_name(name: str, cls: type[ClefCommand]) -> None:
    """The module file name matches the kebab-case command name."""
    module = cls.__module__.rsplit(".", 1)[-1]
    assert module == name.replace("-", "_")
    assert (Path(command_module.__file__).parent / f"{module}.py").is_file()


CHECKS = {
    "description": check_description,
    "parser_identity": check_parser_identity,
    "main_returns_none": check_main_returns_none,
    "module_name": check_module_name,
}


@pytest.mark.parametrize("check", CHECKS)
@pytest.mark.parametrize("name", sorted(CMD_REGISTRY))
def test_command_contract(name: str, check: str) -> None:
    """Every registered command satisfies every contract check."""
    CHECKS[check](name, CMD_REGISTRY[name])


def test_registry_not_empty() -> None:
    """An empty registry fails instead of silently parametrizing to nothing."""
    if not CMD_REGISTRY:
        pytest.fail("CMD_REGISTRY is empty")


@pytest.mark.parametrize("name", sorted(CMD_REGISTRY))
def test_main_validates_before_processing(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every command validates before reading other arguments or starting work."""

    class ValidationReachedError(Exception):
        pass

    def stop_validation(self: ClefCommand, args: Namespace) -> object:
        raise ValidationReachedError

    cls = CMD_REGISTRY[name]
    monkeypatch.setattr(cls, "validate_arguments", stop_validation)
    with pytest.raises(ValidationReachedError):
        cls().main(Namespace())


LOGGER = logging.getLogger("edition_tools.commands.test_helpers")


def _records(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str, str]]:
    """Return ``(logger name, level, message)`` of every captured record."""
    return [(r.name, r.levelname, r.getMessage()) for r in caplog.records]


def test_reported_error_is_a_draft_builder_error() -> None:
    """ReportedError is caught by every existing ``except DraftBuilderError``."""
    assert issubclass(ReportedError, DraftBuilderError)


def test_exit_on_error_reported_exits_silently(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A ReportedError exits 1 without logging anything."""
    with pytest.raises(SystemExit) as exc, exit_on_error(LOGGER):
        raise ReportedError
    assert exc.value.code == 1
    assert caplog.records == []


def test_exit_on_error_logs_other_errors_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Another DraftBuilderError is logged once on the given logger, then exit 1."""
    with pytest.raises(SystemExit) as exc, exit_on_error(LOGGER):
        raise BuildError("broken")
    assert exc.value.code == 1
    assert _records(caplog) == [(LOGGER.name, "ERROR", "broken")]


def test_exit_on_error_passes_through_other_exits() -> None:
    """Without an error the block runs; a SystemExit inside passes unchanged."""
    with exit_on_error(LOGGER):
        ran = True
    assert ran
    with pytest.raises(SystemExit) as exc, exit_on_error(LOGGER):
        raise SystemExit(2)
    assert exc.value.code == 2


def test_fail_logs_on_given_logger(caplog: pytest.LogCaptureFixture) -> None:
    """``fail`` logs the message as an error on ``logger`` and exits 1."""
    with pytest.raises(SystemExit) as exc:
        fail("bad value", logger=LOGGER)
    assert exc.value.code == 1
    assert _records(caplog) == [(LOGGER.name, "ERROR", "bad value")]
