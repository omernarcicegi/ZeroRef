"""A report in the format of compiler diagnostics, which editors and CI tools link to code.

Only message text is translated: the "warning", "error" and "note" keywords
and the rule ids stay as they are, so tools parse reports in every language.
"""

from collections.abc import Iterator

from zeroref.i18n import MessageKey, translate
from zeroref.model import (
    Confidence,
    DiagnosticSeverity,
    Finding,
    Fixability,
    Language,
    SourcePos,
)
from zeroref.report import PathFormatter, Report, finding_message

_SEVERITY_KEYWORDS = {
    DiagnosticSeverity.ERROR: "error",
    DiagnosticSeverity.FATAL: "fatal error",
}
_ERROR = "error"
_WARNING = "warning"
_NOTE = "note"


def render_text(report: Report, lang: Language) -> str:
    paths = PathFormatter(report.root)
    lines = [
        *dict.fromkeys(_problem_lines(report, paths, lang)),
        *_keep_lines(report, paths, lang),
    ]
    if report.result.degraded:
        count = len(report.result.problems)
        lines.append(f"{_WARNING}: {translate(MessageKey.DEGRADED, lang, count=count)}")
    for finding in report.result.findings:
        lines.extend(_finding_lines(finding, paths, lang))
    if lines:
        lines.append("")
    lines.extend(_summary_lines(report, lang))
    return "".join(f"{line}\n" for line in lines)


def _problem_lines(report: Report, paths: PathFormatter, lang: Language) -> Iterator[str]:
    for problem in report.result.problems:
        main_file = paths.format(problem.main_file)
        if problem.failure is not None:
            message = translate(MessageKey.UNIT_NOT_PARSED, lang, reason=problem.failure)
            yield f"{main_file}: {_ERROR}: {message}"
        for diagnostic in problem.diagnostics:
            keyword = _SEVERITY_KEYWORDS[diagnostic.severity]
            pos = diagnostic.pos
            # A diagnostic without a position belongs to the unit as a whole.
            where = (
                main_file if pos is None else f"{paths.format(pos.path)}:{pos.line}:{pos.column}"
            )
            yield f"{where}: {keyword}: {diagnostic.message}"


def _keep_lines(report: Report, paths: PathFormatter, lang: Language) -> Iterator[str]:
    for item in report.unknown_keep_rules:
        message = translate(MessageKey.UNKNOWN_KEEP_RULE, lang, rule=item.rule)
        yield f"{paths.format(item.path)}:{item.line}: {_WARNING}: {message}"


def _finding_lines(finding: Finding, paths: PathFormatter, lang: Language) -> Iterator[str]:
    tags = [f"[{finding.rule}]"]
    if finding.confidence is Confidence.UNCERTAIN:
        tags.append(f"[{Confidence.UNCERTAIN}]")
    if finding.fixability is Fixability.MANUAL:
        tags.append(f"[{Fixability.MANUAL}: {', '.join(finding.manual_reasons)}]")
    message = finding_message(finding, lang)
    yield f"{_location(finding.symbol.span.start, paths)}: {_WARNING}: {message} {' '.join(tags)}"
    note = translate(MessageKey.WRITTEN_HERE, lang, name=finding.symbol.name)
    for span in finding.related:
        yield f"{_location(span.start, paths)}: {_NOTE}: {note}"


def _location(pos: SourcePos, paths: PathFormatter) -> str:
    return f"{paths.format(pos.path)}:{pos.line}:{pos.column}"


def _summary_lines(report: Report, lang: Language) -> Iterator[str]:
    findings = report.result.findings
    if not findings:
        yield translate(MessageKey.NO_FINDINGS, lang)
    else:
        yield translate(
            MessageKey.SUMMARY,
            lang,
            total=len(findings),
            auto=sum(item.fixability is Fixability.AUTO for item in findings),
            manual=sum(item.fixability is Fixability.MANUAL for item in findings),
            uncertain=sum(item.confidence is Confidence.UNCERTAIN for item in findings),
        )
    if report.hidden_by_baseline:
        yield translate(MessageKey.BASELINE_HIDDEN, lang, count=report.hidden_by_baseline)
