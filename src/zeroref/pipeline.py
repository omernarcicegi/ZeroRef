"""The analysis of a workspace, from its configuration to its findings."""

import os
from collections.abc import Iterator
from dataclasses import dataclass

from zeroref.analysis.analyzer import AnalysisResult, analyze
from zeroref.analysis.rules import WHOLE_WORKSPACE, AnalysisPolicy, ReportScope, ScopePath
from zeroref.config.schema import ProjectConfig, WorkspaceConfig
from zeroref.discovery import SourceSet, discover_sources
from zeroref.errors import ParseSetupError
from zeroref.frontend.runner import JobFailure, run_extraction
from zeroref.index import IndexBuilder, SymbolIndex, UnitProblem
from zeroref.model import FileKind, FileRole
from zeroref.report import AnalyzedConfiguration, RunSummary
from zeroref.suppression import UnknownKeepRule
from zeroref.text_scan import scan_text_mentions

# The files whose keep markers can keep a reported symbol.
_MARKED_KINDS = frozenset({FileKind.C_SOURCE, FileKind.HEADER, FileKind.CLA_SOURCE})
_MARKED_ROLES = frozenset({FileRole.PROJECT, FileRole.PUBLIC_API})


@dataclass(frozen=True, slots=True)
class AnalysisRun:
    result: AnalysisResult
    summary: RunSummary
    unknown_keep_rules: tuple[UnknownKeepRule, ...]
    empty_scope_paths: tuple[ScopePath, ...] = ()  # where no symbol of the analysis is defined


def worker_count(requested: int) -> int:
    """The number of worker processes; 0 asks for one per processor."""
    return requested or os.cpu_count() or 1


def run_analysis(
    config: WorkspaceConfig, *, workers: int, scope: ReportScope = WHOLE_WORKSPACE
) -> AnalysisRun:
    """Analyze the workspace; only symbols defined inside ``scope`` are reported."""
    sources = discover_sources(config)
    builder = IndexBuilder(sources, config)
    failures: list[JobFailure] = []
    for outcome in run_extraction(sources.jobs, workers=workers):
        if isinstance(outcome, JobFailure):
            failures.append(outcome)
            builder.add_problem(_problem(outcome))
        else:
            builder.add(outcome)
    if failures and len(failures) == len(sources.jobs):
        # With nothing parsed there are no findings, which must not pass for clean code.
        first = failures[0]
        raise ParseSetupError(
            f"no translation unit could be parsed; {first.job.main_file}: {first.reason}"
        )
    mentions = scan_text_mentions(sources, builder.inactive_ranges(), builder.files_read())
    index = builder.build(mentions)
    return AnalysisRun(
        result=analyze(index, AnalysisPolicy.from_config(config, report_scope=scope)),
        summary=RunSummary(
            projects=len(config.projects),
            configurations=tuple(_analyzed_configuration(project) for project in config.projects),
            translation_units=len(sources.jobs),
        ),
        unknown_keep_rules=tuple(_unknown_keep_rules(index, sources)),
        empty_scope_paths=scope.paths_holding_none(
            symbol.span.start.path for symbol in index.symbols()
        ),
    )


def _problem(failure: JobFailure) -> UnitProblem:
    job = failure.job
    return UnitProblem(
        project=job.project,
        configuration=job.configuration.name,
        main_file=os.path.normcase(os.path.realpath(job.main_file)),
        diagnostics=(),
        failure=failure.reason,
    )


def _unknown_keep_rules(index: SymbolIndex, sources: SourceSet) -> Iterator[UnknownKeepRule]:
    seen: set[str] = set()
    for source in sources.files:
        if source.kind not in _MARKED_KINDS or source.role not in _MARKED_ROLES:
            continue
        path = os.path.normcase(os.path.realpath(source.path))
        # A file shared by several projects is listed once for each of them.
        if path in seen:
            continue
        seen.add(path)
        for line, marker in sorted(index.keep_markers(path).items()):
            for rule in marker.unknown_rules:
                yield UnknownKeepRule(path, line, rule)


def _analyzed_configuration(project: ProjectConfig) -> AnalyzedConfiguration:
    name = project.analyzed_configuration.name
    others = tuple(item.name for item in project.configurations if item.name != name)
    return AnalyzedConfiguration(project.name, name, others)
