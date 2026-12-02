"""Command-line interface."""

import argparse
import sys
import traceback
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import NoReturn

from zeroref import __version__
from zeroref.config.ccs_import import import_ccs_projects
from zeroref.config.ccs_render import render_config_toml
from zeroref.config.loader import CONFIG_FILE_NAME, load_config
from zeroref.errors import INTERNAL_ERROR_CODE, ConfigError, ExitCode, ZeroRefError

PROGRAM_NAME = "zeroref"
INIT_COMMAND = "init"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM_NAME,
        description="Find and remove unused and write-only symbols in TI C2000 C code.",
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM_NAME} {__version__}")
    parser.add_argument(
        "--debug", action="store_true", help="show a traceback when an internal error occurs"
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    init = commands.add_parser(
        INIT_COMMAND,
        help="create a configuration from CCS projects",
        description=f"Create {CONFIG_FILE_NAME} from the settings of CCS projects.",
    )
    init.add_argument(
        "--from-ccs",
        dest="ccs_paths",
        nargs="+",
        required=True,
        type=Path,
        metavar="PATH",
        help="CCS project folder, .cproject, .project or .projectspec file",
    )
    init.add_argument(
        "--output",
        type=Path,
        metavar="FILE",
        help=f"configuration file to write (default: {CONFIG_FILE_NAME} in the current folder); "
        "its folder must contain every project",
    )
    init.add_argument("--force", action="store_true", help="overwrite an existing file")
    return parser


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


def init_from_ccs(ccs_paths: Sequence[Path], output: Path | None, *, force: bool) -> int:
    """Write a configuration for the given CCS projects and report what needs attention."""
    output = (output or Path(CONFIG_FILE_NAME)).resolve()
    if output.exists() and not force:
        raise ConfigError(f"{output} already exists; use --force to overwrite it")
    projects = [project for path in ccs_paths for project in import_ccs_projects(path)]
    text = render_config_toml(projects, output.parent)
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


def _counted(count: int, noun: str) -> str:
    return f"{count} {noun}" if count == 1 else f"{count} {noun}s"


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    def run_command() -> int:
        if args.command == INIT_COMMAND:
            return init_from_ccs(args.ccs_paths, args.output, force=args.force)
        parser.print_help()
        return ExitCode.OK

    return run_guarded(run_command, debug=args.debug)


def entry() -> NoReturn:
    sys.exit(main())
