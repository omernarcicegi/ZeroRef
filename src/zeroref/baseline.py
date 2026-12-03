"""Known findings that a team accepts for now, so that only new dead code fails a build.

A finding is known by its rule, the qualified name of its symbol and the file
that declares it, never by its line, so editing other code keeps it known.
The file is JSON meant to be committed with the code.
"""

import json
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from zeroref.config.loader import format_location
from zeroref.errors import BaselineError
from zeroref.model import Finding, RuleId
from zeroref.report import PathFormatter

SUPPORTED_SCHEMA_VERSION = 1
_SEPARATOR = "|"
_INDENT = 2


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    rule: RuleId
    symbol: str
    file: str


class _BaselineFile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: int
    findings: tuple[_Entry, ...]

    @field_validator("schema_version")
    @classmethod
    def _supported_version(cls, value: int) -> int:
        if value != SUPPORTED_SCHEMA_VERSION:
            raise ValueError(
                f"unsupported baseline schema version {value}; "
                f"this version of zeroref reads version {SUPPORTED_SCHEMA_VERSION}"
            )
        return value


@dataclass(frozen=True, slots=True)
class Baseline:
    counts: Mapping[str, int]  # how many findings of each fingerprint are known


def fingerprint(finding: Finding, root: Path) -> str:
    return _fingerprint(finding, PathFormatter(root))


def write_baseline(findings: Iterable[Finding], path: Path, root: Path) -> None:
    paths = PathFormatter(root)
    entries = sorted(
        (
            _Entry(rule=item.rule, symbol=item.symbol.qualified_name, file=_file_of(item, paths))
            for item in findings
        ),
        key=lambda entry: (entry.file, entry.symbol, entry.rule),
    )
    document = _BaselineFile(schema_version=SUPPORTED_SCHEMA_VERSION, findings=tuple(entries))
    text = json.dumps(document.model_dump(mode="json"), indent=_INDENT, ensure_ascii=False)
    try:
        path.write_text(f"{text}\n", encoding="utf-8", newline="\n")
    except OSError as error:
        raise BaselineError(f"cannot write {path}: {error.strerror}") from error


def load_baseline(path: Path) -> Baseline:
    try:
        raw = path.read_bytes()
    except OSError as error:
        raise BaselineError(f"cannot read {path}: {error.strerror}") from error
    try:
        data = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise BaselineError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise BaselineError(f"{path} must be a JSON object with schema_version and findings")
    try:
        document = _BaselineFile.model_validate(data)
    except ValidationError as error:
        problems = "; ".join(
            f"{format_location(item['loc'])}: {item['msg']}" for item in error.errors()
        )
        raise BaselineError(f"invalid baseline {path}: {problems}") from error
    return Baseline(Counter(_key(item.rule, item.symbol, item.file) for item in document.findings))


def split_new(
    findings: Iterable[Finding], baseline: Baseline, root: Path
) -> tuple[list[Finding], list[Finding]]:
    """The findings that the baseline does not know, and those it does."""
    paths = PathFormatter(root)
    remaining = Counter(baseline.counts)
    new: list[Finding] = []
    known: list[Finding] = []
    for finding in findings:
        key = _fingerprint(finding, paths)
        if remaining[key] > 0:
            remaining[key] -= 1
            known.append(finding)
        else:
            new.append(finding)
    return new, known


def _fingerprint(finding: Finding, paths: PathFormatter) -> str:
    return _key(finding.rule, finding.symbol.qualified_name, _file_of(finding, paths))


def _file_of(finding: Finding, paths: PathFormatter) -> str:
    return paths.format(finding.symbol.span.start.path)


def _key(rule: RuleId, symbol: str, file: str) -> str:
    # Windows reports paths in lower case; a baseline must match on every system.
    return _SEPARATOR.join((rule, symbol, file.casefold()))
