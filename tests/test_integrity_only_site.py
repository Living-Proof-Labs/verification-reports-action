# SPDX-License-Identifier: Apache-2.0
"""A run that declares only Run Integrity publishes through the Action (va#110).

Since capability-verifier v4 a run with no Scenario line gets no Scenario card, and
its only evaluator result is the stored Run Integrity result. The pinned reporter must
render that run and the site action must publish it with a Run Integrity card, no
Scenario card and no "Evaluator" placeholder. Reporter v3.26.0 refused it
(capability-report#177), so these tests fail with that pin.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from livingproof_capability_report import core
from livingproof_capability_report.site import assemble as site_build

import site_action
from test_site import _make_run_folder

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "tests/fixtures/integrity-only/report.json"
CALLER = "Living-Proof-Labs/livingproof-evaluator-run"
RUN_ID = "46229428727"


def _report() -> dict:
    return json.loads(REPORT.read_text(encoding="utf-8"))


def _assert_integrity_only(html: str) -> None:
    assert "id='evaluator-livingproof-run-integrity'" in html
    assert "<h4>Run Integrity</h4>" in html
    assert "id='evaluator-livingproof-scenario'" not in html
    assert "<h4>Scenario</h4>" not in html
    # The placeholder card the reporter draws when a trial has no evaluator.
    assert "id='evaluator-Evaluator'" not in html
    assert re.search(r"<h4>Evaluator</h4>", html) is None


def test_the_fixture_is_an_integrity_only_run():
    report = _report()
    results = report["source_bundle"]["results"]
    assert [result["id"] for result in results] == ["stock-seed-01"]
    assert not results[0].get("evaluator_results")
    stored = report["source_bundle"]["assessment"]["integrity_results"]
    assert list(stored) == ["livingproof-run-integrity"]


def test_the_pinned_reporter_draws_run_integrity_and_no_scenario_card():
    _assert_integrity_only(core.render(_report(), "html"))


def test_the_pinned_site_check_accepts_the_integrity_only_run():
    site_build.check_evaluators(_report(), REPORT)


def _run_folder(parent: Path) -> Path:
    report = _report()
    html = core.render(report, "html")
    held = {
        match.removeprefix("evidence/"): b"evidence"
        for match in set(re.findall(r"evidence/[A-Za-z0-9._/-]+", html))
    }
    folder = _make_run_folder(
        parent,
        "hallway",
        repository="Living-Proof-Labs/livingproof-unitree-g1",
        caller=CALLER,
        run_id=RUN_ID,
        created="2026-11-29T05:33:07Z",
        html_override=html,
        evidence_files=held,
        evaluator_results=[],
    )
    (folder / "report.json").write_bytes(REPORT.read_bytes())
    (folder / "report.md").write_text(core.render(report, "markdown"), encoding="utf-8")
    (folder / "report.txt").write_text(core.render(report, "table"), encoding="utf-8")
    names = list(site_build.REPORT_FILES)
    (folder / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}\n"
            for name in names
        ),
        encoding="utf-8",
    )
    return folder


def test_the_site_action_publishes_the_integrity_only_run_without_a_placeholder(tmp_path):
    _run_folder(tmp_path / "runs")
    site_action.run_site_action(
        {
            "PATH": os.environ["PATH"],
            "INPUT_RUNS_DIR": str(tmp_path / "runs"),
            "INPUT_OUTPUT_DIR": "reports",
            "INPUT_RESTORE_HISTORY": "false",
            "INPUT_UPLOAD_ARTIFACT": "false",
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REPOSITORY": CALLER,
            "GITHUB_WORKSPACE": str(tmp_path),
        }
    )
    pages = sorted((tmp_path / "reports").glob(f"*/*/runs/{RUN_ID}/report.html"))
    assert len(pages) == 1, pages
    _assert_integrity_only(pages[0].read_text(encoding="utf-8"))
