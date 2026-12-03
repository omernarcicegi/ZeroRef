"""What the reports show, shared by every report format."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePath

from zeroref.analysis.analyzer import AnalysisResult
from zeroref.i18n import MessageKey, translate
from zeroref.model import Finding, Language, RuleId, SymbolKind
from zeroref.suppression import UnknownKeepRule

_SCOPE_SEPARATOR = "::"
_RULE_MESSAGES: Mapping[RuleId, MessageKey] = {
    RuleId.UNUSED_MEMBER: MessageKey.UNUSED_MEMBER,
    RuleId.WRITE_ONLY_MEMBER: MessageKey.WRITE_ONLY_MEMBER,
    RuleId.UNUSED_GLOBAL: MessageKey.UNUSED_GLOBAL,
    RuleId.WRITE_ONLY_GLOBAL: MessageKey.WRITE_ONLY_GLOBAL,
    RuleId.UNUSED_STATIC: MessageKey.UNUSED_STATIC,
    RuleId.WRITE_ONLY_STATIC: MessageKey.WRITE_ONLY_STATIC,
}


@dataclass(frozen=True, slots=True)
class Report:
    result: AnalysisResult
    root: Path  # paths below it are shown relative to it
    hidden_by_baseline: int = 0  # findings left out because the baseline knows them
    unknown_keep_rules: tuple[UnknownKeepRule, ...] = ()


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
    symbol = finding.symbol
    key = _RULE_MESSAGES[finding.rule]
    if symbol.kind is SymbolKind.MEMBER:
        owner = symbol.qualified_name.rpartition(_SCOPE_SEPARATOR)[0]
        return translate(key, lang, name=symbol.name, owner=owner)
    return translate(key, lang, name=symbol.name)
