import dataclasses
import re
from importlib.metadata import metadata
from pathlib import Path

import pytest

from tests.builders import (
    PROJECT,
    Unit,
    Workspace,
    decl,
    error,
    member,
    ref,
    run_analysis,
    workspace,
)
from zeroref import __version__
from zeroref.analysis.rules import WHOLE_WORKSPACE, ReportScope, report_scope
from zeroref.errors import SourceReadError
from zeroref.index import UnitProblem
from zeroref.model import AccessKind, Language, SymbolAttribute, SymbolKind
from zeroref.report import AnalyzedConfiguration, Report, RunSummary
from zeroref.report.html import SourceReader, render_html
from zeroref.suppression import UnknownKeepRule

MAIN = """\
    // Shown as text: </script><script>alert(1)</script>
    int unusedGlobal;
    volatile int written;
    void run(void)
    {
        written = 1;
    }
"""
SUMMARY = RunSummary(
    projects=2,
    configurations=(
        AnalyzedConfiguration("app", "Debug", ("Release",)),
        AnalyzedConfiguration("boot", "RAM", ()),
    ),
    translation_units=3,
)
FALLBACK = "cp1254"


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return workspace(tmp_path, {"main.c": MAIN})


def unit(ws: Workspace) -> Unit:
    unused = decl(ws.span("main.c", "unusedGlobal"), "unusedGlobal", SymbolKind.GLOBAL)
    written = decl(
        ws.span("main.c", "written"),
        "written",
        SymbolKind.GLOBAL,
        attributes=(SymbolAttribute.VOLATILE,),
    )
    return Unit(
        symbols=(unused, written),
        references=(ref(written, AccessKind.WRITE, ws.span("main.c", "written", 2)),),
    )


def render(
    ws: Workspace,
    *units: Unit,
    lang: Language = Language.EN,
    problems: tuple[UnitProblem, ...] = (),
    unknown_keep_rules: tuple[UnknownKeepRule, ...] = (),
    scope: ReportScope = WHOLE_WORKSPACE,
) -> str:
    result = run_analysis(ws, *units, problems=problems, scope=scope)
    report = Report(result, ws.root, 0, unknown_keep_rules, scope)
    return render_html(report, SUMMARY, SourceReader(FALLBACK), lang)


def test_report_is_a_single_file_without_external_references(ws: Workspace) -> None:
    html = render(ws, unit(ws))

    assert "http://" not in html
    assert "https://" not in html
    assert not re.search(r"\b(?:src|href)\s*=", html)


def test_source_text_that_looks_like_markup_is_escaped(ws: Workspace) -> None:
    html = render(ws, unit(ws))

    assert "&lt;/script&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert html.count("<script") == OWN_SCRIPTS


def test_two_runs_give_the_same_bytes(ws: Workspace) -> None:
    assert render(ws, unit(ws)) == render(ws, unit(ws))


def test_each_finding_shows_its_message_tags_and_source(ws: Workspace) -> None:
    html = render(ws, unit(ws))

    assert "global variable &#39;unusedGlobal&#39; is never used" in html
    assert "write-only-global" in html
    assert "volatile" in html
    assert re.search(r"<span class=\"number\">2</span><span class=\"code\">int unusedGlobal;", html)


def test_a_certain_finding_shows_its_risks_as_the_text_report_does(ws: Workspace) -> None:
    html = render(ws, unit(ws))

    assert '<span class="tag">certain</span>' in html
    assert '<span class="tag caution">risk: volatile</span>' in html


@pytest.mark.parametrize(
    ("lang", "uncertain", "removal"),
    [
        (Language.EN, "uncertain: degraded", ("automatic", "manual")),
        (Language.TR, "belirsiz: degraded", ("otomatik", "elle")),
    ],
)
def test_an_uncertain_finding_names_its_reasons_and_no_way_to_remove_it(
    ws: Workspace, lang: Language, uncertain: str, removal: tuple[str, ...]
) -> None:
    problems = (UnitProblem(PROJECT, "Debug", ws.path("other.c"), (), "file is locked"),)

    html = render(ws, unit(ws), lang=lang, problems=problems)

    assert f'<span class="tag caution">{uncertain}</span>' in html
    assert [label for label in removal if f">{label}<" in html] == []


def test_write_only_findings_list_their_writes(ws: Workspace) -> None:
    html = render(ws, unit(ws))

    assert "main.c:6:5" in html
    assert "written = 1;" in html


def test_findings_carry_the_values_that_the_filters_select(ws: Workspace) -> None:
    html = render(ws, unit(ws))

    assert 'data-rule="unused-global"' in html
    assert 'data-confidence="certain"' in html
    assert 'data-risks=" volatile "' in html
    assert 'data-file="main.c"' in html
    for name in ("rule", "confidence", "risks", "file"):
        assert f'data-filter="{name}"' in html


def test_report_shows_the_version_and_the_inputs(ws: Workspace) -> None:
    html = render(ws, unit(ws))

    assert __version__ in html
    assert re.search(r"Translation units</dt>\s*<dd>3</dd>", html)


@pytest.mark.parametrize(
    ("lang", "title"), [(Language.EN, "ZeroRef report"), (Language.TR, "ZeroRef raporu")]
)
def test_the_heading_is_the_logo_and_still_reads_as_the_report_title(
    ws: Workspace, lang: Language, title: str
) -> None:
    html = render(ws, unit(ws), lang=lang)

    heading = re.search(r'<h1 class="logo">(.*?)</h1>', html, re.DOTALL)
    wordmark = re.search(r'<span class="wordmark" aria-hidden="true">(.*)</span>\s*<span', html)

    assert heading is not None
    assert wordmark is not None
    assert f"<title>{title}</title>" in html
    assert '<svg class="mark" viewBox="0 0 22 32" aria-hidden="true">' in heading.group(1)
    assert re.sub(r"<[^>]*>", "", wordmark.group(1)) == "&lt;ZeroRef/&gt;"
    assert f'<span class="visually-hidden">{title}</span>' in heading.group(1)


@pytest.mark.parametrize(
    ("lang", "label"), [(Language.EN, "Developed by "), (Language.TR, "Geliştiren: ")]
)
def test_report_names_the_developer_under_the_title(
    ws: Workspace, lang: Language, label: str
) -> None:
    html = render(ws, unit(ws), lang=lang)

    developer = f"{label}{metadata('zeroref')['Author']}"
    assert html.index("</h1>") < html.index(developer) < html.index('<dl class="inputs">')


@pytest.mark.parametrize(
    ("lang", "names"),
    [
        (
            Language.EN,
            "Build configurations</dt>\n  <dd>app: Debug (not analyzed: Release)<br>boot: RAM",
        ),
        (
            Language.TR,
            "konfigürasyonları</dt>\n  <dd>app: Debug (analiz edilmeyen: Release)<br>boot: RAM",
        ),
    ],
)
def test_report_names_the_analyzed_configurations(
    ws: Workspace, lang: Language, names: str
) -> None:
    assert f"{names}</dd>" in render(ws, unit(ws), lang=lang)


def test_turkish_report(ws: Workspace) -> None:
    html = render(ws, unit(ws), lang=Language.TR)

    assert '<html lang="tr">' in html
    assert "&#39;unusedGlobal&#39; global değişkeni hiç kullanılmıyor" in html
    assert "Derleme birimleri" in html


def test_degraded_report_lists_the_parse_errors(ws: Workspace) -> None:
    problems = (UnitProblem(PROJECT, "Debug", ws.path("main.c"), (error(),)),)
    warning = UnknownKeepRule(ws.path("main.c"), 2, "nope")

    html = render(ws, unit(ws), problems=problems, unknown_keep_rules=(warning,))

    assert "main.c: fatal error: &#39;board.h&#39; file not found" in html
    assert "main.c:2: warning: unknown rule &#39;nope&#39; in zeroref:keep" in html
    assert "DEGRADED" in html


def test_a_limited_report_names_its_scope_with_the_totals(ws: Workspace) -> None:
    html = render(ws, unit(ws), scope=report_scope(["main.c"], [], ws.root))

    assert re.search(r'<ul class="totals">\s*<li>report scope: included: main.c</li>', html)


OWN_SCRIPTS = 2  # the filters and the theme button
THEME_BUTTON = re.compile(
    r'<button id="theme" class="theme" type="button"([^>]*)>(.*?)</button>', re.DOTALL
)
THEME_ICON = re.compile(r'<svg class="(\w+)" viewBox="0 0 24 24" aria-hidden="true">')
DARK_COLORS = re.compile(r"\{\s*color-scheme: dark;([^}]*)\}")


@pytest.mark.parametrize(
    ("lang", "light", "dark"),
    [
        (Language.EN, "Switch to light theme", "Switch to dark theme"),
        (Language.TR, "Açık temaya geç", "Koyu temaya geç"),
    ],
)
def test_the_theme_button_is_an_icon_named_by_both_themes_and_hidden_until_its_script_runs(
    ws: Workspace, lang: Language, light: str, dark: str
) -> None:
    # The script shows the icon and the name of the theme a click switches to;
    # without scripts the report still follows the theme of the system.
    html = render(ws, unit(ws), lang=lang)

    button = THEME_BUTTON.search(html)

    assert button is not None
    # The button's own display rule would otherwise show it despite hidden.
    assert ".theme[hidden] { display: none; }" in html
    attributes, content = button.groups()
    assert attributes == (
        f' data-light="{light}" data-dark="{dark}" aria-label="{dark}" title="{dark}" hidden'
    )
    assert THEME_ICON.findall(content) == ["sun", "moon"]
    assert re.sub(r"<[^>]*>", "", content).strip() == ""


def test_the_theme_switch_animates_only_when_motion_is_welcome(ws: Workspace) -> None:
    # The page has no JavaScript test runner; the script's behavior was
    # checked in a browser, and this pins the guard that skips the animation.
    html = render(ws, Unit())

    assert 'var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");' in html
    assert re.search(
        r"if \(reducedMotion\.matches \|\| !document\.startViewTransition\) \{\s*"
        r"switchTheme\(\);\s*return;\s*\}",
        html,
    )


def test_a_report_without_findings_has_the_theme_button_and_its_script(ws: Workspace) -> None:
    html = render(ws, Unit())

    assert THEME_BUTTON.search(html) is not None
    assert 'getElementById("theme")' in html


def test_the_button_and_the_system_give_the_same_dark_colors(ws: Workspace) -> None:
    html = render(ws, unit(ws))

    system, chosen = DARK_COLORS.findall(html)

    assert '@media (prefers-color-scheme: dark) {\n  :root:not([data-theme="light"]) {' in html
    assert ':root[data-theme="dark"] {' in html
    assert system.split() == chosen.split()


def test_parse_diagnostics_are_in_a_folded_section_with_their_count(ws: Workspace) -> None:
    html = render(ws, Unit(diagnostics=(error(),)))

    block = re.search(
        r'<details class="diagnostics-block"([^>]*)>\s*<summary>([^<]*)</summary>', html
    )
    assert block is not None
    assert (block.group(1), block.group(2)) == ("", "Errors and warnings (1)")
    assert "fatal error: &#39;board.h&#39; file not found" in html


def test_turkish_section_of_parse_diagnostics(ws: Workspace) -> None:
    html = render(
        ws, Unit(diagnostics=(error(), error("'pins.h' file not found"))), lang=Language.TR
    )

    assert "<summary>Hatalar ve uyarılar (2)</summary>" in html


def test_symbols_that_could_not_be_evaluated_are_in_a_folded_section(ws: Workspace) -> None:
    invalid = decl(
        ws.span("main.c", "unusedGlobal"),
        "unusedGlobal",
        SymbolKind.GLOBAL,
        attributes=(SymbolAttribute.INVALID,),
    )

    html = render(ws, Unit(symbols=(invalid,), diagnostics=(error(),)))

    assert re.search(
        r'<details class="unevaluated">\s*<summary>Symbols that could not be evaluated \(1\)'
        r"</summary>",
        html,
    )
    assert "main.c:2:5: note: global variable &#39;unusedGlobal&#39; could not be evaluated" in html


def test_a_report_without_symbols_that_could_not_be_evaluated_has_no_such_section(
    ws: Workspace,
) -> None:
    assert "<details" not in render(ws, unit(ws))


def test_turkish_section_of_symbols_that_could_not_be_evaluated(ws: Workspace) -> None:
    invalid = member(ws.span("main.c", "written"), "T", attributes=(SymbolAttribute.INVALID,))

    html = render(ws, Unit(symbols=(invalid,), diagnostics=(error(),)), lang=Language.TR)

    assert "<summary>Değerlendirilemeyen semboller (1)</summary>" in html


def test_snippets_of_files_in_the_fallback_encoding_read_correctly(ws: Workspace) -> None:
    (ws.root / "main.c").write_bytes("// sayaç değeri\nint unusedGlobal;\n".encode("cp1254"))
    unused = decl(ws.span("main.c", "unusedGlobal"), "unusedGlobal", SymbolKind.GLOBAL)

    html = render(ws, Unit(symbols=(unused,)))

    assert "sayaç değeri" in html


def test_snippets_count_lines_by_newlines_only(ws: Workspace) -> None:
    # A form feed is a line break for str.splitlines but not for a compiler.
    (ws.root / "main.c").write_bytes(b"/* page\x0c */\r\nint unusedGlobal;\r\n")
    unused = decl(ws.span("main.c", "unusedGlobal"), "unusedGlobal", SymbolKind.GLOBAL)

    html = render(ws, Unit(symbols=(unused,)))

    assert re.search(
        r"<span class=\"number\">2</span><span class=\"code\">int unusedGlobal;<", html
    )


def test_an_unreadable_source_file_is_named_in_the_error(tmp_path: Path) -> None:
    missing = tmp_path / "gone.c"

    with pytest.raises(SourceReadError, match=r"gone\.c"):
        SourceReader(FALLBACK).lines(str(missing))


def test_a_lone_carriage_return_ends_a_line_as_for_the_compiler(tmp_path: Path) -> None:
    path = tmp_path / "old_mac.c"
    path.write_bytes(b"int a;\rint b;\r\nint c;\n")

    assert SourceReader(FALLBACK).lines(str(path))[:3] == ["int a;", "int b;", "int c;"]


def test_a_write_past_the_end_of_a_changed_file_shows_no_text(ws: Workspace) -> None:
    finding = run_analysis(ws, unit(ws)).findings[-1]
    write = finding.related[0]
    beyond = dataclasses.replace(write, start=dataclasses.replace(write.start, line=99))
    result = run_analysis(ws, unit(ws))
    moved = dataclasses.replace(result, findings=(dataclasses.replace(finding, related=(beyond,)),))

    html = render_html(Report(moved, ws.root), SUMMARY, SourceReader(FALLBACK), Language.EN)

    assert "main.c:99:5" in html
