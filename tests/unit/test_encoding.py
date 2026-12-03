from zeroref.encoding import decode_for_display

TURKISH = "// sayaç değeri ığüşöç"


def test_utf8_text_is_decoded_as_utf8() -> None:
    assert decode_for_display(TURKISH.encode("utf-8"), "cp1254") == TURKISH


def test_a_utf8_byte_order_mark_is_dropped() -> None:
    assert decode_for_display(b"\xef\xbb\xbfint x;", "cp1254") == "int x;"


def test_other_text_is_decoded_with_the_fallback_encoding() -> None:
    assert decode_for_display(TURKISH.encode("cp1254"), "cp1254") == TURKISH


def test_bytes_that_the_fallback_cannot_decode_are_replaced() -> None:
    # 0x81 is undefined in Windows-1254 and invalid as UTF-8.
    assert decode_for_display(b"a\x81b", "cp1254") == "a�b"
