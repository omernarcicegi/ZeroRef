"""Download the pinned C2000Ware corpus into the local cache.

This test helper needs network access; the zeroref tool itself never does.
"""

import argparse
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCK_FILE = Path(__file__).resolve().parent / "corpus.lock.toml"
DEFAULT_DESTINATION = REPO_ROOT / ".corpus-cache" / "c2000ware-core-sdk"

EXIT_OK = 0
EXIT_ERROR = 2
GIT_SUCCESS = 0
GIT_NOT_FOUND = 1


@dataclass(frozen=True, slots=True)
class CorpusLock:
    repository: str
    commit: str
    sparse_paths: tuple[str, ...]


class CorpusFetchError(Exception):
    """Raised when the corpus cannot be fetched or verified."""


def load_lock(path: Path) -> CorpusLock:
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    return CorpusLock(
        repository=data["repository"],
        commit=data["commit"],
        sparse_paths=tuple(data["sparse_paths"]),
    )


def git(
    destination: Path, *args: str, allowed_codes: frozenset[int] = frozenset({GIT_SUCCESS})
) -> str:
    result = subprocess.run(
        ["git", "-C", str(destination), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in allowed_codes:
        raise CorpusFetchError(f"git {args[0]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def current_commit(destination: Path) -> str | None:
    if not (destination / ".git").is_dir():
        return None
    head = git(
        destination,
        "rev-parse",
        "--verify",
        "--quiet",
        "HEAD",
        allowed_codes=frozenset({GIT_SUCCESS, GIT_NOT_FOUND}),
    )
    return head or None


def is_up_to_date(destination: Path, lock: CorpusLock) -> bool:
    if current_commit(destination) != lock.commit:
        return False
    sparse = git(destination, "sparse-checkout", "list").splitlines()
    return sorted(sparse) == sorted(lock.sparse_paths)


def fetch(destination: Path, lock: CorpusLock) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    if (destination / ".git").is_dir():
        git(destination, "remote", "set-url", "origin", lock.repository)
    else:
        git(destination, "init", "-q")
        git(destination, "remote", "add", "origin", lock.repository)
    git(destination, "sparse-checkout", "set", *lock.sparse_paths)
    git(destination, "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", lock.commit)
    git(destination, "checkout", "-q", "--detach", "FETCH_HEAD")
    checked_out = current_commit(destination)
    if checked_out != lock.commit:
        raise CorpusFetchError(f"checked out {checked_out}, expected {lock.commit}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DESTINATION, help="cache directory")
    args = parser.parse_args(argv)
    lock = load_lock(LOCK_FILE)
    try:
        if is_up_to_date(args.dest, lock):
            print(f"corpus already at {lock.commit[:12]} in {args.dest}")
            return EXIT_OK
        fetch(args.dest, lock)
    except CorpusFetchError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_ERROR
    print(f"corpus fetched at {lock.commit[:12]} into {args.dest}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
