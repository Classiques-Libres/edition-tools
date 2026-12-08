# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the write phases of ``lib.batch`` and ``lib.opf_project``.

Holds test-local copies of F's two "write changed files" routines (before
code-quality-refactor merges them into ``batch.write_changed``) and the property
comparing them with the shared routine.
"""

import logging
import tempfile
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import cast

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from lxml.etree import _ElementTree as LxmlElementTree  # pyright: ignore[reportPrivateUsage]

from edition_tools.i18n import I18n
from edition_tools.lib import batch, opf_project
from edition_tools.lib.cleaner import format_tree, parse_markup
from edition_tools.lib.errors import CleanError, ReportedError

BATCH_LOGGER = "edition_tools.lib.batch"
OPF_LOGGER = "edition_tools.lib.opf_project"

Replace = Callable[[Path, bytes], None]
"""``replace_file(path, data)`` with the ``ns`` already bound."""

type WriteResult = tuple[object, list[tuple[str, str, str]], list[bytes]]


class Exited(Exception):  # noqa: N818  (a marker, not an error)
    """Raised by the copies where F called ``sys.exit(1)``."""


# Copies of F. ``replace`` and ``read`` are injected rather than imported, so
# task 4.1 (``replace_file``/``read_text`` move to ``lib/files.py``) needs no
# change here; ``format_tree`` stays in ``cleaner``.
def _old_batch_write_changed(
    outputs: Iterable[tuple[Path, bytes, bytes]],
    translate: Callable[[str], str],
    *,
    replace: Replace,
) -> list[Path]:
    """Replace each changed file as F's ``batch.write_changed`` did."""
    logger = logging.getLogger(BATCH_LOGGER)
    rewritten: list[Path] = []
    try:
        for path, encoded, data in outputs:
            if encoded != data:
                replace(path, encoded)
                rewritten.append(path)
    except CleanError as error:
        logger.error(str(error))
        if rewritten:
            paths = ", ".join(str(path) for path in rewritten)
            logger.warning(translate("warning.rewritten").format(paths=paths))
        else:
            logger.warning(translate("warning.none-rewritten"))
        raise Exited from error
    return rewritten


def _old_opf_write_changed(
    queued: Sequence[tuple[Path, LxmlElementTree]],
    *,
    ns: str,
    read: Callable[[Path], bytes],
    replace: Replace,
) -> list[Path]:
    """Write the queued trees as F's ``opf_project.write_changed`` did."""
    logger = logging.getLogger(OPF_LOGGER)
    _ = I18n("build-manifest", "en").gettranslation
    outputs: list[tuple[Path, bytes]] = []
    for path, tree in queued:
        encoded = format_tree(tree, path=path, ns=ns).encode("utf-8")
        if encoded != read(path):
            outputs.append((path, encoded))
    rewritten: list[Path] = []
    try:
        for path, encoded in outputs:
            replace(path, encoded)
            rewritten.append(path)
    except CleanError:
        if rewritten:
            paths = ", ".join(str(path) for path in rewritten)
            logger.warning(_("warning.rewritten", ns).format(paths=paths))
        else:
            logger.warning(_("warning.none-rewritten", ns))
        raise
    return rewritten


def _failing_replace(fail_at: int | None) -> Replace:
    """Return a replace that writes the file, except the ``fail_at``-th call."""
    calls = [0]

    def replace(path: Path, data: bytes, **_kwargs: object) -> None:
        """Write ``data`` to ``path``, or raise on the chosen call."""
        index = calls[0]
        calls[0] += 1
        if index == fail_at:
            raise CleanError(f"cannot write {path.name}")
        path.write_bytes(data)

    return replace


def _records(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str, str]]:
    """Return ``(logger, level, message)`` of the captured records, then clear."""
    records = [(r.name, r.levelname, r.getMessage()) for r in caplog.records]
    caplog.clear()
    return records


def _files(tmp_path: Path, names: Sequence[str]) -> list[Path]:
    """Create one file per name holding ``old``; return their paths."""
    paths = [tmp_path / name for name in names]
    for path in paths:
        path.write_bytes(b"old")
    return paths


@pytest.mark.parametrize("fail_at", [None, 0, 1, 2])
def test_old_batch_write_changed_matches_f(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    fail_at: int | None,
) -> None:
    """The copy logs, writes and returns what F's ``batch.write_changed`` does."""
    caplog.set_level(logging.DEBUG)
    translate = I18n("clean", "en").gettranslation

    def run(write: Callable[[], list[Path]]) -> WriteResult:
        """Run ``write`` on fresh files; return its outcome, records and bytes."""
        paths = _files(tmp_path, ["a.css", "b.css", "c.css", "d.css"])
        try:
            outcome: object = write()
        except ReportedError, Exited:
            outcome = ("exit", 1)
        return outcome, _records(caplog), [p.read_bytes() for p in paths]

    def outputs() -> list[tuple[Path, bytes, bytes]]:
        """Return three changed files and one unchanged one."""
        names = ["a.css", "b.css", "c.css", "d.css"]
        news = [b"new", b"old", b"new", b"new"]
        return [(tmp_path / n, new, b"old") for n, new in zip(names, news, strict=True)]

    monkeypatch.setattr(batch, "replace_file", _failing_replace(fail_at))
    new = run(lambda: batch.write_changed(outputs(), ns="clean"))
    old = run(
        lambda: _old_batch_write_changed(
            outputs(), translate, replace=_failing_replace(fail_at)
        )
    )
    assert new == old


@pytest.mark.parametrize("fail_at", [None, 0, 1])
def test_old_opf_write_changed_matches_f(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    fail_at: int | None,
) -> None:
    """The copy logs, writes and raises what F's ``opf_project.write_changed`` does."""
    caplog.set_level(logging.DEBUG)
    ns = "build-spine"

    def run(
        write: Callable[[list[tuple[Path, LxmlElementTree]]], list[Path]],
    ) -> WriteResult:
        """Run ``write`` on fresh files; return its outcome, records and bytes."""
        paths = _files(tmp_path, ["a.xml", "b.xml", "c.xml"])
        (tmp_path / "b.xml").write_bytes(
            format_tree(parse_markup("<r/>", path=paths[1]), path=paths[1]).encode()
        )
        queued = [(p, parse_markup("<r/>", path=p)) for p in paths]
        try:
            outcome: object = write(queued)
        except CleanError as error:
            outcome = ("error", str(error))
        return outcome, _records(caplog), [p.read_bytes() for p in paths]

    monkeypatch.setattr(batch, "replace_file", _failing_replace(fail_at))
    new = run(lambda queued: opf_project.write_changed(queued, ns=ns))
    old = run(
        lambda queued: _old_opf_write_changed(
            queued,
            ns=ns,
            read=Path.read_bytes,
            replace=_failing_replace(fail_at),
        )
    )
    assert new == old


def test_discover_files_logs_missing_then_raises(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Missing targets are logged on ``batch.logger``, then ``ReportedError``."""
    caplog.set_level(logging.DEBUG)
    (tmp_path / "a.xhtml").write_text("<html/>", encoding="utf-8")
    missing = [tmp_path / "x.xhtml", tmp_path / "y"]
    with pytest.raises(ReportedError):
        batch.discover_files(
            [str(tmp_path / "a.xhtml"), *map(str, missing)], ns="typogrify"
        )
    _ = I18n("typogrify", "en").gettranslation
    assert _records(caplog) == [
        (BATCH_LOGGER, "ERROR", _("error.target-missing").format(path=path))
        for path in missing
    ]


# Feature: code-quality-refactor, Property 8: Shared helpers equal the code they replace
@settings(
    max_examples=100,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    changed=st.lists(st.booleans(), max_size=6),
    fail_at=st.integers(min_value=-1, max_value=7),
    log_error=st.booleans(),
)
def test_write_changed_preserves_both_families(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    changed: list[bool],
    fail_at: int,
    log_error: bool,
) -> None:
    """``batch.write_changed`` (both log orders) logs, writes and fails like F.

    ``log_error=True`` is the file-command family (``batch`` callers);
    ``log_error=False`` is the project family, through ``opf_project``.

    **Validates: Requirements 3.3, 3.4**
    """
    caplog.set_level(logging.DEBUG)
    names = [f"f{index}.xml" for index in range(len(changed))]
    formatted = format_tree(
        parse_markup("<r/>", path=Path("r.xml")), path=Path("r.xml")
    )

    def run(directory: Path, write: Callable[[list[Path]], list[Path]]) -> WriteResult:
        """Run ``write`` on fresh files; return its outcome, records and bytes."""
        paths = _files(directory, names)
        for path, is_changed in zip(paths, changed, strict=True):
            if not is_changed:
                path.write_bytes(formatted.encode())
        try:
            outcome: object = [p.name for p in write(paths)]
        except (ReportedError, Exited) as error:
            outcome = ("exit", str(error.__cause__))
        except CleanError as error:
            outcome = ("error", str(error))
        return outcome, _records(caplog), [p.read_bytes() for p in paths]

    def batch_outputs(paths: list[Path]) -> list[tuple[Path, bytes, bytes]]:
        """Return ``(path, new, old)`` with ``new`` differing where changed."""
        return [
            (p, b"new" if is_changed else b"old", b"old")
            for p, is_changed in zip(paths, changed, strict=True)
        ]

    def queued(paths: list[Path]) -> list[tuple[Path, LxmlElementTree]]:
        """Return one ``<r/>`` tree per path."""
        return [(p, parse_markup("<r/>", path=p)) for p in paths]

    with (
        tempfile.TemporaryDirectory() as new_dir,
        tempfile.TemporaryDirectory() as old_dir,
    ):
        monkeypatch.setattr(batch, "replace_file", _failing_replace(fail_at))
        if log_error:
            translate = I18n("clean", "en").gettranslation
            new = run(
                Path(new_dir),
                lambda p: batch.write_changed(batch_outputs(p), ns="clean"),
            )
            old = run(
                Path(old_dir),
                lambda p: _old_batch_write_changed(
                    batch_outputs(p), translate, replace=_failing_replace(fail_at)
                ),
            )
        else:
            new = run(
                Path(new_dir),
                lambda p: opf_project.write_changed(queued(p), ns="build-spine"),
            )
            old = run(
                Path(old_dir),
                lambda p: _old_opf_write_changed(
                    queued(p),
                    ns="build-spine",
                    read=Path.read_bytes,
                    replace=_failing_replace(fail_at),
                ),
            )
    # Paths differ only by directory; compare records with it normalized.
    assert _normalize(new, new_dir) == _normalize(old, old_dir)


def _normalize(result: WriteResult, directory: str) -> WriteResult:
    """Replace ``directory`` with ``<tmp>`` in the outcome and record messages."""
    outcome, records, data = result
    outcome = (
        tuple(
            str(part).replace(directory, "<tmp>")
            for part in cast(tuple[object, ...], outcome)
        )
        if isinstance(outcome, tuple)
        else outcome
    )
    records = [
        (name, level, msg.replace(directory, "<tmp>")) for name, level, msg in records
    ]
    return outcome, records, data


def test_read_files_is_lazy(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Each file is logged and read only when its item is requested."""
    caplog.set_level(logging.DEBUG)
    paths = _files(tmp_path, ["a.css", "b.css"])
    reader = batch.read_files(paths, ns="clean")
    assert caplog.records == []
    paths[1].write_bytes(b"\xff")  # invalid UTF-8: would fail if already read
    assert next(reader) == (paths[0], "old", b"old")
    assert len(caplog.records) == 1
    with pytest.raises(CleanError):
        next(reader)
