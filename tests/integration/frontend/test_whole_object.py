from pathlib import Path

from tests.integration.frontend.extraction import extract_source


def test_records_of_packaged_headers_are_not_handed_out(tmp_path: Path) -> None:
    source = (
        "#include <time.h>\n"
        "struct tm now;\n"
        "extern void sink(const void *item);\n"
        "int main(void) { sink(&now); return 0; }\n"
    )

    assert extract_source(tmp_path, source).whole_object_uses == ()


def test_record_behind_a_void_pointer_is_unseen_and_handed_to_the_callee(tmp_path: Path) -> None:
    source = (
        "struct frame { int id; };\n"
        "struct frame now;\n"
        "extern void sink(const void *item);\n"
        "int main(void) { sink(&now); return 0; }\n"
    )

    uses = extract_source(tmp_path, source).whole_object_uses

    assert {use.callee_id for use in uses} == {None, "c:@F@sink"}
    assert {use.record_id for use in uses} == {"c:@S@frame"}
