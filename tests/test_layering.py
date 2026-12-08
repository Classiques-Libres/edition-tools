# Copyright (C) 2026 Classiques Libres.
# This file is part of the Classiques Libres Toolbox project.
# (https://github.com/Classiques-Libres/tools).
# SPDX-License-Identifier: GPL-3.0-only
"""Bug condition checks of code-quality-refactor (Property 1, Properties 2 and 4).

Static AST scan of ``src/edition_tools`` for the C1 defect sites, plus
two targeted runtime checks: language rules come from the typography registry,
and ``epub:type`` is split on XML whitespace only. These tests fail on the code
before the refactoring and pass once it is done.

**Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.6, 1.7, 1.8, 1.9, 1.10, 1.11,
1.12, 1.14, 1.15, 1.16, 1.17, 1.20**
"""

import ast
import types
from argparse import ArgumentParser
from collections.abc import Callable
from functools import cache
from pathlib import Path

import pytest
from lxml import etree

import edition_tools
from edition_tools import cli
from edition_tools.commands.clef_command import (
    CMD_REGISTRY,
    ClefCommand,
    register_command,
)
from edition_tools.lib.title_generator import deduce_title
from edition_tools.lib.typography import registry

PACKAGE = Path(edition_tools.__file__).resolve().parent
NAMESPACES = (
    "http://www.w3.org/1999/xhtml",
    "http://www.idpf.org/2007/ops",
    "http://www.w3.org/XML/1998/namespace",
    "http://www.idpf.org/2007/opf",
    "http://purl.org/dc/elements/1.1/",
)
XML_WS_FORMS = ("[ \t\r\n]+", r"[ \t\r\n]+")
FILE_HELPERS = {"discover", "Discovery", "read_text", "replace_file"}


@cache
def _modules() -> dict[str, ast.Module]:
    """Parse every package module once, keyed by its POSIX path in the package."""
    return {
        path.relative_to(PACKAGE).as_posix(): ast.parse(
            path.read_text(encoding="utf-8")
        )
        for path in sorted(PACKAGE.rglob("*.py"))
    }


def _docstrings(tree: ast.Module) -> set[int]:
    """Return the ids of the docstring constants of a module tree."""
    ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
            ):
                ids.add(id(body[0].value))
    return ids


def _sys_exit_in_lib() -> list[str]:
    """List ``sys.exit`` calls under ``lib/``."""
    return [
        f"{name}:{node.lineno}: sys.exit"
        for name, tree in _modules().items()
        if name.startswith("lib/")
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and ast.unparse(node.func) in {"sys.exit", "exit"}
    ]


def _command_imports_in_lib() -> list[str]:
    """List library imports that depend on the command layer."""
    found: list[str] = []
    for name, tree in _modules().items():
        if not name.startswith("lib/"):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                modules = [node.module or ""]
            elif isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            else:
                continue
            found.extend(
                f"{name}:{node.lineno}: {module}"
                for module in modules
                if module == "edition_tools.commands"
                or module.startswith("edition_tools.commands.")
            )
    return found


def _private_imports() -> list[str]:
    """List imports of a ``_``-prefixed name from another package module."""
    found: list[str] = []
    for name, tree in _modules().items():
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            module = node.module or ""
            if node.level == 0 and not module.startswith("edition_tools"):
                continue
            found.extend(
                f"{name}:{node.lineno}: from {module} import {alias.name}"
                for alias in node.names
                if alias.name.startswith("_") and not alias.name.startswith("__")
            )
    return found


def _namespace_literals() -> list[str]:
    """List namespace URI and XML-whitespace literals outside ``lib/xhtml.py``."""
    found: list[str] = []
    for name, tree in _modules().items():
        if name == "lib/xhtml.py":
            continue
        docs = _docstrings(tree)
        for node in ast.walk(tree):
            if (
                not isinstance(node, ast.Constant)
                or not isinstance(node.value, str)
                or id(node) in docs
            ):
                continue
            hits = [uri for uri in NAMESPACES if uri in node.value]
            hits += [repr(w) for w in XML_WS_FORMS if w in node.value]
            found.extend(f"{name}:{node.lineno}: {hit}" for hit in hits)
    return found


def _top_level_defs(
    tree: ast.Module,
) -> list[ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef]:
    """Return the top-level function and class definitions of a module."""
    return [
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
    ]


def _write_routines() -> list[str]:
    """List ``write_changed`` definitions other than batch and the opf adapter."""
    found: list[str] = []
    for name, tree in _modules().items():
        for node in ast.walk(tree):
            if not (isinstance(node, ast.FunctionDef) and node.name == "write_changed"):
                continue
            if name == "lib/batch.py":
                continue
            calls = {
                ast.unparse(c.func) for c in ast.walk(node) if isinstance(c, ast.Call)
            }
            if name == "lib/opf_project.py" and "batch.write_changed" in calls:
                continue
            found.append(f"{name}:{node.lineno}: def write_changed")
    return found


def _block_classes() -> list[str]:
    """List ``_Block`` class definitions."""
    return [
        f"{name}:{node.lineno}: class _Block"
        for name, tree in _modules().items()
        for node in ast.walk(tree)
        if isinstance(node, ast.ClassDef) and node.name == "_Block"
    ]


def _walkers() -> list[str]:
    """Report unless exactly one ``walk_blocks`` function is defined."""
    defs = [
        f"{name}:{node.lineno}"
        for name, tree in _modules().items()
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "walk_blocks"
    ]
    return [] if len(defs) == 1 else [f"{len(defs)} walk_blocks definitions: {defs}"]


def _is_empty(function: ast.FunctionDef) -> bool:
    """Tell whether a function body holds only a docstring, ``pass`` or ``...``."""
    return all(
        isinstance(stmt, ast.Pass)
        or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
        for stmt in function.body
    )


def _command_boilerplate() -> list[str]:
    """List empty ``__init__`` methods and ``self: ClefCommand`` annotations."""
    found: list[str] = []
    for name, tree in _modules().items():
        if not name.startswith("commands/"):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            if node.name == "__init__" and _is_empty(node):
                found.append(f"{name}:{node.lineno}: empty __init__")
            args = node.args.posonlyargs + node.args.args
            if (
                args
                and args[0].arg == "self"
                and args[0].annotation is not None
                and ast.unparse(args[0].annotation) == "ClefCommand"
            ):
                found.append(f"{name}:{node.lineno}: self: ClefCommand in {node.name}")
    return found


def _file_helpers() -> list[str]:
    """List file I/O helpers defined anywhere but ``lib/files.py``, or missing."""
    found: list[str] = []
    defined: set[str] = set()
    for name, tree in _modules().items():
        for node in _top_level_defs(tree):
            if node.name not in FILE_HELPERS:
                continue
            if name == "lib/files.py":
                defined.add(node.name)
            else:
                found.append(f"{name}:{node.lineno}: {node.name}")
    found += [f"lib/files.py: {h} missing" for h in sorted(FILE_HELPERS - defined)]
    return found


def _registry_annotation() -> list[str]:
    """Report unless ``CMD_REGISTRY`` is annotated ``dict[str, type[ClefCommand]]``."""
    tree = _modules()["commands/clef_command.py"]
    for node in tree.body:
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "CMD_REGISTRY"
        ):
            annotation = ast.unparse(node.annotation)
            if annotation == "dict[str, type[ClefCommand]]":
                return []
            return [
                f"commands/clef_command.py:{node.lineno}: CMD_REGISTRY: {annotation}"
            ]
    return ["commands/clef_command.py: CMD_REGISTRY not annotated"]


def _parser_defaults() -> list[str]:
    """List ``set_defaults(<cmd>_parser=...)`` calls other than ``command_parser``."""
    return [
        f"{name}:{node.lineno}: set_defaults({kw.arg}=...)"
        for name, tree in _modules().items()
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "set_defaults"
        for kw in node.keywords
        if kw.arg and kw.arg.endswith("_parser") and kw.arg != "command_parser"
    ]


SCANS: dict[str, Callable[[], list[str]]] = {
    "no sys.exit under lib/ (1.2)": _sys_exit_in_lib,
    "no command imports under lib/": _command_imports_in_lib,
    "no private cross-module import (1.6)": _private_imports,
    "namespaces and XML_WS only in lib/xhtml.py (1.7)": _namespace_literals,
    "one write routine (1.1)": _write_routines,
    "no _Block (1.9)": _block_classes,
    "exactly one walk_blocks (1.10)": _walkers,
    "no empty __init__ or self: ClefCommand (1.16)": _command_boilerplate,
    "file helpers only in lib/files.py (1.20)": _file_helpers,
    "CMD_REGISTRY typed with classes (1.14)": _registry_annotation,
    "no set_defaults(<cmd>_parser=...) (1.17)": _parser_defaults,
}


# Feature: code-quality-refactor, Property 1: Layering and duplication removed
@pytest.mark.parametrize("scan", list(SCANS), ids=list(SCANS))
def test_layering_scan(scan: str) -> None:
    """Each static scan of the package finds no defect site."""
    violations = SCANS[scan]()
    assert violations == [], "\n".join(violations)


# Feature: code-quality-refactor, Property 1: Layering and duplication removed
def test_build_parser_instantiates_each_command_once() -> None:
    """``cli.build_parser`` creates one instance per registry entry (1.15)."""
    created: list[ClefCommand] = []

    @register_command("zz-counting")
    class Counting(ClefCommand):
        """Command counting its instantiations."""

        def __init__(self) -> None:
            """Record the instantiation."""
            created.append(self)

        def build_parser(self, parser: ArgumentParser) -> ArgumentParser:
            """Return the parser unchanged."""
            return parser

        def get_description(self, short: bool = True) -> str:
            """Return a fixed description."""
            return "Counting command."

        def main(self, args: object) -> None:
            """Do nothing."""

    assert CMD_REGISTRY["zz-counting"] is Counting
    cli.build_parser()
    assert len(created) == 1


_HGROUP = (
    '<html xmlns="http://www.w3.org/1999/xhtml"'
    ' xmlns:epub="http://www.idpf.org/2007/ops"><body>'
    '<section epub:type="part"><hgroup><h2>A</h2><p>B</p></hgroup></section>'
    "</body></html>"
)


# Feature: code-quality-refactor, Property 2: Language rules come from the
# typography registry
def test_subtitle_separator_from_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    """A typography module registered under ``xx`` sets the subtitle separator."""

    def typogrify(*_args: object, **_kwargs: object) -> bool:
        return False

    fake = types.SimpleNamespace(
        SUBTITLE_SEPARATOR=" \u2014 ",
        TITLE_CASE=False,
        typogrify=typogrify,
    )
    monkeypatch.setitem(registry._REGISTRY, "xx", fake)  # pyright: ignore[reportPrivateUsage]
    root = etree.fromstring(_HGROUP)
    assert deduce_title(root, {}, "xx") == "A \u2014 B"


# Feature: code-quality-refactor, Property 4: epub:type split on XML whitespace
def test_epub_type_nbsp_is_one_token() -> None:
    """An ``epub:type`` holding an NBSP is one token for build-title (1.8)."""
    root = etree.fromstring(
        '<html xmlns="http://www.w3.org/1999/xhtml"'
        ' xmlns:epub="http://www.idpf.org/2007/ops"><body>'
        '<section epub:type="a\u00a0b"><p>x</p></section></body></html>'
    )
    assert deduce_title(root, {}, "fr") == "A\u00a0b"
