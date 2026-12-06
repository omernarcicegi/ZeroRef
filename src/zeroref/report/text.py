"""A report in the format of compiler diagnostics, which editors and CI tools link to code.

Only message text is translated: the "warning", "error" and "note" keywords
and the rule ids stay as they are, so tools parse reports in every language.
"""

from collections.abc import Iterator

from zeroref.i18n import MessageKey, translate
from zeroref.model import Confidence, Finding, Fixability, Language
from zeroref.report import (
    NOTE,
    WARNING,
    PathFormatter,
    Report,
    degraded_line,
    diagnostic_lines,
    finding_message,
    location,
    summary_lines,
    unevaluated_lines,
)


def render_text(report: Report, lang: Language) -> str:
    paths = PathFormatter(report.root)
    lines = diagnostic_lines(report, paths, lang)
    if report.result.degraded:
        lines.append(degraded_line(report, lang))
    for finding in report.result.findings:
        lines.extend(_finding_lines(finding, paths, lang))
    lines.extend(unevaluated_lines(report, paths, lang))
    if lines:
        lines.append("")
    lines.extend(summary_lines(report, lang))
    return "".join(f"{line}\n" for line in lines)


def _finding_lines(finding: Finding, paths: PathFormatter, lang: Language) -> Iterator[str]:
    tags = [f"[{finding.rule}]"]
    if finding.confidence is Confidence.UNCERTAIN:
        tags.append(f"[{Confidence.UNCERTAIN}]")
    if finding.fixability is Fixability.MANUAL:
        tags.append(f"[{Fixability.MANUAL}: {', '.join(finding.manual_reasons)}]")
    message = finding_message(finding, lang)
    yield f"{location(finding.symbol.span.start, paths)}: {WARNING}: {message} {' '.join(tags)}"
    note = translate(MessageKey.WRITTEN_HERE, lang, name=finding.symbol.name)
    for span in finding.related:
        yield f"{location(span.start, paths)}: {NOTE}: {note}"
