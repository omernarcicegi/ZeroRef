"""The package imports libclang only in its frontend and never reaches the network."""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "zeroref"
FRONTEND = PACKAGE / "frontend"
LIBCLANG = "clang"
NETWORK_MODULES = frozenset(
    {
        "aiohttp",
        "ftplib",
        "http",
        "httpx",
        "requests",
        "smtplib",
        "socket",
        "ssl",
        "telnetlib",
        "urllib",
        "urllib3",
        "xmlrpc",
    }
)
# Parses URI text, such as the file: URIs of CCS projects, without any network access.
ALLOWED_MODULES = frozenset({"urllib.parse"})


def imported_modules(source: str) -> Iterator[str]:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            yield node.module


def top_level(module: str) -> str:
    return module.split(".", 1)[0]


def libclang_imports_outside(frontend: Path, files: list[Path]) -> list[str]:
    return [
        f"{path.name}: {module}"
        for path in files
        if not path.is_relative_to(frontend)
        for module in imported_modules(path.read_text(encoding="utf-8"))
        if top_level(module) == LIBCLANG
    ]


def network_imports(files: list[Path]) -> list[str]:
    return [
        f"{path.name}: {module}"
        for path in files
        for module in imported_modules(path.read_text(encoding="utf-8"))
        if top_level(module) in NETWORK_MODULES and module not in ALLOWED_MODULES
    ]


def package_files() -> list[Path]:
    return sorted(PACKAGE.rglob("*.py"))


def test_libclang_is_imported_only_by_the_frontend() -> None:
    assert libclang_imports_outside(FRONTEND, package_files()) == []


def test_the_tool_never_imports_network_modules() -> None:
    assert network_imports(package_files()) == []


@pytest.mark.parametrize(
    "source",
    ["from clang.cindex import Cursor\n", "import clang\n", "def f():\n    import clang.cindex\n"],
)
def test_a_libclang_import_outside_the_frontend_is_caught(tmp_path: Path, source: str) -> None:
    module = tmp_path / "analysis.py"
    module.write_text(source, encoding="utf-8")

    assert libclang_imports_outside(tmp_path / "frontend", [module]) != []


def test_uri_parsing_is_not_network_access(tmp_path: Path) -> None:
    module = tmp_path / "ccs.py"
    module.write_text("from urllib.parse import urlsplit\n", encoding="utf-8")

    assert network_imports([module]) == []


@pytest.mark.parametrize(
    "source",
    [
        "import urllib.request\n",
        "from urllib import request\n",
        "from http import client\n",
        "import socket as raw\n",
    ],
)
def test_a_network_import_is_caught(tmp_path: Path, source: str) -> None:
    module = tmp_path / "report.py"
    module.write_text(source, encoding="utf-8")

    assert network_imports([module]) != []
