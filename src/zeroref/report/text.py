"""A report in the format of compiler diagnostics, which editors and CI tools link to code.

Only message text is translated: the "warning", "error" and "note" keywords
and the rule ids stay as they are, so tools parse reports in every language.
"""

from collections.abc import Iterable, Iterator, Sequence

from zeroref.i18n import MessageKey, translate
from zeroref.model import Confidence, Finding, Language
from zeroref.report import (
    NOTE,
    WARNING,
    AnalyzedConfiguration,
    PathFormatter,
    Report,
    configuration_entry,
    degraded_line,
    diagnostic_lines,
    finding_message,
    location,
    summary_lines,
    unevaluated_lines,
)

# Like the rule ids, the notes after a finding stay in English for tools to parse.
_RISK = "risk"


def render_text(
    report: Report, lang: Language, configurations: Sequence[AnalyzedConfiguration] = ()
) -> str:
    """The report; ``configurations`` name what each project was analyzed in.

    Only projects with more than one build configuration get a line for it, so
    the report of a project with one stays as it was.
    """
    paths = PathFormatter(report.root)
    lines = diagnostic_lines(report, paths, lang)
    if report.result.degraded:
        lines.append(degraded_line(report, lang))
    for finding in report.result.findings:
        lines.extend(_finding_lines(finding, paths, lang))
    lines.extend(unevaluated_lines(report, paths, lang))
    if lines:
        lines.append("")
    lines.extend(
        translate(
            MessageKey.ANALYZED_CONFIGURATION,
            lang,
            project=item.project,
            configuration=configuration_entry(item, lang),
        )
        for item in configurations
        if item.others
    )
    lines.extend(summary_lines(report, lang))
    return "".join(f"{line}\n" for line in lines)


def _finding_lines(finding: Finding, paths: PathFormatter, lang: Language) -> Iterator[str]:
    tags = [f"[{finding.rule}]"]
    if finding.uncertainty:
        tags.append(f"[{Confidence.UNCERTAIN}: {_listed(finding.uncertainty)}]")
    if finding.risks:
        tags.append(f"[{_RISK}: {_listed(finding.risks)}]")
    message = finding_message(finding, lang)
    yield f"{location(finding.symbol.span.start, paths)}: {WARNING}: {message} {' '.join(tags)}"
    note = translate(MessageKey.WRITTEN_HERE, lang, name=finding.symbol.name)
    for span in finding.related:
        yield f"{location(span.start, paths)}: {NOTE}: {note}"


def _listed(items: Iterable[object]) -> str:
    return ", ".join(str(item) for item in items)
