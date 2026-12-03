"""What each rule reports, and which rules a workspace turns on."""

from dataclasses import dataclass

from zeroref.config.schema import WorkspaceConfig
from zeroref.globs import Glob, compile_glob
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


@dataclass(frozen=True, slots=True)
class AnalysisPolicy:
    enabled_rules: frozenset[RuleId]
    keep_names: tuple[Glob, ...]  # symbols whose names match are never reported

    @classmethod
    def from_config(cls, config: WorkspaceConfig) -> "AnalysisPolicy":
        """Every implemented rule that the configuration does not turn off."""
        return cls(
            enabled_rules=frozenset(
                rule for rule in IMPLEMENTED_RULES if config.rules.get(rule, True)
            ),
            keep_names=tuple(compile_glob(pattern) for pattern in config.keep.names),
        )
