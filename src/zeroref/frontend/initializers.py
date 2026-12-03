"""Which members the elements of a braced initializer set.

libclang gives initializer lists in their written form, so the positions of
elements without designators are matched to members here, following the C
rules for designators and brace elision.
"""

from collections.abc import Iterator
from dataclasses import dataclass

from clang.cindex import Cursor, CursorKind, Type, TypeKind

from zeroref.frontend.access import is_array, kind_of
from zeroref.frontend.clang_capi import capi

_RANGE_DESIGNATOR = "..."  # GNU "[first ... last]"


@dataclass(frozen=True, slots=True)
class MemberInit:
    """An initializer element or designator that sets a member."""

    member: Cursor  # the FIELD_DECL
    site: Cursor  # the designator, the element, or the whole list
    positional: bool
    brace_elided: bool


class _Mismatch(Exception):
    """The elements do not fit the type, so the members they set are unknown."""


@dataclass(slots=True)
class _Frame:
    """An aggregate being filled, with the position of its next subobject."""

    members: list[Cursor] | None  # None for an array
    element_type: Type | None  # for an array
    length: int | None  # None for an array of unknown size
    is_union: bool
    # Opened by brace elision or by a designator rather than by a brace, so
    # it closes when full instead of rejecting further elements.
    implicit: bool
    brace_elided: bool
    position: int = 0

    def is_full(self) -> bool:
        return self.length is not None and self.position >= self.length

    def member(self) -> Cursor | None:
        return None if self.members is None else self.members[self.position]

    def subobject_type(self) -> Type:
        if self.members is None:
            assert self.element_type is not None
            return self.element_type
        return self.members[self.position].type.get_canonical()

    def advance(self) -> None:
        # Only one member of a union is initialized.
        self.position = self.length if self.is_union and self.length else self.position + 1


def member_inits(init_list: Cursor, *, is_valid: bool) -> list[MemberInit]:
    """The members that ``init_list`` and its nested lists set.

    When the elements do not fit the type, or the list is not valid C, every
    member of the type is reported as set by the whole list, with
    ``brace_elided`` true.
    """
    value_type = init_list.type.get_canonical()
    mapper = _Mapper()
    try:
        if not is_valid:
            # clang drops the designators it rejects, so the rest would mislead.
            raise _Mismatch
        mapper.map_list(init_list, value_type)
    except _Mismatch:
        return [
            MemberInit(member, init_list, positional=True, brace_elided=True)
            for member in _all_members(value_type)
        ]
    return mapper.inits


class _Mapper:
    def __init__(self) -> None:
        self.inits: list[MemberInit] = []

    def map_list(self, init_list: Cursor, value_type: Type) -> None:
        root = _frame(value_type, implicit=False, brace_elided=False)
        if root is None:  # braces around a scalar
            return
        stack = [root]
        for element in init_list.get_children():
            if _is_designation(element):
                stack, value = self._designate(root, element)
                self._assign(stack, value, designated=True)
            else:
                self._assign(stack, element, designated=False)

    def _designate(self, root: _Frame, designation: Cursor) -> tuple[list[_Frame], Cursor]:
        if any(token.spelling == _RANGE_DESIGNATOR for token in designation.get_tokens()):
            raise _Mismatch
        *designators, value = designation.get_children()
        stack: list[_Frame] = []
        frame: _Frame | None = root
        for designator in designators:
            if frame is None:  # clang rejects designators into a scalar
                raise _Mismatch
            frame.position = self._designated_position(frame, designator)
            stack.append(frame)
            frame = _frame(frame.subobject_type(), implicit=True, brace_elided=False)
        return stack, value

    def _designated_position(self, frame: _Frame, designator: Cursor) -> int:
        if frame.members is not None:
            member = designator.referenced
            # clang rejects index designators into records and unknown members.
            is_member = kind_of(designator) is CursorKind.MEMBER_REF and member is not None
            if not is_member or member not in frame.members:
                raise _Mismatch
            self._add(member, designator, positional=False, brace_elided=False)
            return frame.members.index(member)
        index = capi().integer_value(designator)
        if index is None or index < 0 or (frame.length is not None and index >= frame.length):
            raise _Mismatch
        return index

    def _assign(self, stack: list[_Frame], value: Cursor, *, designated: bool) -> None:
        """Give ``value`` to the next subobject, opening elided braces as needed."""
        is_list = kind_of(value) == CursorKind.INIT_LIST_EXPR
        while True:
            frame = _next_open_frame(stack)
            member, subobject_type = frame.member(), frame.subobject_type()
            elided = None
            if not is_list and not _sets_whole(value, subobject_type):
                elided = _frame(subobject_type, implicit=True, brace_elided=True)
            if not designated:
                brace_elided = elided is not None or any(item.brace_elided for item in stack)
                self._add(member, value, positional=True, brace_elided=brace_elided)
            designated = False
            if elided is None:
                if is_list:
                    self.map_list(value, subobject_type)
                frame.advance()
                return
            stack.append(elided)

    def _add(
        self, member: Cursor | None, site: Cursor, *, positional: bool, brace_elided: bool
    ) -> None:
        if member is not None and _is_named(member):
            self.inits.append(MemberInit(member, site, positional, brace_elided))


def _next_open_frame(stack: list[_Frame]) -> _Frame:
    """The innermost frame with room, closing full implicit frames."""
    while stack[-1].is_full():
        if not stack[-1].implicit:
            raise _Mismatch  # more elements than the braces hold
        stack.pop()
        stack[-1].advance()
    return stack[-1]


def _frame(value_type: Type, *, implicit: bool, brace_elided: bool) -> _Frame | None:
    """A frame to fill an aggregate of ``value_type``; None for a scalar."""
    value_type = value_type.get_canonical()
    if is_array(value_type):
        length = value_type.element_count if value_type.kind == TypeKind.CONSTANTARRAY else None
        return _Frame(
            None, value_type.element_type.get_canonical(), length, False, implicit, brace_elided
        )
    if value_type.kind != TypeKind.RECORD:
        return None
    members = list(_initialized_members(value_type))
    is_union = kind_of(value_type.get_declaration()) == CursorKind.UNION_DECL
    return _Frame(members, None, len(members), is_union, implicit, brace_elided)


def _initialized_members(record_type: Type) -> Iterator[Cursor]:
    for member in record_type.get_fields():
        # Unnamed bit-fields only pad and take no initializer.
        if not (member.is_bitfield() and not member.spelling):
            yield member


def _is_designation(element: Cursor) -> bool:
    # A designation has no value of its own; libclang shows it as a void expression.
    return kind_of(element) is CursorKind.UNEXPOSED_EXPR and element.type.kind is TypeKind.VOID


def _sets_whole(value: Cursor, aggregate_type: Type) -> bool:
    """True if ``value`` is itself an aggregate, such as a struct or a string literal."""
    if is_array(aggregate_type):
        return is_array(value.type)
    return value.type.get_canonical().kind is TypeKind.RECORD


def _is_named(member: Cursor) -> bool:
    # The implicit member that holds an anonymous struct or union has no USR.
    return bool(member.get_usr())


def _all_members(value_type: Type) -> Iterator[Cursor]:
    frame = _frame(value_type, implicit=False, brace_elided=False)
    if frame is None:
        return
    if frame.members is None:
        assert frame.element_type is not None
        yield from _all_members(frame.element_type)
        return
    for member in frame.members:
        if _is_named(member):
            yield member
        yield from _all_members(member.type)
