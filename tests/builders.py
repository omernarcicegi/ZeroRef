"""Synthetic facts for analysis tests, built without libclang.

Positions are taken from the text of real files in a temporary workspace, so
keep markers, inactive ranges and text mentions line up with the facts.
"""

import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from textwrap import dedent

from zeroref.analysis.analyzer import AnalysisResult, analyze
from zeroref.analysis.rules import WHOLE_WORKSPACE, AnalysisPolicy, ReportScope
from zeroref.config.schema import WorkspaceConfig
from zeroref.discovery import SourceSet, discover_sources
from zeroref.index import IndexBuilder, SymbolIndex, UnitProblem
from zeroref.model import (
    AccessKind,
    DiagnosticSeverity,
    LayoutReason,
    LayoutSignal,
    LostMention,
    ParseDiagnostic,
    PositionalInit,
    Reference,
    SourcePos,
    SourceSpan,
    SymbolAttribute,
    SymbolDecl,
    SymbolKind,
    TranslationUnitFacts,
    UnionBranch,
    WholeObjectUse,
    WholeRead,
)
from zeroref.text_scan import scan_text_mentions

PROJECT = "app"
CONFIGURATIONS = ("Debug", "Release")
_SCOPE_SEPARATOR = "::"


@dataclass(frozen=True)
class Workspace:
    root: Path
    config: WorkspaceConfig
    sources: SourceSet

    def path(self, name: str) -> str:
        """A path written the way facts record it."""
        return os.path.normcase(os.path.realpath(self.root / name))

    def span(self, name: str, text: str, occurrence: int = 1) -> SourceSpan:
        """The span of the ``occurrence``-th ``text`` in the file ``name``."""
        raw = (self.root / name).read_bytes()
        offset = -1
        for _ in range(occurrence):
            offset = raw.index(text.encode(), offset + 1)
        line_start = raw.rfind(b"\n", 0, offset) + 1
        line = raw.count(b"\n", 0, offset) + 1
        start = SourcePos(self.path(name), offset, line, offset - line_start + 1)
        return SourceSpan(start, offset + len(text))


def workspace(
    root: Path, files: Mapping[str, str], settings: Mapping[str, object] | None = None
) -> Workspace:
    """A one-project workspace with the ``files`` and extra configuration ``settings``."""
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(dedent(text), encoding="utf-8", newline="\n")
    resolved = root.resolve()
    config = WorkspaceConfig.model_validate(
        {
            "schema_version": 1,
            "root": resolved,
            "projects": [
                {
                    "name": PROJECT,
                    "root": resolved,
                    "configurations": [{"name": name, "core": "c28x"} for name in CONFIGURATIONS],
                }
            ],
            **(settings or {}),
        }
    )
    return Workspace(resolved, config, discover_sources(config))


def decl(
    span: SourceSpan,
    qualified_name: str,
    kind: SymbolKind,
    *,
    symbol_id: str | None = None,
    definition: bool = True,
    record_id: str | None = None,
    attributes: Iterable[SymbolAttribute] = (),
    type_record_id: str | None = None,
    union_branches: tuple[UnionBranch, ...] = (),
) -> SymbolDecl:
    return SymbolDecl(
        symbol_id=symbol_id or f"c:@{qualified_name}",
        name=qualified_name.rsplit(_SCOPE_SEPARATOR, 1)[-1],
        qualified_name=qualified_name,
        kind=kind,
        span=span,
        extent=span,
        is_definition=definition,
        record_id=record_id,
        attributes=frozenset(attributes),
        type_record_id=type_record_id,
        union_branches=union_branches,
    )


def record_id(record: str) -> str:
    return f"c:@S@{record}"


def member(
    span: SourceSpan,
    record: str,
    *,
    attributes: Iterable[SymbolAttribute] = (),
    type_record_id: str | None = None,
    union_branches: tuple[UnionBranch, ...] = (),
) -> SymbolDecl:
    """A member of the struct ``record`` whose name is the text at ``span``."""
    name = _text_of(span)
    return decl(
        span,
        f"{record}{_SCOPE_SEPARATOR}{name}",
        SymbolKind.MEMBER,
        symbol_id=f"{record_id(record)}@FI@{name}",
        record_id=record_id(record),
        attributes=attributes,
        type_record_id=type_record_id,
        union_branches=union_branches,
    )


def ref(
    target: SymbolDecl, access: AccessKind, span: SourceSpan, *, in_macro: bool = False
) -> Reference:
    return Reference(
        symbol_id=target.symbol_id,
        access=access,
        span=span,
        in_macro_expansion=in_macro,
        enclosing_function_id=None,
    )


def signal(record: str, reason: LayoutReason, span: SourceSpan) -> LayoutSignal:
    return LayoutSignal(record_id(record), reason, span)


def whole_read(record: str, span: SourceSpan) -> WholeRead:
    return WholeRead(record_id(record), span)


def positional(
    target: SymbolDecl, span: SourceSpan, *, brace_elided: bool = False, from_macro: bool = False
) -> PositionalInit:
    return PositionalInit(target.symbol_id, span, brace_elided, from_macro)


def lost(span: SourceSpan, *, member_access: bool = False) -> LostMention:
    """The name at ``span``, as written in code that clang dropped from the syntax tree."""
    return LostMention(_text_of(span), span, member_access)


def error(message: str = "'board.h' file not found") -> ParseDiagnostic:
    return ParseDiagnostic(DiagnosticSeverity.FATAL, message, None, "Lexical or Preprocessor Issue")


@dataclass(frozen=True)
class Unit:
    """The facts of one translation unit, given in any order."""

    symbols: tuple[SymbolDecl, ...] = ()
    references: tuple[Reference, ...] = ()
    layout_signals: tuple[LayoutSignal, ...] = ()
    positional_inits: tuple[PositionalInit, ...] = ()
    inactive_ranges: tuple[SourceSpan, ...] = ()
    diagnostics: tuple[ParseDiagnostic, ...] = ()
    lost_mentions: tuple[LostMention, ...] = ()
    whole_reads: tuple[WholeRead, ...] = ()
    whole_object_uses: tuple[WholeObjectUse, ...] = ()
    configuration: str = CONFIGURATIONS[0]
    main_file: str = "main.c"

    def facts(self, ws: Workspace) -> TranslationUnitFacts:
        return TranslationUnitFacts(
            project=PROJECT,
            configuration=self.configuration,
            main_file=ws.path(self.main_file),
            symbols=self.symbols,
            references=self.references,
            layout_signals=self.layout_signals,
            positional_inits=self.positional_inits,
            inactive_ranges=self.inactive_ranges,
            diagnostics=self.diagnostics,
            lost_mentions=self.lost_mentions,
            whole_reads=self.whole_reads,
            whole_object_uses=self.whole_object_uses,
            # A unit here reads every file of the workspace.
            files_read=tuple(ws.path(str(file.path)) for file in ws.sources.files),
        )


def build_index(ws: Workspace, *units: Unit, problems: Iterable[UnitProblem] = ()) -> SymbolIndex:
    """Index the units the way the analysis does, scanning the workspace for mentions."""
    builder = IndexBuilder(ws.sources, ws.config)
    for item in units:
        builder.add(item.facts(ws))
    for problem in problems:
        builder.add_problem(problem)
    return builder.build(
        scan_text_mentions(ws.sources, builder.inactive_ranges(), builder.files_read())
    )


def run_analysis(
    ws: Workspace,
    *units: Unit,
    problems: Iterable[UnitProblem] = (),
    scope: ReportScope = WHOLE_WORKSPACE,
) -> AnalysisResult:
    index = build_index(ws, *units, problems=problems)
    return analyze(index, AnalysisPolicy.from_config(ws.config, report_scope=scope))


def _text_of(span: SourceSpan) -> str:
    raw = Path(span.start.path).read_bytes()
    return raw[span.start.offset : span.end_offset].decode()
