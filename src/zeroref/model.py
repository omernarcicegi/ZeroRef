"""Data types shared between modules."""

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
