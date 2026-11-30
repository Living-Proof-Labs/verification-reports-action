# SPDX-License-Identifier: Apache-2.0
"""#128: the Action's site path needs no reporter Python package.

The reporter's `site` command checks the tree it builds, so the Action runs that command and
imports nothing from the reporter for the check. These tests make every
`livingproof_capability_report` module unimportable before the Action runs.
"""

from __future__ import annotations

import stat
import sys

import site_action

PACKAGE = "livingproof_capability_report"
OWNER = "Living-Proof-Labs/verification-reports-action"


def _block_reporter_package(monkeypatch):
    for name in [n for n in sys.modules if n == PACKAGE or n.startswith(PACKAGE + ".")]:
        monkeypatch.setitem(sys.modules, name, None)
    for name in (PACKAGE, PACKAGE + ".site"):
        monkeypatch.setitem(sys.modules, name, None)


def _setup(tmp_path):
    """A stand-in reporter executable that only records that it ran and writes the marker."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "livingproof-capability-report"
    exe.write_text(
        f"#!{sys.executable}\nimport pathlib, sys\n"
        f"pathlib.Path({str(tmp_path / 'ran')!r}).write_text('ran')\n"
        "(pathlib.Path(sys.argv[2]) / 'site.json').write_text('{\"runs\": 1}')\n",
        encoding="utf-8",
    )
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "runs").mkdir()
    (tmp_path / "reports").mkdir()
    return {
        "PATH": str(bin_dir),
        "INPUT_RUNS_DIR": str(tmp_path / "runs"),
        "INPUT_OUTPUT_DIR": "reports",
        "INPUT_RESTORE_HISTORY": "false",
        "GITHUB_EVENT_NAME": "push",
        "GITHUB_REPOSITORY": OWNER,
        "GITHUB_WORKSPACE": str(tmp_path),
    }


def test_the_site_path_runs_with_no_reporter_package_importable(tmp_path, monkeypatch):
    env = _setup(tmp_path)
    _block_reporter_package(monkeypatch)
    outputs = site_action.run_site_action(env)
    assert outputs["runs-count"] == "1"
    assert (tmp_path / "ran").exists()
