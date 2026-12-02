"""Command-line interface."""

import argparse
import sys
import traceback
from collections.abc import Callable, Sequence
from typing import NoReturn

from zeroref import __version__
from zeroref.errors import INTERNAL_ERROR_CODE, ExitCode, ZeroRefError

PROGRAM_NAME = "zeroref"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=PROGRAM_NAME,
        description="Find and remove unused and write-only symbols in TI C2000 C code.",
    )
    parser.add_argument("--version", action="version", version=f"{PROGRAM_NAME} {__version__}")
    parser.add_argument(
        "--debug", action="store_true", help="show a traceback when an internal error occurs"
    )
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    def show_help() -> int:
        parser.print_help()
        return ExitCode.OK

    return run_guarded(show_help, debug=args.debug)


def entry() -> NoReturn:
    sys.exit(main())
