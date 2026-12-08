# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the CLI entry point: in-process (Req 7) and subprocess (Req 9)."""

import argparse
import logging
import subprocess
import sys
from collections.abc import Callable
from typing import cast
from unittest import mock

import pytest

from edition_tools import cli
from edition_tools.commands.clef_command import CMD_REGISTRY
from edition_tools.i18n import I18n
from edition_tools.version import get_version_string

RunCli = Callable[..., subprocess.CompletedProcess[str]]


def subcommand_names(parser: argparse.ArgumentParser) -> list[str]:
    """Return the subcommand names of a parser, in registration order.

    argparse has no public accessor for them, so this is the single place that
    touches the private ``_SubParsersAction``.
    """
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):  # pyright: ignore[reportPrivateUsage]
            typed_action = cast(
                "argparse._SubParsersAction[argparse.ArgumentParser]",  # pyright: ignore[reportPrivateUsage]
                action,
            )
            return list(typed_action.choices)
    pytest.fail("parser has no subcommands")


def run_main(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    """Run ``cli.main()`` with the given command-line arguments."""
    monkeypatch.setattr(sys, "argv", ["edition-tools", *args])
    cli.main()


class TestParser:
    """Subcommand listing built from the registry."""

    def test_names_match_registry(self) -> None:
        """The subcommand set equals the registry keys."""
        assert set(subcommand_names(cli.build_parser())) == set(CMD_REGISTRY)

    def test_names_unique_and_sorted(self) -> None:
        """Subcommand names are unique and sorted."""
        names = subcommand_names(cli.build_parser())
        assert len(names) == len(set(names))
        assert names == sorted(names)


class TestErrors:
    """Argument errors exit with status 2 and run nothing."""

    def test_verbose_and_quiet_conflict(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        make_command: Callable[..., type],
    ) -> None:
        """-v with -q exits 2, prints usage to stderr, runs no command."""
        main = mock.Mock()
        make_command("alpha", main=main)
        with pytest.raises(SystemExit) as excinfo:
            run_main(monkeypatch, "-v", "-q", "alpha")
        assert excinfo.value.code == 2
        assert "usage:" in capsys.readouterr().err
        main.assert_not_called()

    def test_unknown_command(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        make_command: Callable[..., type],
    ) -> None:
        """An unknown command exits 2 and names it; no command runs."""
        main = mock.Mock()
        make_command("alpha", main=main)
        with pytest.raises(SystemExit) as excinfo:
            run_main(monkeypatch, "no-such-command")
        assert excinfo.value.code == 2
        err = capsys.readouterr().err
        assert "usage:" in err
        assert "no-such-command" in err
        main.assert_not_called()


class TestFlags:
    """Global flags: -V, -v, -q, -h."""

    def test_version(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """-V prints version to stdout and exits 0."""
        with pytest.raises(SystemExit) as excinfo:
            run_main(monkeypatch, "-V")
        assert excinfo.value.code == 0
        out = capsys.readouterr().out
        assert f"Classiques Libres CLI Version {get_version_string()}" in out

    @pytest.mark.parametrize(
        ("flag", "level"),
        [("-v", logging.DEBUG), ("-q", logging.WARNING)],
        ids=["verbose", "quiet"],
    )
    def test_log_level(
        self, monkeypatch: pytest.MonkeyPatch, flag: str, level: int
    ) -> None:
        """-v sets the root level to DEBUG and -q to WARNING."""
        logging.getLogger().setLevel(logging.INFO)
        run_main(monkeypatch, flag)
        assert logging.getLogger().level == level

    def test_help(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """-h prints help to stdout and exits 0."""
        with pytest.raises(SystemExit) as excinfo:
            run_main(monkeypatch, "-h")
        assert excinfo.value.code == 0
        assert "usage:" in capsys.readouterr().out


class TestDispatch:
    """Command selection and the no-command fallback."""

    def test_only_selected_command_runs(
        self, monkeypatch: pytest.MonkeyPatch, make_command: Callable[..., type]
    ) -> None:
        """Only the selected command's main runs, once, with the Namespace."""
        alpha, beta = mock.Mock(), mock.Mock()
        make_command("alpha", main=alpha)
        make_command("beta", main=beta)
        run_main(monkeypatch, "alpha")
        alpha.assert_called_once()
        beta.assert_not_called()
        (args,) = alpha.call_args.args
        assert isinstance(args, argparse.Namespace)
        assert args.command == "alpha"

    def test_no_command_prints_help(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Without a command, help goes to stdout and nothing exits."""
        run_main(monkeypatch)
        assert "usage:" in capsys.readouterr().out


def run_checked(run_cli: RunCli, *args: str) -> subprocess.CompletedProcess[str]:
    """Run the CLI in a subprocess and assert it wrote no traceback (Req 9.5)."""
    proc = run_cli(*args)
    assert "Traceback" not in proc.stderr
    return proc


class TestEntryPoint:
    """The CLI module run as a subprocess with the test interpreter."""

    def test_help(self, run_cli: RunCli) -> None:
        """-h exits 0 and lists the description, options and every command."""
        proc = run_checked(run_cli, "-h")
        assert proc.returncode == 0
        assert I18n("cli", "en").gettranslation("description") in proc.stdout
        for option in ("-h", "-V", "-v", "-q"):
            assert option in proc.stdout
        for name in CMD_REGISTRY:
            assert name in proc.stdout

    def test_version(self, run_cli: RunCli) -> None:
        """-V exits 0 and prints the version string."""
        proc = run_checked(run_cli, "-V")
        assert proc.returncode == 0
        assert get_version_string() in proc.stdout

    @pytest.mark.skipif(
        sys.platform == "win32", reason="LC_ALL does not drive the Windows locale"
    )
    def test_version_with_unset_locale(self, run_cli: RunCli) -> None:
        """-V under the C locale exits 0 and prints the version (bug 1.1).

        **Validates: Requirements 2.1**
        """
        proc = run_cli("-V", env={"LC_ALL": "C", "LANG": "C"})
        assert proc.returncode == 0, proc.stderr
        assert "Traceback" not in proc.stderr
        assert get_version_string() in proc.stdout

    def test_command_help(self, run_cli: RunCli) -> None:
        """`clean -h` exits 0 with usage text that mentions clean."""
        proc = run_checked(run_cli, "clean", "-h")
        assert proc.returncode == 0
        assert proc.stdout.startswith("usage:")
        assert "clean" in proc.stdout

    def test_unknown_command(self, run_cli: RunCli) -> None:
        """An unknown command exits non-zero with an invalid choice error."""
        proc = run_checked(run_cli, "no-such-command")
        assert proc.returncode != 0
        assert "invalid choice" in proc.stderr
