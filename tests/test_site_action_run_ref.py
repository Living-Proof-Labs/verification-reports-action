# SPDX-License-Identifier: Apache-2.0
"""#127: the site step shows each run's recorded `ref`, with no git and no --git-dir."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import site_action
import site_fixture

CALLER = "Living-Proof-Labs/livingproof-unitree-g1"
SHA = "a" * 40
SCENARIO = site_fixture.DEFAULT_SCENARIOS[:1]
CHIP = r'<a class="release[^"]*" href="([^"]+)"[^>]*>([^<]*)</a>'


def _build(tmp_path: Path, ref: str) -> str:
    runs = tmp_path / "runs"
    (folder,) = site_fixture.write(runs, commit=SHA, tag=None, scenarios=SCENARIO)
    record = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    record["ref"] = ref
    (folder / "run.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    no_git = tmp_path / "no-git-bin"
    no_git.mkdir()
    site_action.run_site_action(
        {
            "PATH": str(no_git),
            "INPUT_RUNS_DIR": str(runs),
            "INPUT_OUTPUT_DIR": "reports",
            "INPUT_RESTORE_HISTORY": "false",
            "INPUT_UPLOAD_ARTIFACT": "false",
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REPOSITORY": CALLER,
            "GITHUB_WORKSPACE": str(tmp_path),
            "GITHUB_RUN_ID": "4242",
        }
    )
    history = tmp_path / "reports" / "unitree-g1" / "stock-mujoco-hallway" / "index.html"
    (chip,) = re.findall(CHIP, history.read_text(encoding="utf-8"))
    return chip


@pytest.mark.parametrize(
    ("ref", "href"),
    [
        ("v2.3.32", f"https://github.com/{CALLER}/releases/tag/v2.3.32"),
        (SHA, f"https://github.com/{CALLER}/commit/{SHA}"),
    ],
)
def test_the_page_shows_the_recorded_ref_with_no_git(tmp_path: Path, ref: str, href: str):
    assert _build(tmp_path, ref) == (href, ref)
