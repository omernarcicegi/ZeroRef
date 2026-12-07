"""English messages, the default."""

from zeroref.i18n.keys import MessageKey

MESSAGES = {
    MessageKey.UNUSED_MEMBER: "member '{name}' of '{owner}' is never used",
    MessageKey.WRITE_ONLY_MEMBER: "member '{name}' of '{owner}' is written but never read",
    MessageKey.UNUSED_GLOBAL: "global variable '{name}' is never used",
    MessageKey.WRITE_ONLY_GLOBAL: "global variable '{name}' is written but never read",
    MessageKey.UNUSED_STATIC: "static variable '{name}' is never used",
    MessageKey.WRITE_ONLY_STATIC: "static variable '{name}' is written but never read",
    MessageKey.WRITTEN_HERE: "'{name}' is written here",
    MessageKey.MEMBER_SUBJECT: "member '{name}' of '{owner}'",
    MessageKey.GLOBAL_SUBJECT: "global variable '{name}'",
    MessageKey.STATIC_SUBJECT: "static variable '{name}'",
    MessageKey.UNEVALUATED_INVALID: (
        "{subject} could not be evaluated: its declaration has an error, such as an unknown type"
    ),
    MessageKey.UNEVALUATED_LOST: (
        "{subject} could not be evaluated: code that may use it has an error"
    ),
    MessageKey.LOST_USE_HERE: "'{name}' may be used here, in code with an error",
    MessageKey.SUMMARY_UNEVALUATED: "not evaluated: {count}",
    MessageKey.UNEVALUATED_SECTION: "Symbols that could not be evaluated ({count})",
    MessageKey.UNKNOWN_KEEP_RULE: "unknown rule '{rule}' in zeroref:keep",
    MessageKey.UNIT_NOT_PARSED: "translation unit could not be parsed: {reason}",
    MessageKey.DEGRADED: (
        "analysis is DEGRADED: translation units not fully parsed: {count}; "
        "every finding is uncertain"
    ),
    MessageKey.SUMMARY: (
        "findings: {total} (automatic: {auto}, manual: {manual}, uncertain: {uncertain})"
    ),
    MessageKey.NO_FINDINGS: "no findings",
    MessageKey.BASELINE_HIDDEN: "known findings hidden by the baseline: {count}",
    MessageKey.REPORT_SCOPE: "report scope: {parts}",
    MessageKey.SCOPE_INCLUDED: "included: {paths}",
    MessageKey.SCOPE_EXCLUDED: "excluded: {paths}",
    MessageKey.ANALYZED_CONFIGURATION: "build configuration of {project}: {configuration}",
    MessageKey.NOT_ANALYZED: "not analyzed: {names}",
    MessageKey.REPORT_WRITTEN: "report written to {path}",
    MessageKey.BASELINE_WRITTEN: "baseline written to {path} (findings: {count})",
    MessageKey.REPORT_TITLE: "ZeroRef report",
    MessageKey.VERSION: "Version",
    MessageKey.PROJECTS: "Projects",
    MessageKey.CONFIGURATIONS: "Build configurations",
    MessageKey.TRANSLATION_UNITS: "Translation units",
    MessageKey.DIAGNOSTICS_SECTION: "Errors and warnings ({count})",
    MessageKey.FILTER_RULE: "Rule",
    MessageKey.FILTER_CONFIDENCE: "Confidence",
    MessageKey.FILTER_RISK: "Risk",
    MessageKey.FILTER_FILE: "File",
    MessageKey.FILTER_ALL: "all",
    MessageKey.SHOWN: "Shown",
    MessageKey.THEME_DARK: "Dark theme",
    MessageKey.THEME_LIGHT: "Light theme",
    MessageKey.CERTAIN: "certain",
    MessageKey.UNCERTAIN: "uncertain",
    MessageKey.AUTOMATIC: "automatic",
    MessageKey.MANUAL: "manual",
    MessageKey.WRITES: "Written at",
}
