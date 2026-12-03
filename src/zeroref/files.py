"""Reading the files that the user's code is made of."""

from pathlib import Path

from zeroref.errors import SourceReadError


def read_source(path: str | Path) -> bytes:
    try:
        return Path(path).read_bytes()
    except OSError as error:
        raise SourceReadError(f"cannot read {path}: {error.strerror}") from error
