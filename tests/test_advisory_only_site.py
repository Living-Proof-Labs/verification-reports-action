# SPDX-License-Identifier: Apache-2.0
"""A run whose only evaluators are advisory publishes through the Action (evaluator#98).

The fixture is a real collected report whose one trial has no graded evaluator result;
its advisory result is stored under `source_bundle.assessment.advisory_results`. Reporter
v3.27.0's site gate refused it ("would show a placeholder evaluator"); v3.27.7
(capability-report#191) accepts trial-bound advisory contributions. The site action must
publish it with the stored advisory cards only: no Scenario card, no "Evaluator"
placeholder and no synthesized grading result. Nothing here names a specific evaluator;
the expected cards come from the fixture itself. These tests fail with the v3.27.0 pin.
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
REPORT = ROOT / "tests/fixtures/advisory-only/report.json"
CALLER = "Living-Proof-Labs/livingproof-evaluator-health"
RUN_ID = "46228876543"


def _report() -> dict:
    return json.loads(REPORT.read_text(encoding="utf-8"))


def _advisory_ids() -> list[str]:
    return sorted(_report()["source_bundle"]["assessment"]["advisory_results"])


def _details_files() -> list[str]:
    """Each advisory's cited details file, shipped beside the fixture unmodified."""
    stored = _report()["source_bundle"]["assessment"]["advisory_results"]
    return sorted(
        doc["advisory"]["details_file"]["uri"]
        for doc in stored.values()
        if doc.get("advisory", {}).get("details_file")
    )


def _assert_advisory_only(html: str) -> None:
    marks = re.findall(r"id='evaluator-([^']+)'", html)
    assert sorted(marks) == _advisory_ids()
    assert "<h4>Scenario</h4>" not in html
    # The placeholder card the reporter draws when a trial has no evaluator.
    assert re.search(r"<h4>Evaluator</h4>", html) is None
    assert "No evaluator descriptor was stored" not in html


def test_the_fixture_is_an_advisory_only_run():
    report = _report()
    results = report["source_bundle"]["results"]
    assert [result["id"] for result in results] == ["stock-seed-01"]
    assert not results[0].get("evaluator_results")
    assessment = report["source_bundle"]["assessment"]
    assert "integrity_results" not in assessment
    assert _advisory_ids()
    assert sorted(assessment["advisory_provenance"]) == _advisory_ids()
    for name in _details_files():
        assert (REPORT.parent / name).is_file()


def test_the_pinned_site_check_accepts_the_advisory_only_run():
    report = _report()
    before = json.dumps(report, sort_keys=True)
    site_build.check_evaluators(report, REPORT)
    assert json.dumps(report, sort_keys=True) == before


def test_the_pinned_reporter_draws_only_the_advisory_cards():
    _assert_advisory_only(core.render(_report(), "html"))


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
        created="2026-11-29T05:30:42Z",
        html_override=html,
        evidence_files=held,
        evaluator_results=[],
    )
    (folder / "report.json").write_bytes(REPORT.read_bytes())
    (folder / "report.md").write_text(core.render(report, "markdown"), encoding="utf-8")
    (folder / "report.txt").write_text(core.render(report, "table"), encoding="utf-8")
    for name in _details_files():
        (folder / name).write_bytes((REPORT.parent / name).read_bytes())
    names = list(site_build.REPORT_FILES) + _details_files()
    (folder / "SHA256SUMS").write_text(
        "".join(
            f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}\n"
            for name in names
        ),
        encoding="utf-8",
    )
    return folder


def test_the_site_action_publishes_the_advisory_only_run_without_a_placeholder(tmp_path):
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
    _assert_advisory_only(pages[0].read_text(encoding="utf-8"))
    index = pages[0].with_name("index.html")
    assert index.is_file()
    _assert_advisory_only(index.read_text(encoding="utf-8"))
