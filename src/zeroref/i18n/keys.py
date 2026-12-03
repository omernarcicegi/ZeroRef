"""The messages that ZeroRef shows to users."""

from enum import StrEnum


class MessageKey(StrEnum):
    UNUSED_MEMBER = "unused_member"
    WRITE_ONLY_MEMBER = "write_only_member"
    UNUSED_GLOBAL = "unused_global"
    WRITE_ONLY_GLOBAL = "write_only_global"
    UNUSED_STATIC = "unused_static"
    WRITE_ONLY_STATIC = "write_only_static"
    WRITTEN_HERE = "written_here"
    UNKNOWN_KEEP_RULE = "unknown_keep_rule"
    UNIT_NOT_PARSED = "unit_not_parsed"
    DEGRADED = "degraded"
    SUMMARY = "summary"
    NO_FINDINGS = "no_findings"
    BASELINE_HIDDEN = "baseline_hidden"
    REPORT_WRITTEN = "report_written"
    BASELINE_WRITTEN = "baseline_written"
