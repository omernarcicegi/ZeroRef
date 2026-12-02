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
