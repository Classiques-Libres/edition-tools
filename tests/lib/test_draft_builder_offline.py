# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the offline mode of ``build_draft`` (no source URL)."""

from pathlib import Path

import pytest
from lxml import etree

from classiques_libres_tools.lib import draft_builder, http_client
from classiques_libres_tools.lib.draft_builder import build_draft
from classiques_libres_tools.lib.errors import DraftBuilderError
from classiques_libres_tools.lib.metadata_writer import DraftMetadata

XHTML_NS = "http://www.w3.org/1999/xhtml"


def _metadata() -> DraftMetadata:
    """Return minimal valid metadata."""
    return DraftMetadata(
        authors=["Victor Hugo"], title="Les Misérables", language_tag="fr"
    )


def test_no_source_url_never_fetches_and_body_is_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a source URL nothing is downloaded and the body stays empty."""

    def fail(*args: object, **kwargs: object) -> None:
        """Fail the test if any network access is attempted."""
        raise AssertionError("http_client.fetch must not be called")

    monkeypatch.setattr(http_client, "fetch", fail)
    monkeypatch.setattr(draft_builder, "resolve_source", fail)

    project = build_draft(_metadata(), tmp_path, source_url=None, force=False)

    root = etree.parse(project / "src" / "epub" / "text" / "body.xhtml").getroot()
    body = root.find(f"{{{XHTML_NS}}}body")
    assert body is not None
    # Only the template's stub section (a heading for build-toc), no content.
    (section,) = body
    assert [c.tag for c in section] == [f"{{{XHTML_NS}}}h2"]
    assert not any(p.tag.endswith("}p") for p in body.iter())


def test_missing_output_dir_raises_and_leaves_nothing(tmp_path: Path) -> None:
    """A missing output directory yields DraftBuilderError and creates nothing."""
    missing = tmp_path / "does-not-exist"

    with pytest.raises(DraftBuilderError):
        build_draft(_metadata(), missing, source_url=None, force=False)

    assert not missing.exists()
    assert list(tmp_path.iterdir()) == []


def test_unwritable_output_dir_raises_and_leaves_nothing(tmp_path: Path) -> None:
    """An output path that is a file (not writable as a directory) is rejected."""
    not_a_dir = tmp_path / "file"
    not_a_dir.write_text("x")

    with pytest.raises(DraftBuilderError):
        build_draft(_metadata(), not_a_dir, source_url=None, force=False)

    assert [p.name for p in tmp_path.iterdir()] == ["file"]
    assert not_a_dir.read_text() == "x"


def test_license_selects_url_notice_and_source_credit(tmp_path: Path) -> None:
    """CC BY-SA 4.0 sets rights, notice and keeps the source credit; CC0 drops it."""
    import dataclasses

    md = dataclasses.replace(
        _metadata(), license="CC-BY-SA-4.0", source_url="https://x.org/b"
    )
    epub = build_draft(md, tmp_path, source_url=None, force=False) / "src" / "epub"
    url = "https://creativecommons.org/licenses/by-sa/4.0/"
    assert url in (epub / "content.opf").read_text(encoding="utf-8")
    unc = (epub / "text" / "uncopyright.xhtml").read_text(encoding="utf-8")
    assert url in unc
    assert "Partage dans les mêmes conditions 4.0" in unc
    assert 'id="source-credit"' in unc

    cc0 = dataclasses.replace(_metadata(), source_url="https://x.org/b")
    out = tmp_path / "o"
    out.mkdir()
    epub = build_draft(cc0, out, source_url=None, force=False) / "src" / "epub"
    unc = (epub / "text" / "uncopyright.xhtml").read_text(encoding="utf-8")
    assert "source-credit" not in unc


def test_unsupported_license_raises_before_any_change(tmp_path: Path) -> None:
    """An unsupported license raises DraftBuilderError and creates nothing."""
    import dataclasses

    md = dataclasses.replace(_metadata(), license="gpl")
    with pytest.raises(DraftBuilderError, match=r"cc0-1\.0"):
        build_draft(md, tmp_path, source_url=None, force=False)
    assert list(tmp_path.iterdir()) == []
