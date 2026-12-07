"""Data types shared between modules.

Facts travel from parser worker processes to the analysis, so every type here
must survive pickling.
"""

from dataclasses import dataclass
from enum import StrEnum


class Core(StrEnum):
    C28X = "c28x"
    CLA = "cla"
    CM = "cm"


class Language(StrEnum):
    EN = "en"
    TR = "tr"


class RuleId(StrEnum):
    UNUSED_MEMBER = "unused-member"
    WRITE_ONLY_MEMBER = "write-only-member"
    UNUSED_GLOBAL = "unused-global"
    WRITE_ONLY_GLOBAL = "write-only-global"
    UNUSED_STATIC = "unused-static"
    WRITE_ONLY_STATIC = "write-only-static"
    UNUSED_LOCAL = "unused-local"
    WRITE_ONLY_LOCAL = "write-only-local"
    UNUSED_PARAMETER = "unused-parameter"
    UNUSED_FUNCTION = "unused-function"
    UNUSED_MACRO = "unused-macro"
    UNUSED_TYPEDEF = "unused-typedef"
    UNUSED_TAG = "unused-tag"
    UNUSED_ENUM_CONSTANT = "unused-enum-constant"


class FileRole(StrEnum):
    PROJECT = "project"
    VENDOR = "vendor"
    GENERATED = "generated"
    PUBLIC_API = "public_api"
    EXCLUDED = "excluded"


class FileKind(StrEnum):
    C_SOURCE = "c_source"
    HEADER = "header"
    CLA_SOURCE = "cla_source"
    ASM = "asm"
    LINKER_CMD = "linker_cmd"


class SymbolKind(StrEnum):
    MEMBER = "member"
    GLOBAL = "global"
    STATIC = "static"
    LOCAL = "local"
    PARAMETER = "parameter"
    FUNCTION = "function"
    MACRO = "macro"
    TYPEDEF = "typedef"
    TAG = "tag"
    ENUM_CONSTANT = "enum_constant"


class SymbolAttribute(StrEnum):
    VOLATILE = "volatile"
    BITFIELD = "bitfield"
    UNION_MEMBER = "union_member"
    PACKED = "packed"
    INTERRUPT = "interrupt"
    STATIC_INLINE = "static_inline"
    MACRO_GENERATED = "macro_generated"
    HEADER_GUARD = "header_guard"
    EXTERN_DECL = "extern_decl"
    SECTION = "section"  # placed by a section attribute
    # Clang found an error in the declaration, such as a type it does not know,
    # and dropped the uses of the symbol from the syntax tree.
    INVALID = "invalid"


class AccessKind(StrEnum):
    INIT = "init"
    WRITE = "write"
    READ = "read"
    READ_WRITE = "read_write"
    ADDRESS = "address"
    SIZEOF = "sizeof"
    CALL = "call"
    TYPE_USE = "type_use"
    MACRO_USE = "macro_use"


class LayoutReason(StrEnum):
    """Why removing a member could change the memory layout that other code relies on."""

    VOLATILE = "volatile"
    SECTION = "section"
    POINTER_CAST = "pointer-cast"
    ADDRESS_TO_INT = "address-to-int"
    SIZEOF_TYPE = "sizeof-type"
    OFFSETOF = "offsetof"
    UNION = "union"
    BITFIELD = "bitfield"
    PACKED = "packed"
    ASM_MENTION = "asm-mention"
    CONFIGURED = "configured"


class DiagnosticSeverity(StrEnum):
    ERROR = "error"
    FATAL = "fatal"


class Confidence(StrEnum):
    CERTAIN = "certain"
    UNCERTAIN = "uncertain"


class Uncertainty(StrEnum):
    INACTIVE_MENTION = "inactive-mention"
    DEGRADED = "degraded"
    MACRO_GENERATED = "macro-generated"
    # The record goes whole where its member reads cannot be seen.
    WHOLE_OBJECT_USE = "whole-object-use"
    # Another member of a union shares the storage written and is read.
    READ_THROUGH_UNION = "read-through-union"


class UnevaluatedReason(StrEnum):
    """Why a parse error may hide the uses of a symbol."""

    INVALID_DECLARATION = "invalid-declaration"
    LOST_USE = "lost-use"


class RiskKind(StrEnum):
    LAYOUT_SENSITIVE = "layout-sensitive"
    VOLATILE = "volatile"
    ENUM_VALUE_SHIFT = "enum-value-shift"
    BRACE_ELISION = "brace-elision"
    IN_MACRO = "in-macro"
    PUBLIC_API = "public-api"


class Fixability(StrEnum):
    AUTO = "auto"
    MANUAL = "manual"


@dataclass(frozen=True, slots=True)
class SourcePos:
    path: str  # normcase(realpath)
    offset: int  # bytes from the start of the file
    line: int
    column: int


@dataclass(frozen=True, slots=True)
class SourceSpan:
    start: SourcePos
    end_offset: int


@dataclass(frozen=True, slots=True)
class UnionBranch:
    """The alternative of a union that holds a member.

    An alternative is a member of the union, or an anonymous record in it,
    whose members then share that alternative.
    """

    union_id: str
    branch_id: str


@dataclass(frozen=True, slots=True)
class SymbolDecl:
    # The clang USR. Location-based USRs (nested anonymous records) also carry
    # the declaring file, so equal names in different headers stay apart.
    symbol_id: str
    name: str
    qualified_name: str  # "myType_t::b", "main::tmp", "g_counter"
    kind: SymbolKind
    span: SourceSpan  # the name
    extent: SourceSpan  # the whole declaration, from its first token
    is_definition: bool
    # The record a MEMBER is accessed through; for the members of an anonymous
    # member record, the enclosing record.
    record_id: str | None
    attributes: frozenset[SymbolAttribute]
    # The struct or union that an object or typedef is, or is an array of.
    type_record_id: str | None = None
    # For a member, every union whose storage it shares, outermost first: the
    # union it is declared in and those around the anonymous records holding it.
    union_branches: tuple[UnionBranch, ...] = ()


@dataclass(frozen=True, slots=True)
class Reference:
    symbol_id: str
    access: AccessKind
    span: SourceSpan
    in_macro_expansion: bool
    enclosing_function_id: str | None


@dataclass(frozen=True, slots=True)
class LayoutSignal:
    record_id: str
    reason: LayoutReason
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class WholeRead:
    """A struct or union read as a value, which reads every member it holds."""

    record_id: str
    span: SourceSpan


@dataclass(frozen=True, slots=True)
class WholeObjectUse:
    """A record, or a pointer to it, handed where its members may be read unseen."""

    record_id: str
    span: SourceSpan
    # The function it is handed to: if its body is analyzed, every member read
    # there is seen. None when no analyzed body can show the reads.
    callee_id: str | None


@dataclass(frozen=True, slots=True)
class PositionalInit:
    """An initializer element that sets a member by its position rather than by name."""

    member_id: str
    element_span: SourceSpan
    brace_elided: bool
    from_macro: bool


@dataclass(frozen=True, slots=True)
class LostMention:
    """A name in code that clang dropped from the syntax tree because of an error."""

    name: str
    # Where it is written, or where the macro whose definition writes it is used.
    span: SourceSpan
    member_access: bool  # written after "." or "->"


@dataclass(frozen=True, slots=True)
class ParseDiagnostic:
    severity: DiagnosticSeverity
    message: str
    pos: SourcePos | None
    category: str


@dataclass(frozen=True, slots=True)
class TranslationUnitFacts:
    project: str
    configuration: str
    main_file: str
    symbols: tuple[SymbolDecl, ...]
    references: tuple[Reference, ...]
    layout_signals: tuple[LayoutSignal, ...]
    positional_inits: tuple[PositionalInit, ...]
    inactive_ranges: tuple[SourceSpan, ...]
    diagnostics: tuple[ParseDiagnostic, ...]
    whole_object_uses: tuple[WholeObjectUse, ...] = ()
    whole_reads: tuple[WholeRead, ...] = ()
    lost_mentions: tuple[LostMention, ...] = ()


@dataclass(frozen=True, slots=True)
class RiskTag:
    kind: RiskKind
    reason: LayoutReason | None = None

    def __str__(self) -> str:
        return self.kind.value if self.reason is None else f"{self.kind}({self.reason})"


@dataclass(frozen=True, slots=True)
class Finding:
    rule: RuleId
    symbol: SymbolDecl
    confidence: Confidence
    uncertainty: tuple[Uncertainty, ...]
    risks: tuple[RiskTag, ...]
    fixability: Fixability
    manual_reasons: tuple[str, ...]
    related: tuple[SourceSpan, ...]  # the writes of a write-only symbol


@dataclass(frozen=True, slots=True)
class Unevaluated:
    """A symbol that would be a finding, but whose uses a parse error may hide."""

    rule: RuleId  # the finding it would be
    symbol: SymbolDecl
    reason: UnevaluatedReason
    lost_use: SourceSpan | None  # for LOST_USE, the first place its name was lost
