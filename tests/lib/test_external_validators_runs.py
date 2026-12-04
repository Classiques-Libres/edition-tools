# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for vnu batching, safe extraction and tool resolution."""

import math
import os
import subprocess
import tempfile
import zipfile
from collections.abc import Sequence
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.errors import BuildError
from edition_tools.lib.external_validators import (
    INSTALL_HINTS,
    TOOL_VARIABLES,
    TOOLS,
    VNU_BATCH_SIZE,
    extract_archive,
    resolve,
    run_vnu,
)

PBT = settings(max_examples=100, deadline=None)


class FakeRunner:
    """Command_Runner recording every call; never starts a process."""

    def __init__(self) -> None:
        """Start with no recorded call."""
        self.calls: list[list[str]] = []

    def run(
        self, args: Sequence[str], *, timeout: float
    ) -> subprocess.CompletedProcess[str]:
        """Record ``args`` and report an empty, clean vnu result."""
        self.calls.append(list(args))
        return subprocess.CompletedProcess(args, 0, '{"messages": []}', "")


def _zip(path: Path, names: Sequence[str]) -> None:
    """Write an archive holding one small file per name, names kept verbatim."""
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(zipfile.ZipInfo(name), "x")


# Feature: lint-and-build-commands, Property 19: vnu invocation batches files correctly
# **Validates: Requirements 18.5**
@PBT
@given(
    numbers=st.lists(st.integers(0, 9999), unique=True, max_size=250),
    kinds=st.data(),
)
def test_vnu_batches(numbers: list[int], kinds: st.DataObject) -> None:
    """Each batch has at most 100 files; together they are the sorted input."""
    names = [
        kinds.draw(st.sampled_from(["text/%04d.xhtml", "images/%04d.svg"])) % n
        for n in numbers
    ]
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        epub = base / "book.epub"
        _zip(epub, [*names, "css/core.css"])
        work = base / "work"
        work.mkdir()
        runner = FakeRunner()
        result = run_vnu(runner, Path("vnu"), epub, timeout=1, workdir=work)
    assert result == []
    assert len(runner.calls) == math.ceil(len(names) / VNU_BATCH_SIZE)
    seen: list[str] = []
    for call in runner.calls:
        files = call[4:]
        assert 0 < len(files) <= VNU_BATCH_SIZE
        seen.extend(Path(f).as_posix().split("/extracted/", 1)[1] for f in files)
    assert seen == sorted(names)


_SAFE_PREFIXES = ["", "./", "x/../", "d/../"]
_UNSAFE = ["../evil", "/abs", "a/../../evil", "C:/x", "..\\evil", "..", "d/../.."]


# Feature: lint-and-build-commands, Property 20: Archive extraction rejects unsafe names
# **Validates: Requirements 18.8**
@PBT
@given(
    prefixes=st.lists(st.sampled_from(_SAFE_PREFIXES), max_size=8),
    unsafe=st.one_of(st.none(), st.sampled_from(_UNSAFE)),
    position=st.integers(0, 8),
)
def test_extraction_safety(
    prefixes: list[str], unsafe: str | None, position: int
) -> None:
    """Extraction writes exactly the safe entries, or nothing and raises."""
    names = [f"{p}f{i}.xhtml" for i, p in enumerate(prefixes)]
    if unsafe is not None:
        names.insert(min(position, len(names)), unsafe)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        epub = base / "book.epub"
        _zip(epub, names)
        dest = base / "out"
        dest.mkdir()
        if unsafe is not None:
            with pytest.raises(BuildError):
                extract_archive(epub, dest)
            assert sorted(base.rglob("*")) == sorted([epub, dest])
            # run_vnu reports it as an error message and starts no process.
            runner = FakeRunner()
            work = base / "work"
            work.mkdir()
            messages = run_vnu(runner, Path("vnu"), epub, timeout=1, workdir=work)
            assert runner.calls == []
            assert [m.severity for m in messages] == ["error"]
        else:
            expected = sorted(f"f{i}.xhtml" for i in range(len(prefixes)))
            assert extract_archive(epub, dest) == expected
            found = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*"))
            assert found == expected


# Feature: lint-and-build-commands, Property 21: Tool_Executable resolution precedence
# **Validates: Requirements 17.5, 17.6, 17.7**
@PBT
@given(
    tool=st.sampled_from(TOOLS),
    # Windows has no execute bit: os.access(X_OK) is true for any file.
    variable=st.sampled_from(
        ["unset", "executable"] + ([] if os.name == "nt" else ["plain"])
    ),
    on_path=st.booleans(),
)
def test_resolution_precedence(tool: str, variable: str, on_path: bool) -> None:
    """The variable wins when valid, fails loudly when not, else PATH decides."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        ext = ".exe" if os.name == "nt" else ""  # Windows decides by suffix
        executable = base / f"custom{ext}"
        executable.write_text("#!/bin/sh\n")
        executable.chmod(0o755)
        plain = base / "plain"
        plain.write_text("data")
        plain.chmod(0o644)
        bindir = base / "bin"
        bindir.mkdir()
        on_path_file = bindir / f"{tool}{ext}"
        if on_path:
            on_path_file.write_text("#!/bin/sh\n")
            on_path_file.chmod(0o755)
        env = {"PATH": str(bindir)}
        var = TOOL_VARIABLES[tool]
        if variable == "executable":
            env[var] = str(executable)
        elif variable == "plain":
            env[var] = str(plain)

        if variable == "executable":
            assert resolve(tool, env=env) == executable
        elif variable == "plain":
            with pytest.raises(BuildError, match=var):
                resolve(tool, env=env)
        elif on_path:
            assert resolve(tool, env=env) == on_path_file
        else:
            with pytest.raises(BuildError) as info:
                resolve(tool, env=env)
            assert tool in str(info.value)
            assert INSTALL_HINTS[tool] in str(info.value)
