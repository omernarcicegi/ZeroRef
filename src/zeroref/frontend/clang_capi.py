"""Typed access to libclang functions that the Python bindings do not wrap."""

import ctypes
from dataclasses import dataclass
from enum import IntEnum
from functools import cache
from typing import Any

from clang.cindex import Cursor, SourceRange, TranslationUnit, conf

from zeroref.errors import ParseSetupError


class BinaryOperator(IntEnum):
    """The members of ``CXBinaryOperatorKind`` that the access rules need."""

    ASSIGN = 22


class UnaryOperator(IntEnum):
    """The members of ``CXUnaryOperatorKind`` that the access rules need."""

    POST_INCREMENT = 1
    POST_DECREMENT = 2
    PRE_INCREMENT = 3
    PRE_DECREMENT = 4
    ADDRESS_OF = 5
    DEREFERENCE = 6


# CXEval_Int of CXEvalResultKind.
_EVAL_INT = 1


@dataclass(frozen=True, slots=True)
class SkippedRange:
    """A preprocessor range that conditional compilation left out."""

    file_name: str
    offset: int
    line: int
    column: int
    end_offset: int


class _SourceRangeList(ctypes.Structure):
    _fields_ = (("count", ctypes.c_uint), ("ranges", ctypes.POINTER(SourceRange)))


class CApi:
    """libclang functions resolved from a loaded library."""

    def __init__(self, library: Any) -> None:  # Any: a ctypes library handle
        self._binary_operator = _function(library, "clang_getCursorBinaryOperatorKind")
        self._binary_operator.argtypes = (Cursor,)
        self._binary_operator.restype = ctypes.c_int
        self._unary_operator = _function(library, "clang_getCursorUnaryOperatorKind")
        self._unary_operator.argtypes = (Cursor,)
        self._unary_operator.restype = ctypes.c_int
        self._skipped_ranges = _function(library, "clang_getAllSkippedRanges")
        self._skipped_ranges.argtypes = (TranslationUnit,)
        self._skipped_ranges.restype = ctypes.POINTER(_SourceRangeList)
        self._dispose_ranges = _function(library, "clang_disposeSourceRangeList")
        self._dispose_ranges.argtypes = (ctypes.POINTER(_SourceRangeList),)
        self._dispose_ranges.restype = None
        self._evaluate = _function(library, "clang_Cursor_Evaluate")
        self._evaluate.argtypes = (Cursor,)
        self._evaluate.restype = ctypes.c_void_p
        self._result_kind = _function(library, "clang_EvalResult_getKind")
        self._result_kind.argtypes = (ctypes.c_void_p,)
        self._result_kind.restype = ctypes.c_int
        self._result_value = _function(library, "clang_EvalResult_getAsLongLong")
        self._result_value.argtypes = (ctypes.c_void_p,)
        self._result_value.restype = ctypes.c_longlong
        self._dispose_result = _function(library, "clang_EvalResult_dispose")
        self._dispose_result.argtypes = (ctypes.c_void_p,)
        self._dispose_result.restype = None
        self._is_invalid = _function(library, "clang_isInvalidDeclaration")
        self._is_invalid.argtypes = (Cursor,)
        self._is_invalid.restype = ctypes.c_uint

    def binary_operator(self, cursor: Cursor) -> int:
        return int(self._binary_operator(cursor))

    def unary_operator(self, cursor: Cursor) -> int:
        return int(self._unary_operator(cursor))

    def is_invalid_declaration(self, cursor: Cursor) -> bool:
        """True for a declaration with an error, such as one of a type clang does not know."""
        return bool(self._is_invalid(cursor))

    def integer_value(self, cursor: Cursor) -> int | None:
        """Value of a constant integer expression; None if it is not one."""
        result = self._evaluate(cursor)
        if not result:
            return None
        try:
            if self._result_kind(result) != _EVAL_INT:
                return None
            return int(self._result_value(result))
        finally:
            self._dispose_result(result)

    def skipped_ranges(self, tu: TranslationUnit) -> list[SkippedRange]:
        ranges = self._skipped_ranges(tu)
        try:
            # The values are copied out because disposing frees the list.
            return [
                _skipped_range(ranges.contents.ranges[index])
                for index in range(ranges.contents.count)
            ]
        finally:
            self._dispose_ranges(ranges)


def _function(library: Any, name: str) -> Any:  # Any: ctypes function pointers are untyped
    try:
        return getattr(library, name)
    except AttributeError as error:
        raise ParseSetupError(
            f"the installed libclang does not provide {name}; install libclang 18 or newer"
        ) from error


def _skipped_range(source_range: SourceRange) -> SkippedRange:
    start, end = source_range.start, source_range.end
    return SkippedRange(
        file_name=start.file.name,
        offset=start.offset,
        line=start.line,
        column=start.column,
        end_offset=end.offset,
    )


@cache
def capi() -> CApi:
    """The functions of the libclang library that the bindings loaded."""
    return CApi(conf.lib)
