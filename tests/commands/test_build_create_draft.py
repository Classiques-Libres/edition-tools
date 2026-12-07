# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Consistency of the build commands with a fresh ``create-draft`` project."""

from collections.abc import Callable
from pathlib import Path
from subprocess import CompletedProcess

from lxml import etree

RunCli = Callable[..., CompletedProcess[str]]


def _snapshot(root: Path) -> dict[Path, bytes]:
    """Return the bytes of every file under ``root``."""
    return {p: p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def test_build_commands_on_fresh_draft_are_idempotent(
    run_cli: RunCli, tmp_path: Path
) -> None:
    """The four build commands succeed on a fresh draft and a rerun changes nothing.

    No ``--source-url`` is given, so no network access happens.

    **Validates: Requirements 5.5, 7.4, 9.8, 9.9, 14.4**
    """
    result = run_cli(
        "create-draft",
        "--author",
        "Victor Hugo",
        "--title",
        "Les Misérables",
        "--language",
        "fr",
        "--output-dir",
        str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    (project,) = (p for p in tmp_path.iterdir() if p.is_dir())
    epub = project / "src" / "epub"
    opf = etree.parse(epub / "content.opf")
    hrefs = opf.xpath("/*[local-name()='package']/*[local-name()='manifest']/*/@href")
    assert hrefs and all((epub / href).is_file() for href in hrefs)
    text_dir = str(project / "src" / "epub" / "text")
    steps = [
        ("build-title", text_dir),
        ("build-manifest", str(project)),
        ("build-spine", str(project)),
        ("build-toc", str(project)),
    ]

    for name, target in steps:
        result = run_cli(name, target)
        assert result.returncode == 0, f"{name}: {result.stdout}{result.stderr}"
    first = _snapshot(project)

    for name, target in steps:
        result = run_cli(name, target)
        assert result.returncode == 0, f"{name}: {result.stdout}{result.stderr}"
    assert _snapshot(project) == first
