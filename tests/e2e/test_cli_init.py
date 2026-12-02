import shutil
import subprocess
import sys
from pathlib import Path

from zeroref.config.loader import load_config

FIXTURES = Path(__file__).parents[1] / "fixtures" / "ccs"


def test_init_from_ccs_creates_a_loadable_configuration(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    shutil.copytree(FIXTURES / "workspace", workspace)

    result = subprocess.run(
        [sys.executable, "-m", "zeroref", "init", "--from-ccs", "cpu1_app", "cm_app"],
        cwd=workspace,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    config = load_config(workspace / "zeroref.toml")
    assert [project.name for project in config.projects] == ["cpu1_app", "cm_app"]
