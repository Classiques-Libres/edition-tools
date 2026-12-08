# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the locale files (``en.json`` and ``fr.json``)."""

import importlib.resources
import json
from typing import cast

import pytest

from edition_tools.commands.clef_command import CMD_REGISTRY

LANGS = ["en", "fr"]
CLI_KEYS = [
    "description",
    "help.help",
    "version.help",
    "verbose.help",
    "quiet.help",
    "epilog",
]


def load_locale(name: str) -> dict[str, dict[str, str]]:
    """Load ``<name>.json`` from the locales package, failing on bad JSON."""
    path = importlib.resources.files("edition_tools.locales") / f"{name}.json"
    try:
        return cast(
            dict[str, dict[str, str]], json.loads(path.read_text(encoding="utf-8"))
        )
    except json.JSONDecodeError as exc:
        pytest.fail(f"{name}.json: {exc.msg} at line {exc.lineno} column {exc.colno}")


def compare_locales(
    en: dict[str, dict[str, str]], fr: dict[str, dict[str, str]]
) -> list[str]:
    """Return messages for namespaces and keys that differ between en and fr."""
    messages: list[str] = []
    for ns in sorted(set(en) | set(fr)):
        if ns not in fr:
            messages.append(f"fr.json: missing namespace {ns}")
        elif ns not in en:
            messages.append(f"en.json: extra namespace {ns}")
        else:
            for key in sorted(set(en[ns]) | set(fr[ns])):
                if key not in fr[ns]:
                    messages.append(f"fr.json: missing key {ns}.{key}")
                elif key not in en[ns]:
                    messages.append(f"en.json: extra key {ns}.{key}")
    return messages


@pytest.mark.parametrize("lang", LANGS)
def test_structure(lang: str) -> None:
    """The file is an object of namespace objects."""
    data = load_locale(lang)
    assert isinstance(data, dict)
    bad = [
        ns for ns, value in data.items() if not isinstance(cast(object, value), dict)
    ]
    assert not bad, f"{lang}.json: namespaces that are not objects: {bad}"


@pytest.mark.parametrize("lang", LANGS)
def test_values_are_non_blank_strings(lang: str) -> None:
    """Every translation is a string with a non-whitespace character."""
    bad = [
        f"{lang}.json: {ns}.{key}"
        for ns, entries in load_locale(lang).items()
        for key, value in entries.items()
        if not isinstance(cast(object, value), str) or not value.strip()
    ]
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("lang", LANGS)
def test_required_cli_keys(lang: str) -> None:
    """The cli namespace has every key the CLI looks up."""
    cli = load_locale(lang).get("cli", {})
    missing = [f"{lang}.json: missing key cli.{k}" for k in CLI_KEYS if k not in cli]
    assert not missing, "\n".join(missing)


def test_en_fr_match() -> None:
    """English and French files have identical namespaces and keys."""
    messages = compare_locales(load_locale("en"), load_locale("fr"))
    assert messages == [], "\n".join(messages)


def test_compare_locales_reports_differences() -> None:
    """compare_locales names each missing or extra namespace and key."""
    en: dict[str, dict[str, str]] = {"a": {"k": "x", "only_en": "x"}, "b": {}}
    fr: dict[str, dict[str, str]] = {"a": {"k": "x", "only_fr": "x"}, "c": {}}
    assert compare_locales(en, fr) == [
        "fr.json: missing key a.only_en",
        "en.json: extra key a.only_fr",
        "fr.json: missing namespace b",
        "en.json: extra namespace c",
    ]


@pytest.mark.parametrize("name", sorted(CMD_REGISTRY))
@pytest.mark.parametrize("lang", LANGS)
def test_command_has_description(lang: str, name: str) -> None:
    """Each registered command has a namespace with a description (short and long)."""
    assert "description.short" in load_locale(lang).get(name, {}), (
        f"{lang}.json: missing {name}.description.short"
    )
    assert "description.long" in load_locale(lang).get(name, {}), (
        f"{lang}.json: missing {name}.description.long"
    )


@pytest.mark.parametrize("lang", LANGS)
def test_no_orphan_namespaces(lang: str) -> None:
    """Every namespace other than cli names a registered command."""
    orphans = sorted(set(load_locale(lang)) - {"cli"} - set(CMD_REGISTRY))
    assert not orphans, f"{lang}.json: orphan namespaces {orphans}"
