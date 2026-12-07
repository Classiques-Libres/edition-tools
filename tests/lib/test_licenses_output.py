# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property test: the selected license is reflected in every generated file."""

import tempfile
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from lxml import etree

from edition_tools.lib.draft_builder import build_draft
from edition_tools.lib.errors import DraftBuilderError
from edition_tools.lib.licenses import LICENSE_URLS, SUPPORTED_LICENSES
from edition_tools.lib.metadata_writer import DraftMetadata
from edition_tools.lib.template_strings import load_strings
from edition_tools.lib.typography.registry import apply_typography

DC_NS = "http://purl.org/dc/elements/1.1/"
SOURCE_URL = "https://fr.wikibooks.org/wiki/Livre_exemple"


@st.composite
def _license_spelling(draw: st.DrawFn) -> tuple[str, str]:
    """Return ``(canonical id, spelling)`` with random case and padding."""
    license_id = draw(st.sampled_from(SUPPORTED_LICENSES))
    cased = "".join(draw(st.sampled_from((c.lower(), c.upper()))) for c in license_id)
    pad = st.text(alphabet=" \t", max_size=3)
    return license_id, draw(pad) + cased + draw(pad)


def _all_text(project: Path) -> str:
    """Return the concatenated text of every generated file."""
    return "\n".join(
        p.read_text(encoding="utf-8") for p in project.rglob("*") if p.is_file()
    )


# Feature: create-draft-command, Property 26: License is reflected in every place it is written  # noqa: E501
@settings(max_examples=100, deadline=None)
@given(
    spelling=_license_spelling(),
    with_source=st.booleans(),
    language=st.sampled_from(["fr", "en", "de", "xx-YY"]),
)
def test_license_reflected_everywhere(
    spelling: tuple[str, str], with_source: bool, language: str
) -> None:
    """License name and URL are in the OPF; source credit only if attribution.

    **Validates: Requirements 10.1, 10.2, 10.5, 10.6, 10.7**
    """
    license_id, text = spelling
    url = LICENSE_URLS[license_id]
    source = SOURCE_URL if with_source else None
    metadata = DraftMetadata(
        authors=["Victor Hugo"],
        title="Les Misérables",
        language_tag=language,
        source_url=source,
        license=text,
    )
    with tempfile.TemporaryDirectory() as tmp:
        project = build_draft(metadata, Path(tmp), source_url=None, force=False)
        epub = project / "src" / "epub"
        opf = etree.parse(epub / "content.opf")
        rights = [e.text for e in opf.iter(f"{{{DC_NS}}}rights")]
        uncopyright = (epub / "text" / "uncopyright.xhtml").read_text(encoding="utf-8")
        everything = _all_text(project)
    name = load_strings(language)[f"license-{license_id}-name"]
    assert rights == [apply_typography(language, name)]
    assert opf.xpath("//*[local-name()='link' and @rel='cc:license']/@href") == [url]
    assert url in uncopyright
    if source and license_id != "cc0-1.0":
        assert source in uncopyright
    else:
        assert source is None or source not in uncopyright
    assert "{{" not in everything


# Feature: create-draft-command, Property 26: License is reflected in every place it is written  # noqa: E501
@settings(max_examples=100, deadline=None)
@given(value=st.text(max_size=30))
def test_unsupported_license_rejected_creates_nothing(value: str) -> None:
    """Any string that is not a supported id is rejected and nothing is created.

    **Validates: Requirements 10.6, 10.7**
    """
    if value.strip().lower() in LICENSE_URLS:
        return
    metadata = DraftMetadata(
        authors=["Victor Hugo"],
        title="Les Misérables",
        language_tag="fr",
        license=value,
    )
    with tempfile.TemporaryDirectory() as tmp:
        with pytest.raises(DraftBuilderError):
            build_draft(metadata, Path(tmp), source_url=None, force=False)
        assert list(Path(tmp).iterdir()) == []
