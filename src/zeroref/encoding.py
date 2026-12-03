"""Decoding of source text for display. Analysis and edits work on bytes and never decode."""

_UTF8 = "utf-8-sig"
_REPLACE = "replace"


def decode_for_display(raw: bytes, fallback_encoding: str) -> str:
    """Decode as UTF-8, or as a whole in the fallback encoding when the file is not UTF-8."""
    try:
        return raw.decode(_UTF8)
    except UnicodeDecodeError:
        # Some bytes have no character in single-byte encodings such as Windows-1254.
        return raw.decode(fallback_encoding, errors=_REPLACE)
