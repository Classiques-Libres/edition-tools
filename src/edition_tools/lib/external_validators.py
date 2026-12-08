# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""External validators: epubcheck, the Nu Html Checker (vnu) and Ace.

Adapted from the Standard Ebooks tools ``se build --check``
(``se/se_epub_build.py``). Each tool is run through the Command_Runner on a
built Epub_File and its JSON report is turned into ``ExternalMessage`` values.
A tool that cannot run to completion never raises: it becomes one ``error``
message, so a failing tool is never reported as clean.
"""

import json
import logging
import os
import posixpath
import re
import shutil
import subprocess
import tempfile
import zipfile
from argparse import Namespace
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import unquote, urlsplit

from edition_tools.i18n import I18n
from edition_tools.lib.command_runner import CommandRunner
from edition_tools.lib.errors import BuildError, ReportedError
from edition_tools.lib.xhtml import XML_WS

_logger = logging.getLogger(__name__)
t = I18n("build", None)
_ = t.gettranslation

TOOLS: tuple[str, ...] = ("epubcheck", "vnu", "ace")
"""Tool_Names, in the fixed run order."""

TOOL_VARIABLES = {"epubcheck": "EPUBCHECK", "vnu": "VNU", "ace": "ACE"}
"""Tool_Variable of each tool."""

INSTALL_HINTS = {
    "epubcheck": "https://www.w3.org/publishing/epubcheck/",
    "vnu": "https://validator.github.io/validator/",
    "ace": "npm install -g @daisy/ace",
}
"""Installation hint of each tool."""

VNU_BATCH_SIZE = 100
"""Maximum number of files given to one ``vnu`` invocation."""

_SEVERITY_LABELS = {"error": "[Error]", "warning": "[Warning]"}
_EPUBCHECK_SEVERITIES: dict[str, Literal["error", "warning"]] = {
    "FATAL": "error",
    "ERROR": "error",
    "WARNING": "warning",
}
_DRIVE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True)
class ExternalMessage:
    """One finding of an External_Validator."""

    tool: Literal["epubcheck", "vnu", "ace"]
    severity: Literal["error", "warning"]
    path: str | None = None
    line: int | None = None
    text: str = ""


def selected(args: Namespace) -> tuple[str, ...]:
    """Return the Selected_Validators in the fixed order.

    Args:
        args: Parsed options with ``epubcheck``, ``nu``, ``ace`` and
            ``check_external`` flags.

    Returns:
        The chosen Tool_Names, ordered epubcheck, vnu, ace.
    """
    everything = bool(getattr(args, "check_external", False))
    flags = {
        "epubcheck": getattr(args, "epubcheck", False),
        "vnu": getattr(args, "nu", False),
        "ace": getattr(args, "ace", False),
    }
    return tuple(tool for tool in TOOLS if everything or flags[tool])


def resolve(tool: str, *, env: Mapping[str, str], ns: str = "build") -> Path:
    """Find the Tool_Executable of one tool.

    Args:
        tool: A Tool_Name.
        env: The environment (Tool_Variable and ``PATH``).
        ns: Locale namespace for messages.

    Returns:
        The path of the executable.

    Raises:
        BuildError: The Tool_Variable names a file that is not an executable
            (no fallback to ``PATH``), or the tool is found nowhere.
    """
    variable = TOOL_VARIABLES[tool]
    value = env.get(variable, "")
    if value:
        path = Path(value)
        if path.is_file() and os.access(path, os.X_OK):
            return path
        raise BuildError(
            _("error.tool-variable-invalid", ns).format(variable=variable, value=value)
        )
    found = shutil.which(tool, path=env.get("PATH", ""))
    if found is None:
        raise BuildError(
            _("error.tool-missing", ns).format(
                tool=tool, variable=variable, hint=INSTALL_HINTS[tool]
            )
        )
    return Path(found)


def resolve_all(
    tools: Iterable[str], *, env: Mapping[str, str] | None = None, ns: str = "build"
) -> dict[str, Path]:
    """Resolve every Selected_Validator, logging each failure.

    Args:
        tools: The Tool_Names to resolve.
        env: The environment (default: ``os.environ``).
        ns: Locale namespace for messages.

    Returns:
        The executable of each tool.

    Raises:
        ReportedError: At least one tool failed; every failure was logged.
    """
    env = os.environ if env is None else env
    found: dict[str, Path] = {}
    failures: list[str] = []
    for tool in tools:
        try:
            found[tool] = resolve(tool, env=env, ns=ns)
        except BuildError as error:
            _logger.error(str(error))
            failures.append(str(error))
    if failures:
        raise ReportedError(failures[0])
    return found


def _line(value: object) -> int | None:
    """Return ``value`` when it is a line number of at least 1."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return None


def _str(value: object) -> str:
    """Return ``value`` when it is a string, else an empty string."""
    return value if isinstance(value, str) else ""


def _items(report: object, key: str) -> list[dict[str, object]]:
    """Return the dict items of ``report[key]``.

    Raises:
        ValueError: The report is not an object holding a list at ``key``.
    """
    data = cast(dict[str, object], report) if isinstance(report, dict) else {}
    items = data.get(key)
    if not isinstance(items, list):
        raise ValueError(f"no {key!r} array")  # noqa: TRY004
    return [
        cast(dict[str, object], item)
        for item in cast(list[object], items)
        if isinstance(item, dict)
    ]


def parse_epubcheck(report: object) -> list[ExternalMessage]:
    """Turn an epubcheck JSON report into messages (Requirement 19.1).

    Args:
        report: The parsed JSON value.

    Returns:
        One message per message and location; FATAL and ERROR are errors,
        WARNING a warning, any other severity is dropped.

    Raises:
        ValueError: The report has no ``messages`` array.
    """
    result: list[ExternalMessage] = []
    for item in _items(report, "messages"):
        severity = _EPUBCHECK_SEVERITIES.get(_str(item.get("severity")))
        if severity is None:
            continue
        text = _str(item.get("message"))
        locations = [
            cast(dict[str, object], location)
            for location in cast(Iterable[object], item.get("locations") or [])
            if isinstance(location, dict)
        ]
        if not locations:
            result.append(ExternalMessage("epubcheck", severity, None, None, text))
        for location in locations:
            path = location.get("path")
            result.append(
                ExternalMessage(
                    "epubcheck",
                    severity,
                    path if isinstance(path, str) else None,
                    _line(location.get("line")),
                    text,
                )
            )
    return result


def _vnu_path(url: object, root: Path | None) -> str | None:
    """Convert a vnu ``file:`` URL to a path relative to ``root``."""
    if not isinstance(url, str) or not url:
        return None
    parts = urlsplit(url)
    path = unquote(parts.path) if parts.scheme == "file" else unquote(url)
    if root is not None:
        prefix = root.as_posix().strip("/") + "/"
        stripped = path.lstrip("/")
        if stripped.startswith(prefix):
            return stripped[len(prefix) :]
    return path


def parse_vnu(report: object, *, root: Path | None = None) -> list[ExternalMessage]:
    """Turn a vnu JSON report into messages (Requirement 19.2).

    Args:
        report: The parsed JSON value.
        root: The Validation_Directory the files were extracted to; ``file:``
            URLs are made relative to it.

    Returns:
        One message per ``error`` and per ``info``/``warning`` element.

    Raises:
        ValueError: The report has no ``messages`` array.
    """
    result: list[ExternalMessage] = []
    for item in _items(report, "messages"):
        kind = item.get("type")
        if kind == "error":
            severity = "error"
        elif kind == "info" and item.get("subType") == "warning":
            severity = "warning"
        else:
            continue
        last = _line(item.get("lastLine"))
        result.append(
            ExternalMessage(
                "vnu",
                severity,
                _vnu_path(item.get("url"), root),
                last if last is not None else _line(item.get("firstLine")),
                _str(item.get("message")),
            )
        )
    return result


def parse_ace(report: object) -> list[ExternalMessage]:
    """Turn an Ace JSON report into messages (Requirement 19.3).

    Args:
        report: The parsed JSON value.

    Returns:
        One message per failing assertion.

    Raises:
        ValueError: The report has no ``assertions`` array.
    """
    result: list[ExternalMessage] = []
    for subject in _items(report, "assertions"):
        target = cast(dict[str, object], subject.get("earl:testSubject") or {})
        url = target.get("url")
        nested = subject.get("assertions")
        for value in cast(list[object], nested) if isinstance(nested, list) else []:
            if not isinstance(value, dict):
                continue
            item = cast(dict[str, object], value)
            outcome: object = item.get("earl:result") or {}
            test: object = item.get("earl:test") or {}
            if not isinstance(outcome, dict):
                continue
            outcome = cast(dict[str, object], outcome)
            if outcome.get("earl:outcome") != "fail":
                continue
            test = cast(dict[str, object], test) if isinstance(test, dict) else {}
            text = _str(outcome.get("dct:description")) or _str(test.get("dct:title"))
            pointer = outcome.get("earl:pointer")
            selector = (
                _str(cast(dict[str, object], pointer).get("css:selector"))
                if isinstance(pointer, dict)
                else ""
            )
            if selector:
                text = f"{text} ({selector})"
            impact = test.get("earl:impact")
            result.append(
                ExternalMessage(
                    "ace",
                    "warning" if impact in ("moderate", "minor") else "error",
                    url if isinstance(url, str) else None,
                    None,
                    text,
                )
            )
    return result


def _failure(tool: str, text: str) -> list[ExternalMessage]:
    """Return the single ``error`` message of a tool that did not complete."""
    return [ExternalMessage(tool, "error", None, None, text)]  # type: ignore[arg-type]


def _start(
    runner: CommandRunner,
    tool: str,
    args: Sequence[str],
    epub: Path,
    timeout: float,
    ns: str,
) -> subprocess.CompletedProcess[str] | list[ExternalMessage]:
    """Run ``args``; return the process, or the failure message list."""
    try:
        return runner.run(args, timeout=timeout)
    except subprocess.TimeoutExpired:
        return _failure(
            tool,
            _("error.external-timeout", ns).format(
                tool=tool, path=epub, timeout=timeout
            ),
        )
    except OSError as error:
        return _failure(
            tool,
            _("error.external-start", ns).format(
                tool=tool, reason=error.strerror or str(error)
            ),
        )


def _bad_status(
    tool: str,
    process: subprocess.CompletedProcess[str],
    expected: tuple[int, ...],
    ns: str,
) -> list[ExternalMessage] | None:
    """Return the failure for an unexpected exit status, else ``None``."""
    if process.returncode in expected:
        return None
    lines = (process.stderr or "").splitlines()[:5]
    return _failure(
        tool,
        _("error.external-status", ns).format(
            tool=tool, status=process.returncode, stderr="\n".join(lines)
        ),
    )


def _report_failure(tool: str, reason: object, ns: str) -> list[ExternalMessage]:
    """Return the failure for a missing or unparsable report."""
    return _failure(
        tool, _("error.external-report", ns).format(tool=tool, reason=reason)
    )


def _read_json(path: Path) -> Any:
    """Read a JSON file.

    Raises:
        OSError: The file cannot be read.
        ValueError: The content is not JSON.
    """
    return json.loads(path.read_text(encoding="utf-8"))


def _check_exit_one(
    tool: str,
    process: subprocess.CompletedProcess[str],
    messages: list[ExternalMessage],
    ns: str,
) -> list[ExternalMessage]:
    """Add the Requirement 19.6 message when exit 1 hid no error."""
    if process.returncode == 1 and not any(m.severity == "error" for m in messages):
        return [
            *messages,
            *_failure(tool, _("error.external-no-error", ns).format(tool=tool)),
        ]
    return messages


def run_epubcheck(
    runner: CommandRunner,
    executable: Path,
    epub: Path,
    *,
    timeout: float,
    workdir: Path,
    ns: str = "build",
) -> list[ExternalMessage]:
    """Run epubcheck on ``epub`` (Requirement 18.4).

    Args:
        runner: The Command_Runner.
        executable: The Tool_Executable.
        epub: The Epub_File.
        timeout: Timeout in seconds.
        workdir: The Validation_Directory.
        ns: Locale namespace for messages.

    Returns:
        The messages; one ``error`` message when the tool did not complete.
    """
    report = workdir / "epubcheck.json"
    outcome = _start(
        runner,
        "epubcheck",
        [str(executable), "--json", str(report), str(epub)],
        epub,
        timeout,
        ns,
    )
    if isinstance(outcome, list):
        return outcome
    if (failure := _bad_status("epubcheck", outcome, (0, 1), ns)) is not None:
        return failure
    try:
        messages = parse_epubcheck(_read_json(report))
    except (OSError, ValueError) as error:
        return _report_failure("epubcheck", error, ns)
    return _check_exit_one("epubcheck", outcome, messages, ns)


def _normalized_entry(name: str) -> str | None:
    """Return the safe relative form of an entry name, or ``None`` if unsafe."""
    name = name.replace("\\", "/")
    if name.startswith("/") or _DRIVE.match(name):
        return None
    normal = posixpath.normpath(name)
    if normal == ".." or normal.startswith("../"):
        return None
    return normal


def extract_archive(epub: Path, destination: Path, *, ns: str = "build") -> list[str]:
    """Extract ``epub`` into ``destination`` after checking every entry name.

    Args:
        epub: The Epub_File.
        destination: An existing directory; nothing is written outside it.
        ns: Locale namespace for messages.

    Returns:
        The Archive_Paths of the extracted files, in ascending order.

    Raises:
        BuildError: An entry name is absolute or has a ``..`` component (nothing
            is extracted), or the archive cannot be read.
    """
    try:
        with zipfile.ZipFile(epub) as archive:
            entries: list[tuple[zipfile.ZipInfo, str]] = []
            for info in archive.infolist():
                normal = _normalized_entry(info.filename)
                if normal is None:
                    raise BuildError(
                        _("error.external-unsafe-entry", ns).format(name=info.filename)
                    )
                entries.append((info, normal))
            files: list[str] = []
            for info, normal in entries:
                if normal == ".":
                    continue
                target = destination / normal
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as source, target.open("wb") as sink:
                    shutil.copyfileobj(source, sink)
                files.append(normal)
    except (zipfile.BadZipFile, OSError) as error:
        raise BuildError(str(error)) from error
    return sorted(files)


def _first_json(*texts: str) -> Any:
    """Return the first text that parses as JSON.

    Raises:
        ValueError: None of the texts is a JSON document.
    """
    for text in texts:
        try:
            return json.loads(text)
        except ValueError:
            continue
    raise ValueError("no JSON document")


def run_vnu(
    runner: CommandRunner,
    executable: Path,
    epub: Path,
    *,
    timeout: float,
    workdir: Path,
    ns: str = "build",
) -> list[ExternalMessage]:
    """Run the Nu Html Checker on the files of ``epub`` (Requirement 18.5).

    Args:
        runner: The Command_Runner.
        executable: The Tool_Executable.
        epub: The Epub_File.
        timeout: Timeout in seconds.
        workdir: The Validation_Directory the archive is extracted into.
        ns: Locale namespace for messages.

    Returns:
        The messages; one ``error`` message when the tool did not complete.
    """
    root = workdir / "extracted"
    root.mkdir(parents=True, exist_ok=True)
    try:
        files = extract_archive(epub, root, ns=ns)
    except BuildError as error:
        return _failure(
            "vnu",
            _("error.external-extract", ns).format(tool="vnu", path=epub, reason=error),
        )
    files = [name for name in files if name.endswith((".xhtml", ".svg"))]
    result: list[ExternalMessage] = []
    for start in range(0, len(files), VNU_BATCH_SIZE):
        batch = [str(root / name) for name in files[start : start + VNU_BATCH_SIZE]]
        outcome = _start(
            runner,
            "vnu",
            [str(executable), "--format", "json", "--also-check-svg", *batch],
            epub,
            timeout,
            ns,
        )
        if isinstance(outcome, list):
            return [*result, *outcome]
        if (failure := _bad_status("vnu", outcome, (0, 1), ns)) is not None:
            return [*result, *failure]
        try:
            messages = parse_vnu(
                _first_json(outcome.stderr or "", outcome.stdout or ""), root=root
            )
        except ValueError as error:
            return [*result, *_report_failure("vnu", error, ns)]
        result.extend(_check_exit_one("vnu", outcome, messages, ns))
    return result


def run_ace(
    runner: CommandRunner,
    executable: Path,
    epub: Path,
    *,
    timeout: float,
    workdir: Path,
    language: str = "en",
    ns: str = "build",
) -> list[ExternalMessage]:
    """Run Ace on ``epub`` (Requirement 18.7).

    Args:
        runner: The Command_Runner.
        executable: The Tool_Executable.
        epub: The Epub_File.
        timeout: Timeout in seconds.
        workdir: The Validation_Directory.
        language: ``fr`` or ``en``, the language of Ace's own texts.
        ns: Locale namespace for messages.

    Returns:
        The messages; one ``error`` message when the tool did not complete.
    """
    outdir = workdir / "ace"
    outcome = _start(
        runner,
        "ace",
        [
            str(executable),
            "--outdir",
            str(outdir),
            "--force",
            "--silent",
            "--lang",
            language,
            str(epub),
        ],
        epub,
        timeout,
        ns,
    )
    if isinstance(outcome, list):
        return outcome
    if (failure := _bad_status("ace", outcome, (0,), ns)) is not None:
        return failure
    try:
        return parse_ace(_read_json(outdir / "report.json"))
    except (OSError, ValueError) as error:
        return _report_failure("ace", error, ns)


def _order_key(message: ExternalMessage) -> tuple[int, bool, str, bool, int, str]:
    """Return the Requirement 19.7 order key (tool, path, line, text)."""
    return (
        TOOLS.index(message.tool),
        message.path is not None,
        message.path or "",
        message.line is not None,
        message.line or 0,
        message.text,
    )


def run_selected(
    tools: Sequence[str],
    executables: Mapping[str, Path],
    epub: Path,
    *,
    runner: CommandRunner,
    timeout: float,
    ns: str = "build",
    language: str = "en",
) -> list[ExternalMessage]:
    """Run every Selected_Validator on one Epub_File, in order.

    Each run gets its own Validation_Directory, deleted afterwards whatever the
    outcome.

    Args:
        tools: The Tool_Names to run.
        executables: The Tool_Executable of each tool.
        epub: The Epub_File.
        runner: The Command_Runner.
        timeout: Timeout in seconds of one run.
        ns: Locale namespace for messages.
        language: ``fr`` or ``en``, passed to Ace.

    Returns:
        All messages, ordered per Requirement 19.7.
    """
    result: list[ExternalMessage] = []
    for tool in sorted(set(tools), key=TOOLS.index):
        _logger.debug(_("debug.external", ns).format(tool=tool, path=epub))
        workdir = Path(tempfile.mkdtemp(prefix=f"clt-{tool}-"))
        try:
            if tool == "epubcheck":
                found = run_epubcheck(
                    runner,
                    executables[tool],
                    epub,
                    timeout=timeout,
                    workdir=workdir,
                    ns=ns,
                )
            elif tool == "vnu":
                found = run_vnu(
                    runner,
                    executables[tool],
                    epub,
                    timeout=timeout,
                    workdir=workdir,
                    ns=ns,
                )
            else:
                found = run_ace(
                    runner,
                    executables[tool],
                    epub,
                    language=language,
                    timeout=timeout,
                    workdir=workdir,
                    ns=ns,
                )
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        result.extend(found)
    return sorted(result, key=_order_key)


def format_report(messages: Iterable[ExternalMessage]) -> str:
    """Render the External_Report of one Target_Directory (Requirement 19.4).

    Args:
        messages: The messages, in any order.

    Returns:
        One line per message, ordered per Requirement 19.7, joined by newlines,
        without a trailing newline; empty when there is no message.
    """
    lines: list[str] = []
    for message in sorted(messages, key=_order_key):
        parts = [message.tool, _SEVERITY_LABELS[message.severity]]
        if message.path is not None:
            where = message.path
            if message.line is not None:
                where = f"{where}:{message.line}"
            parts.append(where)
        parts.append(XML_WS.sub(" ", message.text))
        lines.append(" ".join(parts))
    return "\n".join(lines)
