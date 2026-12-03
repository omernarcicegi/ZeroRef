import pytest

from zeroref.errors import ParseSetupError
from zeroref.frontend.clang_capi import CApi


class OldLibrary:
    """A libclang build that predates the operator kind functions."""


def test_missing_library_function_is_a_setup_error() -> None:
    with pytest.raises(ParseSetupError, match="clang_getCursorBinaryOperatorKind"):
        CApi(OldLibrary())
