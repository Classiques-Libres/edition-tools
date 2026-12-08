# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests for the build command (no real tool, no network)."""

import contextlib
import io
import subprocess
import tempfile
import zipfile
from argparse import ArgumentParser
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.commands import build
from edition_tools.lib import build_runner
from edition_tools.lib.external_validators import ExternalMessage

CONTAINER = (
    '<?xml version="1.0"?><container version="1.0" '
    'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
    '<rootfile full-path="epub/content.opf" '
    'media-type="application/oebps-package+xml"/></rootfiles></container>'
)
OPF = (
    '<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0">'
    "<metadata><dc:identifier>{identifier}</dc:identifier>"
    "<dc:title>{title}</dc:title><dc:language>fr</dc:language></metadata><manifest>"
    '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" '
    'properties="nav"/></manifest><spine/></package>'
)
PAGE = (
    '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>T</title></head>'
    "<body><section><p>x</p></section></body></html>"
)


class FakeRunner:
    """A Command_Runner that must never be reached."""

    def run(
        self, args: Sequence[str], *, timeout: float
    ) -> subprocess.CompletedProcess[str]:
        """Fail: these tests never start a process."""
        raise AssertionError(f"unexpected process: {args}")


def _project(root: Path, identifier: str, title: str = "T") -> Path:
    """Write a minimal buildable project under ``root`` and return it."""
    files = {
        "src/META-INF/container.xml": CONTAINER,
        "src/epub/content.opf": OPF.format(identifier=identifier, title=title),
        "src/epub/nav.xhtml": PAGE,
    }
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, "utf-8")
    return root


def _run_main(*argv: str) -> int:
    """Run ``build`` in process with the fake runner; return the exit status."""
    parser = build.Build(FakeRunner()).build_parser(ArgumentParser())
    args = parser.parse_args(argv)
    status = 0
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            build.Build(FakeRunner()).main(args)
        except SystemExit as exit_:
            assert exit_.code is None or isinstance(exit_.code, int)
            status = exit_.code or 0
    return status


@pytest.fixture(scope="module")
def one_project(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return a buildable project shared by the examples of a test."""
    return _project(tmp_path_factory.mktemp("book"), "urn:book")


messages = st.lists(
    st.builds(
        ExternalMessage,
        tool=st.sampled_from(["epubcheck", "vnu", "ace"]),
        severity=st.sampled_from(["error", "warning"]),
        path=st.none(),
        line=st.none(),
        text=st.text("abc xyz", max_size=5),
    ),
    max_size=6,
)


# Feature: lint-and-build-commands, Property 18: External_Report exit status derivation
@settings(max_examples=100, deadline=None)
@given(found=messages)
def test_exit_status_follows_error_messages(
    one_project: Path, found: list[ExternalMessage]
) -> None:
    """**Validates: Requirements 19.9, 19.10**: exit 1 iff an error message."""
    with (
        tempfile.TemporaryDirectory() as out,
        mock.patch.object(
            build.external_validators,
            "resolve_all",
            return_value={"epubcheck": Path("epubcheck")},
        ),
        mock.patch.object(
            build.external_validators, "run_selected", return_value=found
        ),
    ):
        status = _run_main("--epubcheck", "-o", out, str(one_project))
    assert status == (1 if any(m.severity == "error" for m in found) else 0)


# Feature: lint-and-build-commands, Property 22: Epub_Stem collision detection
@settings(max_examples=100, deadline=None)
@given(
    first=st.text("ab", min_size=1, max_size=2),
    second=st.text("ab", min_size=1, max_size=2),
)
def test_stem_collision_keeps_the_first(first: str, second: str) -> None:
    """**Validates: Requirements 12.6**: equal stems skip the second project."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        one = _project(root / "one", f"urn/{first}", "First")
        two = _project(root / "two", f"urn/{second}", "Second")
        out = root / "out"
        status = _run_main("-o", str(out), str(one), str(two))
        built = sorted(p.name for p in out.glob("*.epub"))
        if first == second:
            assert status == 1
            assert len(built) == 1
            assert b"First" in _opf(out / built[0])
        else:
            assert status == 0
            assert len(built) == 2


def _opf(epub: Path) -> bytes:
    """Return the OPF bytes of an Epub_File."""
    with zipfile.ZipFile(epub) as archive:
        return archive.read("epub/content.opf")


# Feature: lint-and-build-commands, Property 1: Directories processed once, in order
@settings(max_examples=100, deadline=None)
@given(names=st.lists(st.sampled_from(["a", "b", "c", "d"]), min_size=1, max_size=10))
def test_directories_processed_once_in_order(names: list[str]) -> None:
    """**Validates: Requirements 10.6**: duplicates dropped, order kept."""
    seen: list[Path] = []

    def record(self: object, directory: Path) -> list[str]:
        """Record the directory instead of processing it."""
        seen.append(directory)
        return []

    with mock.patch.object(build_runner.BuildRun, "process", record):
        _run_main(*names)
    assert seen == [Path(n) for n in dict.fromkeys(names)]
