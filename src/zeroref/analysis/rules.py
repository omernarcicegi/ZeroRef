"""What each rule reports, and which rules a workspace turns on."""

import os
import posixpath
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath

from zeroref.config.schema import WorkspaceConfig
from zeroref.errors import ConfigError
from zeroref.globs import (
    Glob,
    GlobError,
    compile_glob,
    escape_glob,
    has_wildcards,
    is_absolute_pattern,
    split_static_prefix,
)
from zeroref.model import AccessKind, RuleId, SymbolKind

# Only a plain assignment and an initializer write without reading. Every
# other access, such as "x.b |= 1", "&x.b" or "sizeof(x.b)", counts as a use.
WRITES = frozenset({AccessKind.INIT, AccessKind.WRITE})


@dataclass(frozen=True, slots=True)
class SymbolRules:
    """The rules for a symbol that is never used, and for one that is only written."""

    unused: RuleId
    write_only: RuleId


RULES_BY_KIND = {
    SymbolKind.MEMBER: SymbolRules(RuleId.UNUSED_MEMBER, RuleId.WRITE_ONLY_MEMBER),
    SymbolKind.GLOBAL: SymbolRules(RuleId.UNUSED_GLOBAL, RuleId.WRITE_ONLY_GLOBAL),
    SymbolKind.STATIC: SymbolRules(RuleId.UNUSED_STATIC, RuleId.WRITE_ONLY_STATIC),
}
IMPLEMENTED_RULES = frozenset(
    rule for rules in RULES_BY_KIND.values() for rule in (rules.unused, rules.write_only)
)


INCLUDE_OPTION = "--include"
EXCLUDE_OPTION = "--exclude"
_EVERYTHING = "**"


@dataclass(frozen=True, slots=True)
class ScopePath:
    """A path that limits the report, as given and as globs of absolute POSIX paths."""

    option: str
    given: str
    itself: Glob
    below: Glob  # everything inside it

    def covers(self, path: str) -> bool:
        return self.itself.matches(path) or self.below.matches(path)


@dataclass(frozen=True, slots=True)
class ReportScope:
    """Where reported symbols are defined: in an included path, if any, and in no excluded one.

    It only limits what is reported. Every file is still read, so a use in an
    excluded folder keeps a symbol defined elsewhere from being reported.
    """

    include: tuple[ScopePath, ...] = ()
    exclude: tuple[ScopePath, ...] = ()

    @property
    def is_limited(self) -> bool:
        return bool(self.include or self.exclude)

    def contains(self, path: str) -> bool:
        """True if the scope holds ``path``, written the way facts record it."""
        posix = PurePath(path).as_posix()
        if self.include and not any(item.covers(posix) for item in self.include):
            return False
        return not any(item.covers(posix) for item in self.exclude)

    def paths_holding_none(self, files: Iterable[str]) -> tuple[ScopePath, ...]:
        """The included and excluded paths that cover none of ``files``."""
        posix = {PurePath(path).as_posix() for path in files}
        return tuple(
            item
            for item in (*self.include, *self.exclude)
            if not any(item.covers(path) for path in posix)
        )


WHOLE_WORKSPACE = ReportScope()


def report_scope(include: Sequence[str], exclude: Sequence[str], base: Path) -> ReportScope:
    """The scope of the paths given to --include and --exclude, relative to ``base``.

    A path names a file or a folder and everything in it. A path that exists
    names itself, even with glob characters in it; any other path with
    wildcards is a glob. A path without wildcards must exist, so that a typo
    is not silently a scope that holds nothing.
    """
    return ReportScope(
        tuple(_scope_path(INCLUDE_OPTION, given, base) for given in include),
        tuple(_scope_path(EXCLUDE_OPTION, given, base) for given in exclude),
    )


def _scope_path(option: str, given: str, base: Path) -> ScopePath:
    if not given:
        raise ConfigError(f"{option} needs a path")
    path = base / given
    if path.exists():
        pattern = escape_glob(path.resolve().as_posix())
    elif has_wildcards(given):
        pattern = _glob_pattern(given, base)
    else:
        raise ConfigError(f"{option} {given}: no such file or folder")
    try:
        return ScopePath(
            option, given, compile_glob(pattern), compile_glob(_joined(pattern, _EVERYTHING))
        )
    except GlobError as error:
        raise ConfigError(f"{option} {given}: {error}") from error


def _glob_pattern(given: str, base: Path) -> str:
    text = given.replace(os.sep, "/")
    if not is_absolute_pattern(text):
        text = f"{escape_glob(base.as_posix())}/{text}"
    # Facts hold real paths: no ".." in them, and the folders before the first wildcard resolved.
    prefix, rest = split_static_prefix(posixpath.normpath(text))
    resolved = escape_glob(Path(prefix).resolve().as_posix())
    return _joined(resolved, rest) if rest else resolved


def _joined(folder: str, rest: str) -> str:
    """``rest`` below ``folder``, which ends in a slash only when it is a root."""
    return f"{folder.rstrip('/')}/{rest}"


@dataclass(frozen=True, slots=True)
class AnalysisPolicy:
    enabled_rules: frozenset[RuleId]
    keep_names: tuple[Glob, ...]  # symbols whose names match are never reported
    report_scope: ReportScope = WHOLE_WORKSPACE

    @classmethod
    def from_config(
        cls, config: WorkspaceConfig, *, report_scope: ReportScope = WHOLE_WORKSPACE
    ) -> "AnalysisPolicy":
        """Every implemented rule that the configuration does not turn off."""
        return cls(
            enabled_rules=frozenset(
                rule for rule in IMPLEMENTED_RULES if config.rules.get(rule, True)
            ),
            keep_names=tuple(compile_glob(pattern) for pattern in config.keep.names),
            report_scope=report_scope,
        )
