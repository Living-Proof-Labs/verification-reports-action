# SPDX-License-Identifier: Apache-2.0
"""#128: the Action's site path needs no reporter Python package.

The reporter's `site` command checks the tree it builds, so the Action runs that command and
imports nothing from the reporter for the check. These tests make every
`livingproof_capability_report` module unimportable before the Action runs.
"""

from __future__ import annotations

import shutil
import sys

import site_action
from test_site_action_viewer_expiry import _setup

PACKAGE = "livingproof_capability_report"


def _block_reporter_package(monkeypatch):
    for name in [n for n in sys.modules if n == PACKAGE or n.startswith(PACKAGE + ".")]:
        monkeypatch.setitem(sys.modules, name, None)
    for name in (PACKAGE, PACKAGE + ".site"):
        monkeypatch.setitem(sys.modules, name, None)


def test_the_site_path_runs_with_no_reporter_package_importable(tmp_path, monkeypatch):
    env, _run, _log = _setup(tmp_path, monkeypatch, rewrite=False)
    shutil.rmtree(tmp_path / "reports")
    (tmp_path / "reports").mkdir()
    _block_reporter_package(monkeypatch)
    outputs = site_action.run_site_action(env)
    assert outputs["runs-count"] == "1"
    assert (tmp_path / "ran").exists()


def test_a_composed_viewer_needs_no_reporter_package_for_a_second_check(tmp_path, monkeypatch):
    env, _run, log = _setup(tmp_path, monkeypatch, rewrite=False, added=True)
    _block_reporter_package(monkeypatch)
    outputs = site_action.run_site_action(env)
    assert outputs["runs-count"] == "1"
    assert "render_fresh existing=False" in log
