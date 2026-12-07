"""What the reports show, shared by every report format."""

import os
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePath

from zeroref.analysis.analyzer import AnalysisResult
from zeroref.analysis.rules import WHOLE_WORKSPACE, ReportScope
from zeroref.i18n import MessageKey, translate
from zeroref.model import (
    Confidence,
    DiagnosticSeverity,
    Finding,
    Fixability,
    Language,
    RuleId,
    SourcePos,
    SymbolDecl,
    SymbolKind,
    Unevaluated,
    UnevaluatedReason,
)
from zeroref.suppression import UnknownKeepRule

# Compiler keywords that tools look for; they are never translated.
ERROR = "error"
WARNING = "warning"
NOTE = "note"
_SEVERITY_KEYWORDS = {
    DiagnosticSeverity.ERROR: ERROR,
    DiagnosticSeverity.FATAL: f"fatal {ERROR}",
}
_SCOPE_SEPARATOR = "::"
_RULE_MESSAGES: Mapping[RuleId, MessageKey] = {
    RuleId.UNUSED_MEMBER: MessageKey.UNUSED_MEMBER,
    RuleId.WRITE_ONLY_MEMBER: MessageKey.WRITE_ONLY_MEMBER,
    RuleId.UNUSED_GLOBAL: MessageKey.UNUSED_GLOBAL,
    RuleId.WRITE_ONLY_GLOBAL: MessageKey.WRITE_ONLY_GLOBAL,
    RuleId.UNUSED_STATIC: MessageKey.UNUSED_STATIC,
    RuleId.WRITE_ONLY_STATIC: MessageKey.WRITE_ONLY_STATIC,
}
_SUBJECTS: Mapping[SymbolKind, MessageKey] = {
    SymbolKind.MEMBER: MessageKey.MEMBER_SUBJECT,
    SymbolKind.GLOBAL: MessageKey.GLOBAL_SUBJECT,
    SymbolKind.STATIC: MessageKey.STATIC_SUBJECT,
}
_UNEVALUATED_MESSAGES: Mapping[UnevaluatedReason, MessageKey] = {
    UnevaluatedReason.INVALID_DECLARATION: MessageKey.UNEVALUATED_INVALID,
    UnevaluatedReason.LOST_USE: MessageKey.UNEVALUATED_LOST,
}
_TOTALS_SEPARATOR = "; "
_PATH_SEPARATOR = ", "


@dataclass(frozen=True, slots=True)
class Report:
    result: AnalysisResult
    root: Path  # paths below it are shown relative to it
    hidden_by_baseline: int = 0  # findings left out because the baseline knows them
    unknown_keep_rules: tuple[UnknownKeepRule, ...] = ()
    scope: ReportScope = WHOLE_WORKSPACE  # what the findings are limited to


@dataclass(frozen=True, slots=True)
class AnalyzedConfiguration:
    """The build configuration a project was analyzed in, and its others, which were not."""

    project: str
    name: str
    others: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RunSummary:
    """What the analysis read, shown instead of a time stamp so reports stay reproducible."""

    projects: int
    configurations: tuple[AnalyzedConfiguration, ...]  # one for each project
    translation_units: int


def configuration_entry(configuration: AnalyzedConfiguration, lang: Language) -> str:
    """The name of the analyzed configuration, followed by the ones not analyzed."""
    if not configuration.others:
        return configuration.name
    others = translate(MessageKey.NOT_ANALYZED, lang, names=", ".join(configuration.others))
    return f"{configuration.name} ({others})"


class PathFormatter:
    """Shows paths below the workspace root as relative POSIX paths, others as they are."""

    def __init__(self, root: Path) -> None:
        self._root = PurePath(os.path.normcase(os.path.realpath(root)))

    def format(self, path: str) -> str:
        # os.path.relpath would fail for a path on another Windows drive.
        target = PurePath(os.path.normcase(path))
        if target.is_relative_to(self._root):
            return target.relative_to(self._root).as_posix()
        return path


def finding_message(finding: Finding, lang: Language) -> str:
    return _symbol_message(_RULE_MESSAGES[finding.rule], finding.symbol, lang)


def _symbol_message(key: MessageKey, symbol: SymbolDecl, lang: Language) -> str:
    if symbol.kind is SymbolKind.MEMBER:
        owner = symbol.qualified_name.rpartition(_SCOPE_SEPARATOR)[0]
        return translate(key, lang, name=symbol.name, owner=owner)
    return translate(key, lang, name=symbol.name)


def unevaluated_lines(report: Report, paths: PathFormatter, lang: Language) -> list[str]:
    """A note for each symbol that could not be evaluated, and one for where its use was lost."""
    return [line for item in report.result.unevaluated for line in _unevaluated(item, paths, lang)]


def _unevaluated(item: Unevaluated, paths: PathFormatter, lang: Language) -> Iterator[str]:
    subject = _symbol_message(_SUBJECTS[item.symbol.kind], item.symbol, lang)
    message = translate(_UNEVALUATED_MESSAGES[item.reason], lang, subject=subject)
    yield f"{location(item.symbol.span.start, paths)}: {NOTE}: {message} [{item.rule}]"
    if item.lost_use is not None:
        note = translate(MessageKey.LOST_USE_HERE, lang, name=item.symbol.name)
        yield f"{location(item.lost_use.start, paths)}: {NOTE}: {note}"


def location(pos: SourcePos, paths: PathFormatter) -> str:
    return f"{paths.format(pos.path)}:{pos.line}:{pos.column}"


def diagnostic_lines(report: Report, paths: PathFormatter, lang: Language) -> list[str]:
    """Parse problems, each shown once, then the unknown rules of keep markers."""
    problems = dict.fromkeys(_problem_lines(report, paths, lang))
    return [*problems, *_keep_lines(report, paths, lang)]


def _scope_line(scope: ReportScope, lang: Language) -> str:
    parts = [
        translate(key, lang, paths=_PATH_SEPARATOR.join(item.given for item in paths))
        for key, paths in (
            (MessageKey.SCOPE_INCLUDED, scope.include),
            (MessageKey.SCOPE_EXCLUDED, scope.exclude),
        )
        if paths
    ]
    return translate(MessageKey.REPORT_SCOPE, lang, parts=_TOTALS_SEPARATOR.join(parts))


def degraded_line(report: Report, lang: Language) -> str:
    count = len(report.result.problems)
    return f"{WARNING}: {translate(MessageKey.DEGRADED, lang, count=count)}"


def _problem_lines(report: Report, paths: PathFormatter, lang: Language) -> Iterator[str]:
    for problem in report.result.problems:
        main_file = paths.format(problem.main_file)
        if problem.failure is not None:
            message = translate(MessageKey.UNIT_NOT_PARSED, lang, reason=problem.failure)
            yield f"{main_file}: {ERROR}: {message}"
        for diagnostic in problem.diagnostics:
            keyword = _SEVERITY_KEYWORDS[diagnostic.severity]
            pos = diagnostic.pos
            # A diagnostic without a position belongs to the unit as a whole.
            where = main_file if pos is None else location(pos, paths)
            yield f"{where}: {keyword}: {diagnostic.message}"


def _keep_lines(report: Report, paths: PathFormatter, lang: Language) -> Iterator[str]:
    for item in report.unknown_keep_rules:
        message = translate(MessageKey.UNKNOWN_KEEP_RULE, lang, rule=item.rule)
        yield f"{paths.format(item.path)}:{item.line}: {WARNING}: {message}"


def summary_lines(report: Report, lang: Language) -> Iterator[str]:
    """The scope of a limited report, the totals of the findings and how many the baseline hid."""
    if report.scope.is_limited:
        yield _scope_line(report.scope, lang)
    findings = report.result.findings
    totals = [
        translate(
            MessageKey.SUMMARY,
            lang,
            total=len(findings),
            auto=sum(item.fixability is Fixability.AUTO for item in findings),
            manual=sum(item.fixability is Fixability.MANUAL for item in findings),
            uncertain=sum(item.confidence is Confidence.UNCERTAIN for item in findings),
        )
        if findings
        else translate(MessageKey.NO_FINDINGS, lang)
    ]
    if report.result.unevaluated:
        count = len(report.result.unevaluated)
        totals.append(translate(MessageKey.SUMMARY_UNEVALUATED, lang, count=count))
    yield _TOTALS_SEPARATOR.join(totals)
    if report.hidden_by_baseline:
        yield translate(MessageKey.BASELINE_HIDDEN, lang, count=report.hidden_by_baseline)
