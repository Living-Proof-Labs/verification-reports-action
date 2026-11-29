# SPDX-License-Identifier: Apache-2.0
"""Health's genuine output through the same descriptor-only collect step (#94, slice 4 of #54).

The shared collect harness returns the result the published Health v1.3.0 wrote for the
recorded G1 replay (``fixtures/descriptor-only/health-real``) and stands in for Health's
own refusal when it is given no media directory. These tests pin the details file, the
SHA256SUMS line, the media wiring, and the placed Run Integrity line.
"""

from __future__ import annotations

import hashlib
import json
import re

import test_descriptor_only_evaluators as base
from test_descriptor_only_evaluators import (
    EVIDENCE,
    GENUINE_HEALTH_RESULT,
    HEALTH_ID,
    MEDIA,
    _collect,
    _evaluator_lines,
    _health_details_bytes,
    _without_health,
)

loader = base.loader  # the module-scoped pytest fixture, reused here
REAL = GENUINE_HEALTH_RESULT


def test_the_genuine_health_result_is_the_one_for_the_recorded_evidence():
    result = json.loads(REAL.read_text(encoding="utf-8"))
    assert result["evaluator"]["id"] == HEALTH_ID
    assert result["evaluator"]["version"] == "1.3.0"
    inputs = {item["role"]: item for item in result["inputs"]}
    assert (
        inputs["evidence-manifest"]["sha256"] == hashlib.sha256(EVIDENCE.read_bytes()).hexdigest()
    )
    cited = result["advisory"]["details_file"]
    assert cited["uri"] == "health.json"
    assert cited["sha256"] == hashlib.sha256(_health_details_bytes()).hexdigest()
    assert [t["index"] for t in result["advisory"]["trials"]] == [1]


def test_genuine_health_is_placed_cited_and_checksummed_when_listed(loader, tmp_path):
    run = _collect(loader, tmp_path, _evaluator_lines(), media_dir=MEDIA)
    assert run["failed"] is False
    assert "--media" in run["harness"].health_arguments
    placed = run["bundle"]["assessment"]["advisory_results"][HEALTH_ID]
    assert placed["advisory"]["details_file"]["uri"] == "health.json"
    assert (run["report_dir"] / "health.json").read_bytes() == _health_details_bytes()
    sums = (run["report_dir"] / "SHA256SUMS").read_text(encoding="utf-8")
    assert f"{hashlib.sha256(_health_details_bytes()).hexdigest()}  health.json" in sums
    assert "evaluator-livingproof-health" in run["html"]
    assert "advisory_not_run" not in run["bundle"]["assessment"]


def test_without_media_genuine_health_is_not_run_and_never_grades(loader, tmp_path):
    run = _collect(loader, tmp_path, _evaluator_lines())  # no media directory given
    assert [s["grade"] for s in run["summaries"]] == ["FAIL"]
    assert HEALTH_ID not in run["bundle"]["assessment"].get("advisory_results", {})
    assert not (run["report_dir"] / "health.json").exists()
    refused = run["bundle"]["assessment"]["advisory_not_run"][HEALTH_ID]
    assert refused == {"outcome": "refused", "reason": "Health was not run: media missing."}


def test_with_health_removed_no_trace_of_it_in_the_report_files(loader, tmp_path):
    run = _collect(loader, tmp_path, _without_health(_evaluator_lines()), media_dir=MEDIA)
    report = run["report_dir"]
    assert not (report / "health.json").exists()
    assert "health" not in (report / "SHA256SUMS").read_text(encoding="utf-8").lower()
    assert "health" not in "".join(p.name.lower() for p in report.rglob("*"))
    assert HEALTH_ID not in json.dumps(run["bundle"]["assessment"])
    assert not re.search(r"id='evaluator-livingproof-health'", run["html"])


def test_the_replay_is_identical_with_genuine_health_and_without_it(loader, tmp_path):
    with_health = _collect(loader, tmp_path / "with", _evaluator_lines(), media_dir=MEDIA)
    without = _collect(
        loader, tmp_path / "without", _without_health(_evaluator_lines()), media_dir=MEDIA
    )
    assert base._replay_view(with_health) == base._replay_view(without)
    assert (
        with_health["bundle"]["assessment"]["decisions"]
        == without["bundle"]["assessment"]["decisions"]
    )

    lines = [
        (r["report_dir"] / "integrity-lines.txt").read_text(encoding="utf-8")
        for r in (with_health, without)
    ]
    assert lines == ["Run Integrity: can be trusted\n"] * 2
    # place_lines copies those lines into the rendered reports; writing the
    # file alone is not enough.
    for run in (with_health, without):
        for name in ("report.md", "report.txt", "report.html"):
            text = (run["report_dir"] / name).read_text(encoding="utf-8")
            assert "Run Integrity: can be trusted" in text, (
                f"{name} must contain the placed Run Integrity line, not only integrity-lines.txt"
            )
