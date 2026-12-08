# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Property tests of the external report parsers and report formatting."""

import json
from typing import Literal, NotRequired, TypedDict

from hypothesis import given, settings
from hypothesis import strategies as st

from edition_tools.lib.external_validators import (
    ExternalMessage,
    format_report,
    parse_ace,
    parse_epubcheck,
    parse_vnu,
)

_TEXT = st.text(
    alphabet=st.characters(blacklist_categories=("Cc", "Cs", "Zl", "Zp")),
    max_size=20,
)
_PATH = st.text(alphabet="abc/-.", min_size=1, max_size=8)
_LINE = st.integers(min_value=1, max_value=500)


class Location(TypedDict):
    """Location in an epubcheck report."""

    path: str
    line: int


class EpubcheckMessage(TypedDict):
    """Generated epubcheck message."""

    severity: str
    message: str
    locations: list[Location]


class VnuMessage(TypedDict):
    """Generated Nu HTML Checker message."""

    type: str
    message: str
    url: str
    firstLine: int
    subType: NotRequired[str]
    lastLine: NotRequired[int]


AceResult = TypedDict("AceResult", {"earl:outcome": str, "dct:description": str})
AceTest = TypedDict("AceTest", {"earl:impact": str})
AceItem = TypedDict("AceItem", {"earl:result": AceResult, "earl:test": AceTest})
AceSubject = TypedDict(
    "AceSubject", {"earl:testSubject": dict[str, str], "assertions": list[AceItem]}
)

_EPUBCHECK_SEVERITIES = ["FATAL", "ERROR", "WARNING", "INFO", "USAGE", "SUPPRESSED"]
_EPUBCHECK_MAP: dict[str, Literal["error", "warning"]] = {
    "FATAL": "error",
    "ERROR": "error",
    "WARNING": "warning",
}


def _roundtrip(report: object) -> object:
    """Return ``report`` as it would come out of a JSON file."""
    return json.loads(json.dumps(report))


# Feature: lint-and-build-commands, Property 15: epubcheck report parsing
@settings(max_examples=100)
@given(
    st.lists(
        st.fixed_dictionaries(
            {
                "severity": st.sampled_from(_EPUBCHECK_SEVERITIES),
                "message": _TEXT,
                "locations": st.lists(
                    st.fixed_dictionaries({"path": _PATH, "line": _LINE}), max_size=3
                ),
            }
        ),
        max_size=6,
    )
)
def test_parse_epubcheck(messages: list[EpubcheckMessage]) -> None:
    """One message per (message, location); none for other severities."""
    expected: list[ExternalMessage] = []
    for item in messages:
        severity = _EPUBCHECK_MAP.get(item["severity"])
        if severity is None:
            continue
        if not item["locations"]:
            expected.append(
                ExternalMessage("epubcheck", severity, None, None, item["message"])
            )
        expected.extend(
            ExternalMessage(
                "epubcheck", severity, loc["path"], loc["line"], item["message"]
            )
            for loc in item["locations"]
        )
    assert parse_epubcheck(_roundtrip({"messages": messages})) == expected


_VNU_MESSAGE = st.fixed_dictionaries(
    {
        "type": st.sampled_from(["error", "info", "non-document-error"]),
        "message": _TEXT,
        "url": _PATH,
        "firstLine": _LINE,
    },
    optional={
        "subType": st.sampled_from(["warning", "fatal", "other"]),
        "lastLine": _LINE,
    },
)


# Feature: lint-and-build-commands, Property 16: vnu report parsing
@settings(max_examples=100)
@given(st.lists(_VNU_MESSAGE, max_size=8))
def test_parse_vnu(messages: list[VnuMessage]) -> None:
    """Severity mapping and lastLine-else-firstLine selection."""
    expected: list[ExternalMessage] = []
    for item in messages:
        if item["type"] == "error":
            severity = "error"
        elif item["type"] == "info" and item.get("subType") == "warning":
            severity = "warning"
        else:
            continue
        line = item.get("lastLine", item["firstLine"])
        expected.append(
            ExternalMessage("vnu", severity, item["url"], line, item["message"])
        )
    got = parse_vnu(_roundtrip({"messages": messages}))
    assert [(m.severity, m.line, m.text) for m in got] == [
        (m.severity, m.line, m.text) for m in expected
    ]
    assert [m.tool for m in got] == ["vnu"] * len(expected)


_ACE_ITEM = st.fixed_dictionaries(
    {
        "earl:result": st.fixed_dictionaries(
            {
                "earl:outcome": st.sampled_from(["fail", "pass", "cantTell"]),
                "dct:description": _TEXT,
            }
        ),
        "earl:test": st.fixed_dictionaries(
            {
                "earl:impact": st.sampled_from(
                    ["critical", "serious", "moderate", "minor"]
                )
            }
        ),
    }
)
_ACE_SUBJECT_URL: st.SearchStrategy[dict[str, str]] = st.fixed_dictionaries(
    {"url": _PATH}
)
_ACE_SUBJECT = st.fixed_dictionaries(
    {
        "earl:testSubject": _ACE_SUBJECT_URL,
        "assertions": st.lists(_ACE_ITEM, max_size=4),
    }
)


# Feature: lint-and-build-commands, Property 17: ace report parsing
@settings(max_examples=100)
@given(st.lists(_ACE_SUBJECT, max_size=4))
def test_parse_ace(subjects: list[AceSubject]) -> None:
    """One message per failing assertion; impact picks the severity."""
    expected: list[ExternalMessage] = []
    for subject in subjects:
        for item in subject["assertions"]:
            if item["earl:result"]["earl:outcome"] != "fail":
                continue
            impact = item["earl:test"]["earl:impact"]
            expected.append(
                ExternalMessage(
                    "ace",
                    "warning" if impact in ("moderate", "minor") else "error",
                    subject["earl:testSubject"]["url"],
                    None,
                    item["earl:result"]["dct:description"],
                )
            )
    assert parse_ace(_roundtrip({"assertions": subjects})) == expected


_ANY_MESSAGE = st.builds(
    ExternalMessage,
    tool=st.sampled_from(["epubcheck", "vnu", "ace"]),
    severity=st.sampled_from(["error", "warning"]),
    path=st.none() | _PATH,
    line=st.none() | _LINE,
    text=_TEXT,
)


# Feature: lint-and-build-commands, Property 15: report written twice is identical
@settings(max_examples=100)
@given(st.lists(_ANY_MESSAGE, max_size=8))
def test_format_report_is_deterministic(messages: list[ExternalMessage]) -> None:
    """The External_Report written twice is byte-for-byte equal."""
    first = format_report(messages).encode("utf-8")
    assert first == format_report(messages).encode("utf-8")
