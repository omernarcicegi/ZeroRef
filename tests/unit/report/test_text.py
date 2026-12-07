import os
import re
from pathlib import Path

import pytest

from tests.builders import (
    PROJECT,
    Unit,
    Workspace,
    decl,
    error,
    lost,
    member,
    ref,
    run_analysis,
    workspace,
)
from zeroref.analysis.rules import ReportScope, report_scope
from zeroref.index import UnitProblem
from zeroref.model import (
    AccessKind,
    DiagnosticSeverity,
    Language,
    ParseDiagnostic,
    SourcePos,
    SymbolAttribute,
    SymbolKind,
)
from zeroref.report import AnalyzedConfiguration, PathFormatter, Report
from zeroref.report.text import render_text
from zeroref.suppression import UnknownKeepRule

# The GCC parser of Jenkins Warnings-NG, which GitLab code quality converters follow too.
GCC_LINE = re.compile(
    r"^(?:\s*(?:\[.*\]\s*)?([^ ]*\.[chpimxsola0-9]+):(?:(\d+):(?:\d+:)?\s*)?"
    r"(warning|.*error|note)\s*:\s*(.*)$)"
)

HEADER = """\
    typedef struct { int a; int b; } myType_t;
"""
MAIN = """\
    #include "regs.h"
    myType_t cursorVar = { .a = 0, .b = 10 };
    int unusedGlobal;
    static int hidden;
    int run(void) { return cursorVar.a; }
"""


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return workspace(tmp_path, {"regs.h": HEADER, "main.c": MAIN})


def unit(ws: Workspace, *, unused_attributes: tuple[SymbolAttribute, ...] = ()) -> Unit:
    """cursorVar.b is only initialized and unusedGlobal is never used."""
    b = member(ws.span("regs.h", "b"), "myType_t")
    a = member(ws.span("regs.h", "a"), "myType_t")
    cursor = decl(ws.span("main.c", "cursorVar"), "cursorVar", SymbolKind.GLOBAL)
    unused = decl(
        ws.span("main.c", "unusedGlobal"),
        "unusedGlobal",
        SymbolKind.GLOBAL,
        attributes=unused_attributes,
    )
    return Unit(
        symbols=(a, b, cursor, unused),
        references=(
            ref(b, AccessKind.INIT, ws.span("main.c", ".b = 10")),
            ref(a, AccessKind.INIT, ws.span("main.c", ".a = 0")),
            ref(a, AccessKind.READ, ws.span("main.c", "a;")),
            ref(cursor, AccessKind.READ, ws.span("main.c", "cursorVar", 2)),
        ),
    )


def render(
    ws: Workspace,
    *units: Unit,
    lang: Language = Language.EN,
    problems: tuple[UnitProblem, ...] = (),
    hidden_by_baseline: int = 0,
    unknown_keep_rules: tuple[UnknownKeepRule, ...] = (),
) -> str:
    result = run_analysis(ws, *units, problems=problems)
    report = Report(result, ws.root, hidden_by_baseline, unknown_keep_rules)
    return render_text(report, lang)


def render_scoped(ws: Workspace, unit: Unit, scope: ReportScope, lang: Language) -> str:
    result = run_analysis(ws, unit, scope=scope)
    return render_text(Report(result, ws.root, scope=scope), lang)


def test_findings_are_written_like_compiler_warnings(ws: Workspace) -> None:
    text = render(ws, unit(ws))

    assert text == (
        "main.c:3:5: warning: global variable 'unusedGlobal' is never used [unused-global]\n"
        "regs.h:1:29: warning: member 'b' of 'myType_t' is written but never read "
        "[write-only-member]\n"
        "main.c:2:32: note: 'b' is written here\n"
        "\n"
        "findings: 2 (certain: 2, uncertain: 0)\n"
    )


def test_turkish_report_keeps_rule_ids_and_compiler_keywords(ws: Workspace) -> None:
    text = render(ws, unit(ws), lang=Language.TR)

    assert text.splitlines() == [
        "main.c:3:5: warning: 'unusedGlobal' global değişkeni hiç kullanılmıyor [unused-global]",
        "regs.h:1:29: warning: 'myType_t' içindeki 'b' üyesine yazılıyor ama hiç okunmuyor "
        "[write-only-member]",
        "main.c:2:32: note: 'b' burada yazılıyor",
        "",
        "bulgular: 2 (kesin: 2, belirsiz: 0)",
    ]


def test_static_variables_have_their_own_message(ws: Workspace) -> None:
    hidden = decl(ws.span("main.c", "hidden"), "hidden", SymbolKind.STATIC)

    text = render(ws, Unit(symbols=(hidden,)))

    assert "static variable 'hidden' is never used [unused-static]" in text


def test_risks_are_noted_after_the_rule_and_keep_a_finding_certain(ws: Workspace) -> None:
    text = render(ws, unit(ws, unused_attributes=(SymbolAttribute.VOLATILE,)))

    assert text.splitlines()[0].endswith("[unused-global] [risk: volatile]")
    assert text.splitlines()[-1] == "findings: 2 (certain: 2, uncertain: 0)"


def test_an_uncertain_finding_names_its_reasons_before_its_risks(ws: Workspace) -> None:
    problems = (UnitProblem(PROJECT, "Debug", ws.path("other.c"), (), "file is locked"),)

    text = render(ws, unit(ws, unused_attributes=(SymbolAttribute.VOLATILE,)), problems=problems)

    assert text.splitlines()[2].endswith("[unused-global] [uncertain: degraded] [risk: volatile]")


def test_degraded_report_starts_with_the_parse_errors(ws: Workspace) -> None:
    in_header = ParseDiagnostic(
        DiagnosticSeverity.ERROR,
        "unknown type name 'Uint16'",
        SourcePos(ws.path("regs.h"), 0, 1, 1),
        "Semantic Issue",
    )
    problems = (
        UnitProblem(PROJECT, "Debug", ws.path("main.c"), (in_header, error())),
        # The same header error seen again in another configuration is shown once.
        UnitProblem(PROJECT, "Release", ws.path("main.c"), (in_header,)),
        UnitProblem(PROJECT, "Release", ws.path("other.c"), (), "file is locked"),
    )

    lines = render(ws, unit(ws), problems=problems).splitlines()

    assert lines[:5] == [
        "regs.h:1:1: error: unknown type name 'Uint16'",
        "main.c: fatal error: 'board.h' file not found",
        "other.c: error: translation unit could not be parsed: file is locked",
        "warning: analysis is DEGRADED: translation units not fully parsed: 3; "
        "every finding is uncertain",
        "main.c:3:5: warning: global variable 'unusedGlobal' is never used [unused-global] "
        "[uncertain: degraded]",
    ]


def unevaluated_units(tmp_path: Path) -> tuple[Workspace, Unit, Unit]:
    """'a' has a declaration with an error; 'unusedGlobal' is named in code with an error."""
    ws = workspace(
        tmp_path,
        {"regs.h": HEADER, "main.c": MAIN, "task.c": "void task(void) { unusedGlobal = gap; }\n"},
    )
    invalid = member(ws.span("regs.h", "a"), "myType_t", attributes=(SymbolAttribute.INVALID,))
    unused = decl(ws.span("main.c", "unusedGlobal"), "unusedGlobal", SymbolKind.GLOBAL)
    hidden = decl(ws.span("main.c", "hidden"), "hidden", SymbolKind.STATIC)
    broken = Unit(
        diagnostics=(error(),),
        lost_mentions=(lost(ws.span("task.c", "unusedGlobal")),),
        main_file="task.c",
    )
    return ws, Unit(symbols=(invalid, unused, hidden)), broken


def test_symbols_that_could_not_be_evaluated_are_notes_after_the_findings(
    tmp_path: Path,
) -> None:
    ws, analyzed, broken = unevaluated_units(tmp_path)

    lines = render(ws, analyzed, broken).splitlines()

    assert lines[-6:] == [
        "main.c:4:12: warning: static variable 'hidden' is never used [unused-static] "
        "[uncertain: degraded]",
        "main.c:3:5: note: global variable 'unusedGlobal' could not be evaluated: "
        "code that may use it has an error [unused-global]",
        "task.c:1:19: note: 'unusedGlobal' may be used here, in code with an error",
        "regs.h:1:22: note: member 'a' of 'myType_t' could not be evaluated: "
        "its declaration has an error, such as an unknown type [unused-member]",
        "",
        "findings: 1 (certain: 0, uncertain: 1); not evaluated: 2",
    ]


def test_turkish_notes_name_the_symbols_that_could_not_be_evaluated(tmp_path: Path) -> None:
    ws, analyzed, broken = unevaluated_units(tmp_path)

    lines = render(ws, analyzed, broken, lang=Language.TR).splitlines()

    assert lines[-5:-2] == [
        "main.c:3:5: note: 'unusedGlobal' global değişkeni değerlendirilemedi: "
        "onu kullanıyor olabilecek kodda hata var [unused-global]",
        "task.c:1:19: note: 'unusedGlobal' burada, hatalı kodda kullanılıyor olabilir",
        "regs.h:1:22: note: 'myType_t' içindeki 'a' üyesi değerlendirilemedi: "
        "bildiriminde hata var (ör. türü tanınmıyor) [unused-member]",
    ]
    assert lines[-1].endswith("; değerlendirilemeyen: 2")


def test_symbols_that_could_not_be_evaluated_are_counted_without_findings(
    ws: Workspace,
) -> None:
    invalid = member(ws.span("regs.h", "a"), "myType_t", attributes=(SymbolAttribute.INVALID,))

    text = render(ws, Unit(symbols=(invalid,), diagnostics=(error(),)))

    assert text.splitlines()[-1] == "no findings; not evaluated: 1"


def test_unknown_rules_in_keep_markers_are_reported(ws: Workspace) -> None:
    warning = UnknownKeepRule(ws.path("main.c"), 3, "unused-globl")

    text = render(ws, unit(ws), unknown_keep_rules=(warning,))

    assert text.splitlines()[0] == "main.c:3: warning: unknown rule 'unused-globl' in zeroref:keep"


def test_findings_hidden_by_a_baseline_are_counted(ws: Workspace) -> None:
    text = render(ws, Unit(), hidden_by_baseline=4)

    assert text == "no findings\nknown findings hidden by the baseline: 4\n"


@pytest.mark.parametrize(
    ("lang", "line"),
    [
        (Language.EN, "report scope: included: main.c, regs.h; excluded: regs.h"),
        (Language.TR, "rapor kapsamı: dahil: main.c, regs.h; hariç: regs.h"),
    ],
)
def test_a_limited_report_names_its_scope_before_the_summary(
    ws: Workspace, lang: Language, line: str
) -> None:
    scope = report_scope(["main.c", "regs.h"], ["regs.h"], ws.root)

    text = render_scoped(ws, unit(ws), scope, lang)

    assert text.splitlines()[-2] == line


def test_a_scope_with_one_kind_of_path_names_only_that_kind(ws: Workspace) -> None:
    text = render_scoped(ws, Unit(), report_scope([], ["regs.h"], ws.root), Language.EN)

    assert text == "report scope: excluded: regs.h\nno findings\n"


def test_every_diagnostic_line_parses_as_gcc_output(ws: Workspace) -> None:
    problems = (UnitProblem(PROJECT, "Debug", ws.path("main.c"), (error(),)),)
    warning = UnknownKeepRule(ws.path("main.c"), 3, "nope")
    text = render(ws, unit(ws), lang=Language.TR, problems=problems, unknown_keep_rules=(warning,))
    summary_lines = {"", text.splitlines()[-1]}

    unparsed = [line for line in text.splitlines() if not GCC_LINE.match(line)]

    assert len(unparsed) == len(summary_lines) + 1
    assert all(line in summary_lines or "DEGRADED" in line for line in unparsed)


def test_paths_inside_the_root_are_relative_posix_paths(tmp_path: Path) -> None:
    formatter = PathFormatter(tmp_path)

    shown = formatter.format(os.path.normcase(os.path.join(tmp_path.resolve(), "src", "a.c")))

    assert shown == "src/a.c"


def test_paths_outside_the_root_stay_absolute(tmp_path: Path) -> None:
    outside = os.path.normcase(os.path.realpath(tmp_path.parent / "ti" / "device.h"))

    assert PathFormatter(tmp_path / "workspace").format(outside) == outside


CONFIGURATIONS = (
    AnalyzedConfiguration("cpu1", "CPU1_FLASH", ("CPU1_RAM", "CPU1_DEBUG")),
    AnalyzedConfiguration("cm", "CM_RAM", ()),
)


@pytest.mark.parametrize(
    ("lang", "line"),
    [
        (
            Language.EN,
            "build configuration of cpu1: CPU1_FLASH (not analyzed: CPU1_RAM, CPU1_DEBUG)",
        ),
        (
            Language.TR,
            "cpu1 derleme konfigürasyonu: CPU1_FLASH (analiz edilmeyen: CPU1_RAM, CPU1_DEBUG)",
        ),
    ],
)
def test_the_analyzed_configuration_of_a_project_with_others_is_named_first(
    ws: Workspace, lang: Language, line: str
) -> None:
    scope = report_scope([], ["regs.h"], ws.root)
    report = Report(run_analysis(ws, Unit(), scope=scope), ws.root, scope=scope)

    text = render_text(report, lang, CONFIGURATIONS)

    assert text.splitlines()[:2] == [line, render_scoped(ws, Unit(), scope, lang).splitlines()[0]]
    assert len(text.splitlines()) == len(("configuration", "scope", "totals"))
