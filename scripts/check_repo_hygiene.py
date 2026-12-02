"""Fail when tracked paths, tracked file contents or commit metadata contain material
that must not be published (tool attribution text or local-only planning files)."""

import argparse
import codecs
import re
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

# Patterns are ROT13-encoded so this file never matches its own scan and does not
# spell out the names of local-only files.
_ENCODED_FORBIDDEN_WORDS = ("pynhqr", "naguebcvp", "pb-nhguberq-ol")
_ENCODED_LOCAL_ONLY_PATHS = (
    "Ersreraprf/",
    "fcvxrf/",
    ".pynhqr/",
    "ceq.zq",
    "cyna.zq",
    "PYNHQR.zq",
)

FORBIDDEN_WORDS = tuple(codecs.decode(word, "rot13") for word in _ENCODED_FORBIDDEN_WORDS)
LOCAL_ONLY_PATHS = tuple(codecs.decode(path, "rot13") for path in _ENCODED_LOCAL_ONLY_PATHS)
FORBIDDEN_PATTERN = "|".join(re.escape(word) for word in FORBIDDEN_WORDS)
FORBIDDEN_REGEX = re.compile(FORBIDDEN_PATTERN, re.IGNORECASE)

EXIT_CLEAN = 0
EXIT_VIOLATIONS = 1
EXIT_ERROR = 2

GIT_SUCCESS = 0
GIT_NO_MATCH = 1
FIELD_SEPARATOR = "\x00"
RECORD_SEPARATOR = "\x1e"
SHORT_HASH_LENGTH = 12


class HygieneCheckError(Exception):
    """Raised when the repository cannot be inspected."""


def run_git(
    repo: Path, *args: str, allowed_codes: frozenset[int] = frozenset({GIT_SUCCESS})
) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=repo,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as error:
        raise HygieneCheckError(f"cannot run git in {repo}: {error}") from error
    if result.returncode not in allowed_codes:
        raise HygieneCheckError(f"git {args[0]} failed in {repo}: {result.stderr.strip()}")
    return result.stdout


def is_local_only(path: str) -> bool:
    parts = path.split("/")
    for entry in LOCAL_ONLY_PATHS:
        if entry.endswith("/"):
            if entry.rstrip("/") in parts[:-1]:
                return True
        elif parts[-1] == entry:
            return True
    return False


def find_path_violations(repo: Path) -> list[str]:
    tracked = run_git(repo, "ls-files", "-z").split(FIELD_SEPARATOR)
    return [
        f"{path}: local-only or forbidden path is tracked"
        for path in tracked
        if path and (is_local_only(path) or FORBIDDEN_REGEX.search(path))
    ]


def find_content_violations(repo: Path) -> list[str]:
    matches = run_git(
        repo,
        "grep",
        "--cached",
        "-I",
        "-n",
        "-i",
        "-E",
        FORBIDDEN_PATTERN,
        allowed_codes=frozenset({GIT_SUCCESS, GIT_NO_MATCH}),
    )
    return [f"{line}: forbidden text in tracked file" for line in matches.splitlines() if line]


def find_commit_violations(repo: Path) -> list[str]:
    head = run_git(
        repo,
        "rev-parse",
        "--verify",
        "--quiet",
        "HEAD",
        allowed_codes=frozenset({GIT_SUCCESS, GIT_NO_MATCH}),
    )
    if not head:
        return []
    log = run_git(repo, "log", "--format=%H%x00%an%x00%ae%x00%cn%x00%ce%x00%B%x1e")
    violations = []
    for record in log.split(RECORD_SEPARATOR):
        commit_hash, _, metadata = record.strip().partition(FIELD_SEPARATOR)
        if commit_hash and FORBIDDEN_REGEX.search(metadata):
            short_hash = commit_hash[:SHORT_HASH_LENGTH]
            violations.append(f"commit {short_hash}: forbidden text in message or author")
    return violations


def collect_violations(repo: Path) -> list[str]:
    run_git(repo, "rev-parse", "--git-dir")
    return [
        *find_path_violations(repo),
        *find_content_violations(repo),
        *find_commit_violations(repo),
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="repository to check")
    args = parser.parse_args(argv)
    try:
        violations = collect_violations(args.repo)
    except HygieneCheckError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_ERROR
    for violation in violations:
        print(violation)
    if violations:
        print(f"{len(violations)} hygiene violation(s) found")
        return EXIT_VIOLATIONS
    print("repository hygiene check passed")
    return EXIT_CLEAN


if __name__ == "__main__":
    sys.exit(main())
