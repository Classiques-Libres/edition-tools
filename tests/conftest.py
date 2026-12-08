# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Shared pytest fixtures: state isolation and factories for the test suite."""

import locale
import logging
import os
import subprocess
import sys
from argparse import ArgumentParser
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from hypothesis import settings

# Under pytest-xdist, CPU contention between workers can trip Hypothesis'
# 200 ms deadline; drop it there only. Serial runs keep the default profile.
if os.environ.get("PYTEST_XDIST_WORKER"):
    settings.register_profile("xdist", deadline=None)
    settings.load_profile("xdist")

# Module-level ``I18n`` objects fix their language at import time, so pin the
# locale to English before the package is imported (the ``fixed_locale``
# fixture only applies once a test runs). Restored right after the imports.
_real_getlocale = locale.getlocale


def _english_locale(category: int = locale.LC_CTYPE) -> tuple[str, str]:
    return "en_US", "UTF-8"


locale.getlocale = _english_locale
try:
    from edition_tools.commands import *  # noqa: F403  (populates the registry)
    from edition_tools.commands.clef_command import (
        CMD_REGISTRY,
        ClefCommand,
        register_command,
    )
    from edition_tools.i18n import LOCALES
finally:
    locale.getlocale = _real_getlocale

DEFAULT_TIMEOUT = 30


@pytest.fixture(autouse=True)
def isolate_registry() -> Iterator[None]:
    """Restore CMD_REGISTRY to its exact pre-test content."""
    snapshot = dict(CMD_REGISTRY)
    yield
    CMD_REGISTRY.clear()
    CMD_REGISTRY.update(snapshot)


@pytest.fixture(autouse=True)
def isolate_locales() -> Iterator[None]:
    """Restore the i18n LOCALES cache to its exact pre-test content."""
    snapshot = dict(LOCALES)
    yield
    LOCALES.clear()
    LOCALES.update(snapshot)


@pytest.fixture(autouse=True)
def fixed_locale(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pin locale.getlocale to ("en_US", "UTF-8") for the test."""
    monkeypatch.setattr(
        "edition_tools.i18n.locale.getlocale",
        lambda: ("en_US", "UTF-8"),
    )


@pytest.fixture(autouse=True)
def isolate_root_logger() -> Iterator[logging.Logger]:
    """Restore the root logger level and non-pytest handlers after the test."""
    root = logging.getLogger()
    saved_level = root.level
    saved_handlers = list(root.handlers)
    yield root
    root.setLevel(saved_level)
    for handler in list(root.handlers):
        is_pytest = type(handler).__module__.startswith("_pytest")
        if handler not in saved_handlers and not is_pytest:
            root.removeHandler(handler)
    for handler in saved_handlers:
        if handler not in root.handlers and not (
            type(handler).__module__.startswith("_pytest")
        ):
            root.addHandler(handler)


@pytest.fixture
def make_command() -> Callable[..., type[ClefCommand]]:
    """Return a factory for concrete ClefCommand subclasses, optionally registered."""

    def factory(
        name: str,
        main: Callable[..., object] | None = None,
        description: str = "A test command.",
        register: bool = True,
    ) -> type[ClefCommand]:
        """Build a ClefCommand subclass and register it under ``name``."""

        def build_parser(self: ClefCommand, parser: ArgumentParser) -> ArgumentParser:
            """Return the parser unchanged."""
            return parser

        def get_description(self: ClefCommand, short: bool = True) -> str:
            """Return the fixed description."""
            return description

        def run(self: ClefCommand, args: object) -> None:
            """Delegate to the given main callable, if any."""
            if main is not None:
                main(args)

        cls = type(
            f"Fake_{name.replace('-', '_')}",
            (ClefCommand,),
            {
                "build_parser": build_parser,
                "get_description": get_description,
                "main": run,
            },
        )
        return register_command(name)(cls) if register else cls

    return factory


def _run(
    args: list[str],
    cwd: Path | None,
    timeout: float,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a Python subprocess with UTF-8 output, no shell, and a timeout.

    ``env`` entries override the defaults (e.g. a different ``LC_ALL``).
    """
    env = {**os.environ, "PYTHONUTF8": "1", "LC_ALL": "C.UTF-8", **(env or {})}
    return subprocess.run(
        [sys.executable, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=timeout,
        cwd=cwd,
        env=env,
        check=False,
    )


@pytest.fixture
def run_cli() -> Callable[..., subprocess.CompletedProcess[str]]:
    """Return a runner for `python -m edition_tools.cli *args`."""

    def runner(
        *args: str, timeout: float = DEFAULT_TIMEOUT, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run the CLI module in a subprocess, with optional env overrides."""
        return _run(["-m", "edition_tools.cli", *args], None, timeout, env)

    return runner


@pytest.fixture
def run_pytest() -> Callable[..., subprocess.CompletedProcess[str]]:
    """Return a runner for `python -m pytest -p no:cacheprovider *args`."""

    def runner(
        *args: str, cwd: Path, timeout: float = DEFAULT_TIMEOUT * 4
    ) -> subprocess.CompletedProcess[str]:
        """Run pytest in a subprocess from an explicit working directory."""
        return _run(["-m", "pytest", "-p", "no:cacheprovider", *args], cwd, timeout)

    return runner


@pytest.fixture(scope="session")
def project_root() -> Path:
    """Return the directory that holds pyproject.toml."""
    return Path(__file__).resolve().parent.parent
