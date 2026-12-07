"""Command-line interface."""

import argparse
import dataclasses
import io
import sys
import traceback
from collections.abc import Callable, Sequence
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import NoReturn

from zeroref import __version__
from zeroref.analysis.rules import (
    INCLUDE_OPTION,
    WHOLE_WORKSPACE,
    ReportScope,
    ScopePath,
    report_scope,
)
from zeroref.baseline import load_baseline, split_new, write_baseline
from zeroref.config.ccs_import import ConfigurationChooser, ImportedProject, import_ccs_projects
from zeroref.config.ccs_render import SOURCE_TREE_HEADER, render_config_toml
from zeroref.config.loader import CONFIG_FILE_NAME, load_config
from zeroref.config.products import (
    InstalledProduct,
    default_product_roots,
    find_installed_products,
    is_folder,
)
from zeroref.config.schema import WorkspaceConfig
from zeroref.config.source_init import scan_source_tree
from zeroref.errors import (
    INTERNAL_ERROR_CODE,
    BaselineError,
    ConfigError,
    ExitCode,
    ReportError,
    ZeroRefError,
)
from zeroref.i18n import MessageKey, translate
from zeroref.model import Core, Finding, Language
from zeroref.pipeline import AnalysisRun, run_analysis, worker_count
from zeroref.report import Report, degraded_line
from zeroref.report.html import SourceReader, render_html
from zeroref.report.text import render_text

PROGRAM_NAME = "zeroref"
INIT_COMMAND = "init"
ANALYZE_COMMAND = "analyze"
BASELINE_COMMAND = "baseline"
DEFAULT_REPORT_FOLDER = "zeroref-reports"
_REPORT_PREFIX = "zeroref-report_"
_REPORT_SUFFIX = ".html"
_REPORT_TIME = "%Y%m%d_%H%M%S"
_FIRST_REPEAT = 2  # the number of the second report written in the same second
DEFAULT_BASELINE = "zeroref-baseline.json"
_UTF8 = "utf-8"


class ReportFormat(StrEnum):
    TEXT = "text"
    HTML = "html"


class FailOn(StrEnum):
    ANY = "any"  # any finding, known to the baseline or not
    NEW = "new"  # findings that the baseline does not know
    NONE = "none"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM_NAME,
        description="Find and remove unused and write-only symbols in TI C2000 C code.",
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM_NAME} {__version__}")
    parser.add_argument("--debug", action="store_true", help=_DEBUG_HELP)
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    init = commands.add_parser(
        INIT_COMMAND,
        help="create a configuration from CCS projects or the source files",
        description=f"Create {CONFIG_FILE_NAME} from the settings of CCS projects or, "
        "without --from-ccs, from the C files of its folder.",
    )
    origin = init.add_mutually_exclusive_group()
    origin.add_argument(
        "--from-ccs",
        dest="ccs_paths",
        nargs="+",
        type=Path,
        metavar="PATH",
        help="CCS project folder, .cproject, .project or .projectspec file",
    )
    origin.add_argument(
        "--core",
        type=Core,
        choices=list(Core),
        default=Core.C28X,
        help="processor core of the source files when there is no CCS project (default: c28x)",
    )
    init.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help=f"configuration file to write (default: {CONFIG_FILE_NAME} in the current folder); "
        "its folder must contain every project and is the folder scanned without --from-ccs",
    )
    init.add_argument(
        "--product-root",
        dest="product_roots",
        action="append",
        type=Path,
        default=[],
        metavar="DIR",
        help="with --from-ccs, also search this folder for TI products such as C2000Ware, "
        "before the default ones (C:\\ti on Windows, ~/ti and /Applications/ti elsewhere); "
        "can be given more than once",
    )
    init.add_argument(
        "--configuration",
        dest="configurations",
        action="append",
        default=[],
        metavar="NAME",
        help="with --from-ccs, the build configuration to analyze of a project with more "
        "than one; give it once for each such project, by a name that only that project's "
        "configurations have. Without it, init takes the first of configurations that "
        "build alike and asks on a terminal which of differing ones to analyze",
    )
    init.add_argument("--force", action="store_true", help="overwrite an existing file")
    _add_analyze_parser(commands)
    _add_baseline_parser(commands)
    return parser


_DEBUG_HELP = "show a traceback when an internal error occurs"


def _add_analyze_parser(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    analyze = commands.add_parser(
        ANALYZE_COMMAND,
        help="report unused and write-only symbols",
        description="Report unused and write-only symbols of the workspace.",
    )
    _add_common_options(analyze)
    analyze.add_argument(
        "--format",
        type=ReportFormat,
        choices=list(ReportFormat),
        default=ReportFormat.TEXT,
        help="compiler-style text or a self-contained HTML page (default: text)",
    )
    analyze.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help=f"file to write the report to (default: standard output for text; for html, "
        f"{DEFAULT_REPORT_FOLDER}/{_REPORT_PREFIX}YYYYMMDD_HHMMSS{_REPORT_SUFFIX} "
        f"in local time)",
    )
    analyze.add_argument(
        "--lang",
        type=Language,
        choices=list(Language),
        help="language of the report (default: general.language of the configuration)",
    )
    analyze.add_argument(
        "--fail-on",
        type=FailOn,
        choices=list(FailOn),
        help="findings that make the exit code 1 (default: new with a baseline, else any)",
    )
    analyze.add_argument(
        "--baseline",
        type=Path,
        metavar="FILE",
        help="known findings to leave out of the report (default: baseline of the configuration)",
    )
    analyze.add_argument(
        "--include",
        action="append",
        default=[],
        metavar="PATH",
        help="report only symbols defined in this folder or file, or in paths matching this "
        "glob; relative to the working directory, can be given more than once",
    )
    analyze.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="PATH",
        help="do not report symbols defined in this folder, file or glob. Its files are still "
        f"read, so a use there still counts; to not read them at all, use exclude in "
        f"{CONFIG_FILE_NAME}. Can be given more than once",
    )


def _add_baseline_parser(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    baseline = commands.add_parser(
        BASELINE_COMMAND,
        help="record the current findings as known",
        description="Record the current findings, so that only new ones fail a build.",
    )
    _add_common_options(baseline)
    baseline.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help=f"file to write (default: baseline of the configuration, "
        f"else {DEFAULT_BASELINE} next to it)",
    )


def _add_common_options(command: argparse.ArgumentParser) -> None:
    command.add_argument(
        "--config",
        type=Path,
        default=Path(CONFIG_FILE_NAME),
        metavar="FILE",
        help=f"workspace configuration (default: {CONFIG_FILE_NAME})",
    )
    command.add_argument(
        "--jobs",
        type=_non_negative,
        metavar="N",
        help="worker processes; 0 means one per processor (default: general.jobs)",
    )
    # SUPPRESS keeps a --debug given before the command from being reset here.
    command.add_argument(
        "--debug", action="store_true", default=argparse.SUPPRESS, help=_DEBUG_HELP
    )


def _non_negative(text: str) -> int:
    try:
        value = int(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"not a number: {text}") from error
    if value < 0:
        raise argparse.ArgumentTypeError(f"must not be negative: {text}")
    return value


def run_guarded(command: Callable[[], int], *, debug: bool) -> int:
    """Run a command, turning any failure into a one-line message and exit code 2."""
    try:
        return command()
    except ZeroRefError as error:
        print(f"error: {error.message} [{error.code}]", file=sys.stderr)
    # The CLI boundary is the one place that must catch everything: users get a
    # short message and an error code, never a traceback unless they ask for it.
    except Exception as error:
        if debug:
            traceback.print_exc()
        # The type tells what failed; the message may hold internal details.
        print(
            f"error: internal error ({type(error).__name__}); "
            f"rerun with --debug for details [{INTERNAL_ERROR_CODE}]",
            file=sys.stderr,
        )
    return ExitCode.ERROR


def init_workspace(args: argparse.Namespace) -> int:
    """Write a configuration for CCS projects or the source tree and report what needs attention."""
    if args.product_roots and not args.ccs_paths:
        raise ConfigError("--product-root is only used with --from-ccs")
    if args.configurations and not args.ccs_paths:
        raise ConfigError("--configuration is only used with --from-ccs")
    for root in args.product_roots:
        if not is_folder(root):
            raise ConfigError(f"--product-root {root} is not a folder")
    output: Path = (args.output or Path(CONFIG_FILE_NAME)).resolve()
    if output.exists() and not args.force:
        raise ConfigError(f"{output} already exists; use --force to overwrite it")
    if args.ccs_paths:
        installed = _installed_products(args.product_roots)
        choose = _configuration_chooser(args.configurations)
        projects = [
            project
            for path in args.ccs_paths
            for project in import_ccs_projects(path, installed, choose=choose)
        ]
        _warn_unused_configuration_names(args.configurations, projects)
        text = render_config_toml(projects, output.parent)
    else:
        projects = [scan_source_tree(output.parent, args.core)]
        text = render_config_toml(projects, output.parent, header=SOURCE_TREE_HEADER)
    for project in projects:
        for warning in project.warnings:
            print(f"warning: {project.name}: {warning}", file=sys.stderr)
    try:
        output.write_text(text, encoding="utf-8", newline="\n")
    except OSError as error:
        raise ConfigError(f"cannot write {output}: {error.strerror}") from error
    configuration_count = sum(len(project.configurations) for project in projects)
    print(
        f"wrote {output} with {_counted(len(projects), 'project')} "
        f"and {_counted(configuration_count, 'build configuration')}"
    )
    try:
        load_config(output)
    except ConfigError as error:
        print(
            f"note: edit the configuration before the first run:\n{error.message}", file=sys.stderr
        )
    return ExitCode.OK


def _configuration_chooser(wanted: Sequence[str]) -> ConfigurationChooser:
    """Pick the configuration that --configuration names among a project's differing ones."""

    def choose(project: str, names: tuple[str, ...], *, alike: bool) -> str | None:
        named = [name for name in names if name in wanted]
        if len(named) > 1:
            raise ConfigError(
                f"{project}: more than one --configuration names one of its build "
                f"configurations ({', '.join(named)})"
            )
        if named:
            return named[0]
        if alike:
            return None
        if sys.stdin.isatty():
            return _ask_configuration(project, names)
        raise ConfigError(
            f"{project}: its build configurations differ ({', '.join(names)}); "
            "choose the one to analyze with --configuration NAME"
        )

    return choose


def _ask_configuration(project: str, names: tuple[str, ...]) -> str:
    """Ask on the terminal for a configuration, by its number or its name."""
    print(
        f"{project}: the build configurations differ. Which one should be analyzed?",
        file=sys.stderr,
    )
    for number, name in enumerate(names, start=1):
        print(f"  {number}) {name}", file=sys.stderr)
    while True:
        print(f"choice [1-{len(names)}]: ", end="", file=sys.stderr, flush=True)
        line = sys.stdin.readline()
        if not line:
            raise ConfigError(f"{project}: no build configuration was chosen")
        answer = line.strip()
        if answer in names:
            return answer
        if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(names):
            return names[int(answer) - 1]


def _warn_unused_configuration_names(
    wanted: Sequence[str], projects: Sequence[ImportedProject]
) -> None:
    known = {item.name for project in projects for item in project.configurations}
    for name in dict.fromkeys(wanted):
        if name not in known:
            print(
                f"warning: --configuration {name} names no build configuration "
                "of the imported projects",
                file=sys.stderr,
            )


def _installed_products(extra_roots: Sequence[Path]) -> tuple[InstalledProduct, ...]:
    """Find the TI products CCS projects may use, as CCS would, and say what was found."""
    roots = [*extra_roots, *default_product_roots()]
    installed = find_installed_products(roots)
    for product in installed:
        print(f"found {product.name} {product.version} in {product.root}")
    if not installed:
        print(f"no TI products found in {', '.join(str(root) for root in roots)}")
    return installed


def analyze_workspace(args: argparse.Namespace) -> int:
    """Report the findings of the workspace; the exit code follows --fail-on."""
    config = load_config(args.config)
    lang: Language = args.lang or config.general.language
    baseline_path: Path | None = args.baseline or config.baseline
    fail_on: FailOn = args.fail_on or (FailOn.NEW if baseline_path else FailOn.ANY)
    if fail_on is FailOn.NEW and baseline_path is None:
        raise BaselineError(
            "--fail-on new needs a baseline: pass --baseline or set baseline in "
            f"{CONFIG_FILE_NAME}; create one with 'zeroref {BASELINE_COMMAND}'"
        )
    # The baseline and the scope are read first, so that a mistake fails before a long analysis.
    baseline = load_baseline(baseline_path) if baseline_path else None
    scope = report_scope(args.include, args.exclude, Path.cwd())
    run = _run(config, args.jobs, scope)
    _check_scope_paths(run.empty_scope_paths)
    findings: list[Finding] = list(run.result.findings)
    new, known = split_new(findings, baseline, config.root) if baseline else (findings, [])
    report = Report(
        result=dataclasses.replace(run.result, findings=tuple(new)),
        root=config.root,
        hidden_by_baseline=len(known),
        unknown_keep_rules=run.unknown_keep_rules,
        scope=scope,
    )
    if args.format is ReportFormat.HTML:
        sources = SourceReader(config.general.fallback_encoding)
        html = render_html(report, run.summary, sources, lang)
        _deliver(html, args.output or _new_html_report(), lang)
    else:
        _deliver(render_text(report, lang, run.summary.configurations), args.output, lang)
    failing = {FailOn.ANY: findings, FailOn.NEW: new, FailOn.NONE: []}[fail_on]
    return ExitCode.FINDINGS if failing else ExitCode.OK


def _check_scope_paths(empty: Sequence[ScopePath]) -> None:
    """Fail on an included path without symbols, which would report nothing; warn on others."""
    message = "{option} {given}: no symbol of the analysis is defined there"
    for item in empty:
        if item.option == INCLUDE_OPTION:
            raise ConfigError(message.format(option=item.option, given=item.given))
    for item in empty:
        print(f"warning: {message.format(option=item.option, given=item.given)}", file=sys.stderr)


def default_html_report(now: datetime, directory: Path) -> Path:
    """A new, empty report file in ``directory``, named by ``now``.

    The file is created here, numbered if a report of that second exists, so
    that two runs in the same second never write the same file.
    """
    stem = f"{_REPORT_PREFIX}{now.strftime(_REPORT_TIME)}"
    candidate = directory / f"{stem}{_REPORT_SUFFIX}"
    number = _FIRST_REPEAT
    while True:
        try:
            candidate.touch(exist_ok=False)
        except FileExistsError:
            candidate = directory / f"{stem}_{number}{_REPORT_SUFFIX}"
            number += 1
        else:
            return candidate


def _new_html_report() -> Path:
    folder = Path(DEFAULT_REPORT_FOLDER)
    try:
        folder.mkdir(exist_ok=True)
        return default_html_report(datetime.now().astimezone(), folder)
    except OSError as error:
        raise ReportError(
            f"cannot create a report in {folder.resolve()}: {error.strerror}"
        ) from error


def record_baseline(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    lang = config.general.language
    output: Path = args.output or config.baseline or args.config.resolve().parent / DEFAULT_BASELINE
    run = _run(config, args.jobs)
    if run.result.degraded:
        print(degraded_line(Report(run.result, config.root), lang), file=sys.stderr)
    write_baseline(run.result.findings, output, config.root)
    message = translate(
        MessageKey.BASELINE_WRITTEN,
        lang,
        path=str(output.resolve()),
        count=len(run.result.findings),
    )
    print(message)
    return ExitCode.OK


def _run(
    config: WorkspaceConfig, jobs: int | None, scope: ReportScope = WHOLE_WORKSPACE
) -> AnalysisRun:
    workers = worker_count(config.general.jobs if jobs is None else jobs)
    return run_analysis(config, workers=workers, scope=scope)


def _deliver(report: str, output: Path | None, lang: Language) -> None:
    """Print the report, or write it to ``output`` and say where it went."""
    if output is None:
        sys.stdout.write(report)
        return
    try:
        output.write_text(report, encoding=_UTF8, newline="\n")
    except OSError as error:
        raise ReportError(f"cannot write {output}: {error.strerror}") from error
    print(translate(MessageKey.REPORT_WRITTEN, lang, path=str(output.resolve())))


def _counted(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def main(argv: Sequence[str] | None = None) -> int:
    _use_utf8_output()
    parser = build_parser()
    args = parser.parse_args(argv)

    def run_command() -> int:
        if args.command == INIT_COMMAND:
            return init_workspace(args)
        if args.command == ANALYZE_COMMAND:
            return analyze_workspace(args)
        if args.command == BASELINE_COMMAND:
            return record_baseline(args)
        parser.print_help()
        return ExitCode.OK

    return run_guarded(run_command, debug=args.debug)


def _use_utf8_output() -> None:
    # Windows consoles and pipes default to a code page without Turkish letters.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding=_UTF8)


def entry() -> NoReturn:
    sys.exit(main())
