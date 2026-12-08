# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the create-draft command."""

import json
import logging
import re
import tempfile
from argparse import ArgumentParser
from collections.abc import Callable, Mapping
from pathlib import Path
from subprocess import CompletedProcess

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.commands import create_draft as module
from edition_tools.commands.clef_command import CMD_REGISTRY
from edition_tools.commands.create_draft import CreateDraft
from edition_tools.lib.gutenberg_importer import ImportResult
from edition_tools.lib.licenses import SUPPORTED_LICENSES
from edition_tools.lib.metadata_writer import DraftMetadata

RunCli = Callable[..., CompletedProcess[str]]

VALID = {"--author": "Victor Hugo", "--title": "Les Misérables", "--language": "fr"}
BLANKS = st.one_of(st.none(), st.text(alphabet=" \t\u00a0", max_size=5))
SLUG_DIR = "victor-hugo_les-miserables"


class _Collector(logging.Handler):
    """Logging handler that stores formatted messages (no pytest fixture)."""

    def __init__(self) -> None:
        """Start with an empty message list."""
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        """Store the formatted record message."""
        self.messages.append(record.getMessage())


def _parse(argv: list[str]):
    """Parse ``argv`` with the real create-draft parser."""
    return CreateDraft().build_parser(ArgumentParser()).parse_args(argv)


def _argv(values: Mapping[str, str | None]) -> list[str]:
    """Build an argv list, omitting options whose value is ``None``."""
    return [x for k, v in values.items() if v is not None for x in (k, v)]


# Feature: create-draft-command, Property 6: Required-field rejection creates nothing
@settings(max_examples=100)
@given(
    blanks=st.fixed_dictionaries({k: st.one_of(st.none(), BLANKS) for k in VALID}),
    chosen=st.sets(st.sampled_from(sorted(VALID)), min_size=1),
)
def test_missing_required_fields_create_nothing(
    blanks: dict[str, str | None], chosen: set[str]
) -> None:
    """Blank/omitted required fields: exit 1, every field named, nothing created.

    **Validates: Requirements 1.2, 8.7**
    """
    values = {k: (blanks[k] if k in chosen else v) for k, v in VALID.items()}
    handler = _Collector()
    module._logger.addHandler(handler)  # pyright: ignore[reportPrivateUsage]
    try:
        with tempfile.TemporaryDirectory() as tmp:
            argv = [*_argv(values), "--output-dir", tmp]
            with pytest.raises(SystemExit) as exc:
                CreateDraft().main(_parse(argv))
            assert exc.value.code == 1
            assert list(Path(tmp).iterdir()) == []
    finally:
        module._logger.removeHandler(handler)  # pyright: ignore[reportPrivateUsage]
    text = " ".join(handler.messages)
    for option in chosen:
        assert option in text


def test_registered_name() -> None:
    """The command is registered as ``create-draft``."""
    assert CMD_REGISTRY["create-draft"] is CreateDraft


def test_help_exits_zero(run_cli: RunCli) -> None:
    """``create-draft -h`` exits 0 and lists the options."""
    result = run_cli("create-draft", "-h")
    assert result.returncode == 0
    for option in ("--author", "--title", "--language", "--force", "--output-dir"):
        assert option in result.stdout


def test_invalid_language(run_cli: RunCli, tmp_path: Path) -> None:
    """A malformed language tag is rejected and nothing is created."""
    result = run_cli(
        "create-draft",
        *_argv({**VALID, "--language": "x"}),
        "--output-dir",
        str(tmp_path),
    )
    assert result.returncode != 0
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("option", "values"),
    [
        ("--author", ["a" * 201]),
        ("--title", ["t" * 301]),
        ("--author", [f"a{i}" for i in range(11)]),
    ],
)
def test_option_bounds(
    run_cli: RunCli, tmp_path: Path, option: str, values: list[str]
) -> None:
    """Too long or too many values are rejected and nothing is created."""
    base = {k: v for k, v in VALID.items() if k != option}
    args = _argv(base)
    for v in values:
        args += [option, v]
    result = run_cli("create-draft", *args, "--output-dir", str(tmp_path))
    assert result.returncode != 0
    assert list(tmp_path.iterdir()) == []


def test_success(run_cli: RunCli, tmp_path: Path) -> None:
    """A valid run exits 0 and creates the slugged project directory."""
    result = run_cli("create-draft", *_argv(VALID), "--output-dir", str(tmp_path))
    assert result.returncode == 0, result.stderr
    assert (tmp_path / SLUG_DIR / "mimetype").is_file()


def test_existing_dir_requires_force(run_cli: RunCli, tmp_path: Path) -> None:
    """An existing project directory is kept without ``--force``."""
    existing = tmp_path / SLUG_DIR
    existing.mkdir()
    (existing / "keep.txt").write_text("x")
    args = [*_argv(VALID), "--output-dir", str(tmp_path)]
    result = run_cli("create-draft", *args)
    assert result.returncode != 0
    assert [p.name for p in existing.iterdir()] == ["keep.txt"]
    forced = run_cli("create-draft", *args, "--force")
    assert forced.returncode == 0, forced.stderr
    assert not (existing / "keep.txt").exists()


def test_gutenberg_author_title_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Author and title missing on the CLI come from the (mocked) Gutenberg import."""
    url = "https://www.gutenberg.org/ebooks/135"
    fake = ImportResult(
        body_xhtml="<p>Bonjour</p>",
        source_url=url,
        author="Victor Hugo",
        title="Les Misérables",
    )

    def resolve(_url: str) -> ImportResult:
        return fake

    monkeypatch.setattr(module, "resolve_source", resolve)
    argv = ["--language", "fr", "--source-url", url, "--output-dir", str(tmp_path)]
    CreateDraft().main(_parse(argv))
    assert (tmp_path / SLUG_DIR / "src" / "epub" / "content.opf").is_file()


def test_gutenberg_without_metadata_fails(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """If the import lacks author/title too, the run fails and creates nothing."""
    url = "https://www.gutenberg.org/ebooks/135"
    fake = ImportResult(body_xhtml="<p>x</p>", source_url=url)

    def resolve(_url: str) -> ImportResult:
        return fake

    monkeypatch.setattr(module, "resolve_source", resolve)
    argv = ["--language", "fr", "--source-url", url, "--output-dir", str(tmp_path)]
    with pytest.raises(SystemExit) as exc:
        CreateDraft().main(_parse(argv))
    assert exc.value.code == 1
    assert list(tmp_path.iterdir()) == []


def test_locale_keys_in_both_files(project_root: Path) -> None:
    """Every key used by the command exists in both en.json and fr.json."""
    source = Path(module.__file__).read_text(encoding="utf-8")
    used = set(re.findall(r'_\(\s*"([^"]+)"', source))
    used |= set(re.findall(r'_bounded\([^,]+,\s*"([^"]+)"', source))
    assert used
    locales = project_root / "src" / "edition_tools" / "locales"
    for name in ("en.json", "fr.json"):
        keys = json.loads((locales / name).read_text(encoding="utf-8"))["create-draft"]
        assert used <= set(keys), (name, used - set(keys))


def _capture(monkeypatch: pytest.MonkeyPatch) -> list[DraftMetadata]:
    """Replace ``build_draft`` with a recorder of the metadata it receives."""
    seen: list[DraftMetadata] = []

    def fake(metadata: DraftMetadata, *_a: object, **_k: object) -> Path:
        """Record ``metadata`` and return a dummy path."""
        seen.append(metadata)
        return Path("dummy")

    monkeypatch.setattr(module, "build_draft", fake)
    return seen


def _run_main(argv: list[str]) -> list[logging.LogRecord]:
    """Run the command with a capturing handler; return the log records."""
    records: list[logging.LogRecord] = []

    class _Rec(logging.Handler):
        """Collect full records."""

        def emit(self, record: logging.LogRecord) -> None:
            """Store ``record``."""
            records.append(record)

    handler = _Rec()
    module._logger.addHandler(handler)  # pyright: ignore[reportPrivateUsage]
    old = module._logger.level  # pyright: ignore[reportPrivateUsage]
    module._logger.setLevel(logging.DEBUG)  # pyright: ignore[reportPrivateUsage]
    try:
        CreateDraft().main(_parse(argv))
    finally:
        module._logger.removeHandler(handler)  # pyright: ignore[reportPrivateUsage]
        module._logger.setLevel(old)  # pyright: ignore[reportPrivateUsage]
    return records


def test_invalid_license_exits_and_creates_nothing(tmp_path: Path) -> None:
    """An unsupported --license exits 1, names the value and supported ids."""
    handler = _Collector()
    module._logger.addHandler(handler)  # pyright: ignore[reportPrivateUsage]
    try:
        argv = [*_argv(VALID), "--license", "gpl", "--output-dir", str(tmp_path)]
        with pytest.raises(SystemExit) as exc:
            CreateDraft().main(_parse(argv))
    finally:
        module._logger.removeHandler(handler)  # pyright: ignore[reportPrivateUsage]
    assert exc.value.code == 1
    assert list(tmp_path.iterdir()) == []
    text = " ".join(handler.messages)
    assert "gpl" in text
    for license_id in SUPPORTED_LICENSES:
        assert license_id in text


def test_wikibooks_defaults_to_cc_by_sa(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A Wikibooks source without --license uses CC BY-SA 4.0 and logs info."""
    seen = _capture(monkeypatch)
    url = "https://fr.wikibooks.org/wiki/Livre"
    argv = [*_argv(VALID), "--source-url", url, "--output-dir", str(tmp_path)]
    records = _run_main(argv)
    assert seen[0].license == "cc-by-sa-4.0"
    assert any(
        r.levelno == logging.INFO and "cc-by-sa-4.0" in r.getMessage() for r in records
    )


def test_wikibooks_explicit_cc0_warns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An explicit CC0 on a Wikibooks source is kept, with a warning."""
    seen = _capture(monkeypatch)
    url = "https://fr.wikibooks.org/wiki/Livre"
    argv = [
        *_argv(VALID),
        "--source-url",
        url,
        "--license",
        "CC0-1.0",
        "--output-dir",
        str(tmp_path),
    ]
    records = _run_main(argv)
    assert seen[0].license == "cc0-1.0"
    assert any(r.levelno == logging.WARNING for r in records)


@pytest.mark.parametrize("url", [None, "https://www.gutenberg.org/ebooks/135"])
def test_non_wikibooks_defaults_to_cc0(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, url: str | None
) -> None:
    """Without Wikibooks, the default license is CC0 and nothing is warned."""
    seen = _capture(monkeypatch)
    argv = [*_argv(VALID), "--output-dir", str(tmp_path)]
    if url:
        argv += ["--source-url", url]
    records = _run_main(argv)
    assert seen[0].license == "cc0-1.0"
    assert not [r for r in records if r.levelno == logging.WARNING]
