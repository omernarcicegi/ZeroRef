"""A self-contained HTML report that a team can filter and share.

The page loads nothing from outside. Every value reaches the page through
the escaping template, and the filter script reads only data attributes.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from importlib.metadata import metadata

from jinja2 import Environment, PackageLoader, StrictUndefined

from zeroref import __version__
from zeroref.encoding import decode_for_display
from zeroref.files import read_source
from zeroref.i18n import MessageKey, translate
from zeroref.model import Confidence, Finding, Language, SourceSpan
from zeroref.report import (
    PathFormatter,
    Report,
    RunSummary,
    configuration_entry,
    degraded_line,
    diagnostic_lines,
    finding_message,
    location,
    summary_lines,
    unevaluated_lines,
)

_TEMPLATE = "report.html.j2"
# The author field of pyproject.toml, so that the name lives in one place.
_DEVELOPER = metadata("zeroref")["Author"]
# Clang ends a line at CR LF, LF or a lone CR, and nowhere else.
_LINE_BREAK = re.compile(r"\r\n|\r|\n")
# Lines of source shown before and after the line of a finding.
_CONTEXT_LINES = 3
_CONFIDENCE_LABELS = {
    Confidence.CERTAIN: MessageKey.CERTAIN,
    Confidence.UNCERTAIN: MessageKey.UNCERTAIN,
}


class SourceReader:
    """Reads source files for display, each once."""

    def __init__(self, fallback_encoding: str) -> None:
        self._fallback_encoding = fallback_encoding
        self._lines: dict[str, list[str]] = {}

    def lines(self, path: str) -> list[str]:
        """The lines of a file, counted as the compiler counts them."""
        found = self._lines.get(path)
        if found is None:
            text = decode_for_display(read_source(path), self._fallback_encoding)
            found = _LINE_BREAK.split(text)
            self._lines[path] = found
        return found


@dataclass(frozen=True, slots=True)
class _SourceLine:
    number: int
    text: str
    is_target: bool


@dataclass(frozen=True, slots=True)
class _Write:
    location: str
    text: str


@dataclass(frozen=True, slots=True)
class _FindingView:
    location: str
    file: str
    rule: str
    message: str
    confidence: str
    confidence_label: str
    uncertainty: tuple[str, ...]
    risks: tuple[str, ...]
    snippet: tuple[_SourceLine, ...]
    writes: tuple[_Write, ...]


def render_html(report: Report, summary: RunSummary, sources: SourceReader, lang: Language) -> str:
    paths = PathFormatter(report.root)
    findings = [_view(finding, paths, sources, lang) for finding in report.result.findings]
    diagnostics = diagnostic_lines(report, paths, lang)
    return (
        _environment()
        .get_template(_TEMPLATE)
        .render(
            lang=lang.value,
            label=_labels(lang),
            version=__version__,
            developer=translate(MessageKey.DEVELOPED_BY, lang, name=_DEVELOPER),
            summary=summary,
            configurations=[
                f"{item.project}: {configuration_entry(item, lang)}"
                for item in summary.configurations
            ],
            diagnostics=diagnostics,
            diagnostics_title=translate(
                MessageKey.DIAGNOSTICS_SECTION, lang, count=len(diagnostics)
            ),
            unevaluated=unevaluated_lines(report, paths, lang),
            unevaluated_title=translate(
                MessageKey.UNEVALUATED_SECTION, lang, count=len(report.result.unevaluated)
            ),
            degraded=degraded_line(report, lang) if report.result.degraded else None,
            totals=list(summary_lines(report, lang)),
            findings=findings,
            rules=sorted({item.rule for item in findings}),
            confidences=[(item, translate(_CONFIDENCE_LABELS[item], lang)) for item in Confidence],
            risks=sorted({risk for item in findings for risk in item.risks}),
            files=sorted({item.file for item in findings}),
        )
    )


def _view(
    finding: Finding, paths: PathFormatter, sources: SourceReader, lang: Language
) -> _FindingView:
    start = finding.symbol.span.start
    return _FindingView(
        location=location(start, paths),
        file=paths.format(start.path),
        rule=finding.rule.value,
        message=finding_message(finding, lang),
        confidence=finding.confidence.value,
        confidence_label=translate(_CONFIDENCE_LABELS[finding.confidence], lang),
        uncertainty=tuple(str(reason) for reason in finding.uncertainty),
        risks=tuple(str(risk) for risk in finding.risks),
        snippet=_snippet(sources.lines(start.path), start.line),
        writes=tuple(_write(span, paths, sources) for span in finding.related),
    )


def _snippet(lines: list[str], line: int) -> tuple[_SourceLine, ...]:
    first = max(1, line - _CONTEXT_LINES)
    last = min(len(lines), line + _CONTEXT_LINES)
    return tuple(
        _SourceLine(number, lines[number - 1], number == line) for number in range(first, last + 1)
    )


def _write(span: SourceSpan, paths: PathFormatter, sources: SourceReader) -> _Write:
    start = span.start
    lines = sources.lines(start.path)
    # The file may have changed since it was analyzed.
    text = lines[start.line - 1].strip() if start.line <= len(lines) else ""
    return _Write(location(start, paths), text)


def _labels(lang: Language) -> Callable[[str], str]:
    def label(name: str) -> str:
        return translate(MessageKey[name], lang)

    return label


@cache
def _environment() -> Environment:
    return Environment(
        loader=PackageLoader("zeroref.report"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )
