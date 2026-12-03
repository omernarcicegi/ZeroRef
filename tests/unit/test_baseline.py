import dataclasses
import json
from pathlib import Path

import pytest

from tests.builders import Unit, Workspace, decl, run_analysis, workspace
from zeroref.baseline import fingerprint, load_baseline, split_new, write_baseline
from zeroref.errors import BaselineError
from zeroref.model import Finding, SymbolKind

MAIN = """\
    int unusedGlobal;
    static int hidden;
"""


def findings(ws: Workspace, *names: str) -> tuple[Finding, ...]:
    symbols = tuple(decl(ws.span("main.c", name), name, SymbolKind.GLOBAL) for name in names)
    return run_analysis(ws, Unit(symbols=symbols)).findings


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    return workspace(tmp_path / "ws", {"main.c": MAIN})


def test_fingerprint_names_the_rule_the_symbol_and_the_file(ws: Workspace) -> None:
    (finding,) = findings(ws, "unusedGlobal")

    assert fingerprint(finding, ws.root) == "unused-global|unusedGlobal|main.c"


def test_moving_a_finding_to_another_line_keeps_its_fingerprint(ws: Workspace) -> None:
    (before,) = findings(ws, "unusedGlobal")
    (ws.root / "main.c").write_text("\n\n\n" + MAIN, encoding="utf-8", newline="\n")

    (after,) = findings(ws, "unusedGlobal")

    assert after.symbol.span.start.line != before.symbol.span.start.line
    assert fingerprint(after, ws.root) == fingerprint(before, ws.root)


def test_renaming_a_symbol_changes_its_fingerprint(ws: Workspace) -> None:
    (before,) = findings(ws, "unusedGlobal")
    renamed = dataclasses.replace(
        before, symbol=dataclasses.replace(before.symbol, qualified_name="unusedCounter")
    )

    assert fingerprint(renamed, ws.root) != fingerprint(before, ws.root)


def test_findings_in_a_written_baseline_are_known(ws: Workspace, tmp_path: Path) -> None:
    found = findings(ws, "unusedGlobal", "hidden")
    path = tmp_path / "baseline.json"

    write_baseline(found, path, ws.root)
    new, known = split_new(found, load_baseline(path), ws.root)

    assert (new, known) == ([], list(found))


def test_findings_missing_from_the_baseline_are_new(ws: Workspace, tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    write_baseline(findings(ws, "unusedGlobal"), path, ws.root)
    found = findings(ws, "unusedGlobal", "hidden")

    new, known = split_new(found, load_baseline(path), ws.root)

    assert [item.symbol.name for item in new] == ["hidden"]
    assert [item.symbol.name for item in known] == ["unusedGlobal"]


def test_each_baseline_entry_matches_one_finding(ws: Workspace, tmp_path: Path) -> None:
    (finding,) = findings(ws, "unusedGlobal")
    path = tmp_path / "baseline.json"
    write_baseline((finding,), path, ws.root)
    twin = dataclasses.replace(
        finding, symbol=dataclasses.replace(finding.symbol, symbol_id="c:@twin")
    )

    new, known = split_new((finding, twin), load_baseline(path), ws.root)

    assert (len(new), len(known)) == (1, 1)


def test_file_names_match_in_any_case(ws: Workspace, tmp_path: Path) -> None:
    # Windows reports paths in lower case, while a baseline may come from Linux.
    (finding,) = findings(ws, "unusedGlobal")
    path = tmp_path / "baseline.json"
    entry = {"rule": "unused-global", "symbol": "unusedGlobal", "file": "MAIN.c"}
    path.write_text(json.dumps({"schema_version": 1, "findings": [entry]}), encoding="utf-8")

    new, _ = split_new((finding,), load_baseline(path), ws.root)

    assert new == []


def test_baseline_file_is_sorted_readable_json(ws: Workspace, tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"

    write_baseline(tuple(reversed(findings(ws, "unusedGlobal", "hidden"))), path, ws.root)

    assert path.read_bytes() == (
        b"{\n"
        b'  "schema_version": 1,\n'
        b'  "findings": [\n'
        b"    {\n"
        b'      "rule": "unused-global",\n'
        b'      "symbol": "hidden",\n'
        b'      "file": "main.c"\n'
        b"    },\n"
        b"    {\n"
        b'      "rule": "unused-global",\n'
        b'      "symbol": "unusedGlobal",\n'
        b'      "file": "main.c"\n'
        b"    }\n"
        b"  ]\n"
        b"}\n"
    )


def test_an_unwritable_baseline_is_an_error(ws: Workspace, tmp_path: Path) -> None:
    with pytest.raises(BaselineError, match="cannot write"):
        write_baseline((), tmp_path / "missing" / "baseline.json", ws.root)


def test_a_missing_baseline_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(BaselineError, match="cannot read"):
        load_baseline(tmp_path / "baseline.json")


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("{", "not valid JSON"),
        ('{"schema_version": 2, "findings": []}', "schema version 2"),
        ('{"schema_version": 1}', "findings"),
        ('{"schema_version": 1, "findings": [{"rule": "unused-global"}]}', "symbol"),
        ('{"schema_version": 1, "findings": [], "extra": 1}', "extra"),
        ("[]", "schema_version"),
    ],
)
def test_a_broken_baseline_is_an_error(tmp_path: Path, content: str, message: str) -> None:
    path = tmp_path / "baseline.json"
    path.write_text(content, encoding="utf-8")

    with pytest.raises(BaselineError, match=message):
        load_baseline(path)
