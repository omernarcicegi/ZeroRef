"""Helpers that parse small C sources and extract their facts."""

import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from textwrap import dedent

from zeroref.config.schema import BuildConfiguration
from zeroref.discovery import CompileJob
from zeroref.frontend.clang_session import create_index
from zeroref.frontend.extractor import extract_facts
from zeroref.frontend.ti_compat import OverlayCache, compat_args, parse_with_overlay
from zeroref.model import AccessKind, Core, Reference, SymbolDecl, TranslationUnitFacts

MAIN_FILE = "main.c"


def fact_path(path: Path) -> str:
    """A path written the way facts record it."""
    return os.path.normcase(os.path.realpath(path))


def write_sources(directory: Path, files: Mapping[str, str]) -> None:
    for name, text in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        # Expected offsets count one byte per line end on every platform.
        path.write_text(dedent(text), encoding="utf-8", newline="\n")


def extract_file(
    main_file: Path,
    *,
    core: Core = Core.C28X,
    include_dirs: Sequence[Path] = (),
    defines: Sequence[str] = (),
) -> TranslationUnitFacts:
    configuration = BuildConfiguration(
        name="Debug", core=core, include_dirs=tuple(include_dirs), defines=tuple(defines)
    )
    job = CompileJob(project="app", configuration=configuration, main_file=main_file, core=core)
    args = compat_args(core, configuration)
    tu = parse_with_overlay(create_index(), main_file, args, OverlayCache())
    return extract_facts(tu, job)


def extract_source(
    directory: Path, source: str, headers: Mapping[str, str] | None = None
) -> TranslationUnitFacts:
    write_sources(directory, {MAIN_FILE: source, **(headers or {})})
    return extract_file(directory / MAIN_FILE)


def symbol(facts: TranslationUnitFacts, qualified_name: str) -> SymbolDecl:
    (match,) = {item for item in facts.symbols if item.qualified_name == qualified_name}
    return match


def references(facts: TranslationUnitFacts, qualified_name: str) -> list[Reference]:
    (symbol_id,) = {
        item.symbol_id for item in facts.symbols if item.qualified_name == qualified_name
    }
    found = [item for item in facts.references if item.symbol_id == symbol_id]
    return sorted(found, key=lambda item: item.span.start.offset)


def accesses(facts: TranslationUnitFacts, qualified_name: str) -> list[AccessKind]:
    return [item.access for item in references(facts, qualified_name)]
