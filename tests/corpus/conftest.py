"""Prints the findings of each corpus example after a corpus run."""

import pytest

# The last report line of each example, by projectspec path.
SUMMARY: dict[str, str] = {}


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    if not SUMMARY:
        return
    terminalreporter.section("corpus findings")
    for spec, line in sorted(SUMMARY.items()):
        terminalreporter.write_line(f"{spec}: {line}")
