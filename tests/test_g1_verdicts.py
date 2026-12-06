# SPDX-License-Identifier: Apache-2.0
"""G1 still grades FAIL, and the Scenario verdicts stay the published ones.

The committed view in tests/fixtures/g1/scenario-verdicts.json is what capability-verifier v6
produces for the real G1 evidence: the trial runs every declared line and the bundle's own
assessment carries the grade. The G1 smoke compares its report with that view. The step
verdicts are the ones both published G1 reports show; only the wording of the run rationale
and the decision reason is v6's own.
"""

from __future__ import annotations

import json
from pathlib import Path

from compare_integrity import scenario_view

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "tests/fixtures/g1/scenario-verdicts.json"
PUBLISHED_ROOT = ROOT / "tests/fixtures/old-runs/published"
HALLWAY = "unitree-g1/stock-mujoco-hallway/runs"
PUBLISHED = (
    PUBLISHED_ROOT / "production" / HALLWAY / "45754832566/report.json",
    PUBLISHED_ROOT / "peer" / HALLWAY / "45760910690/report.json",
)
# What v6 writes on its own assessment, where the verifier before it wrote a count and the
# failing summaries.
V6_RATIONALE = "All declared grading evaluators must pass every trial"
V6_REASON = "All declared grading verdicts for this trial"


def _verdicts(view: dict) -> dict:
    return {
        "grades": view["grades"],
        "run_grades": view["run_grades"],
        "decisions": [(item["result_id"], item["status"]) for item in view["decisions"]],
        "scenarios": view["scenarios"],
    }


def test_g1_grades_fail_with_the_published_step_verdicts():
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    published = [scenario_view(json.loads(path.read_text(encoding="utf-8"))) for path in PUBLISHED]
    assert _verdicts(published[0]) == _verdicts(published[1]) == _verdicts(expected)
    assert expected["grades"] == ["FAIL"]
    assert expected["run_grades"] == ["FAIL"]
    steps = expected["scenarios"][0]["steps"]
    assert [(step["id"], step["verdict"]) for step in steps] == [
        ("hallway-exit-reached", "PASS"),
        ("hallway-lateral-limit", "FAIL"),
        ("hallway-wall-contact", "FAIL"),
        ("hallway-fall", "PASS"),
    ]
    assert "lateral 0.60 m > 0.49 m at 10.46 s" in steps[1]["summary"]


def test_the_snapshot_is_v6s_own_assessment_not_the_earlier_verifiers():
    expected = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert expected["rationales"] == [V6_RATIONALE]
    assert [item["reason"] for item in expected["decisions"]] == [V6_REASON]
    published = scenario_view(json.loads(PUBLISHED[0].read_text(encoding="utf-8")))
    assert published["rationales"] != expected["rationales"]
