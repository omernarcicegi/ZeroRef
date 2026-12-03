from pathlib import Path

from tests.builders import workspace
from zeroref.analysis.rules import AnalysisPolicy
from zeroref.model import RuleId

REPORT_RULES = {
    RuleId.UNUSED_MEMBER,
    RuleId.WRITE_ONLY_MEMBER,
    RuleId.UNUSED_GLOBAL,
    RuleId.WRITE_ONLY_GLOBAL,
    RuleId.UNUSED_STATIC,
    RuleId.WRITE_ONLY_STATIC,
}


def test_the_rules_for_members_and_variables_are_on_by_default(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {})

    policy = AnalysisPolicy.from_config(ws.config)

    assert policy.enabled_rules == REPORT_RULES


def test_rules_can_be_turned_off_but_later_rules_not_yet_on(tmp_path: Path) -> None:
    settings = {"rules": {"unused-global": False, "unused-function": True}}
    ws = workspace(tmp_path, {}, settings)

    policy = AnalysisPolicy.from_config(ws.config)

    assert policy.enabled_rules == REPORT_RULES - {RuleId.UNUSED_GLOBAL}


def test_keep_names_come_from_the_configuration(tmp_path: Path) -> None:
    ws = workspace(tmp_path, {}, {"keep": {"names": ["debug*"]}})

    policy = AnalysisPolicy.from_config(ws.config)

    assert [item.pattern for item in policy.keep_names] == ["debug*"]
