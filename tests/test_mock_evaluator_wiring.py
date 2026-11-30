# SPDX-License-Identifier: Apache-2.0
"""The Action's mock evaluators are declared, not named in code (#147).

The real G1 smoke declares this repository's own descriptors at the commit under
test, next to evaluators.yml (the smoke stays graded). The list of those descriptors
lives under tests/smoke; no Action code, workflow or config names a mock.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from mock_support import ROOT

OWN = ROOT / "tests/smoke/own-evaluators.txt"
TOOL = ROOT / "tools/declare_own_evaluators.py"
VERIFY = ROOT / ".github/workflows/verify.yml"
COMMIT = "${{ github.event.pull_request.head.sha || github.sha }}"


def _job(text: str, name: str) -> str:
    match = re.search(
        rf"^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)", text, re.MULTILINE | re.DOTALL
    )
    assert match, name
    return match[1]


def test_the_own_descriptor_list_names_every_mock_descriptor():
    listed = [line for line in OWN.read_text().splitlines() if line and not line.startswith("#")]
    assert listed == sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "mock").glob("*.json"))
    assert listed


def test_the_tool_declares_the_own_descriptors_at_a_commit_after_the_caller_lines(tmp_path):
    out = tmp_path / "lines.yml"
    commit = "0123456789abcdef0123456789abcdef01234567"
    subprocess.run(
        [
            sys.executable,
            str(TOOL),
            str(ROOT / "evaluators.yml"),
            str(OWN),
            "Living-Proof-Labs/verification-reports-action",
            commit,
            str(out),
        ],
        check=True,
        cwd=ROOT,
    )
    base = [
        line for line in (ROOT / "evaluators.yml").read_text().splitlines() if line.startswith("- ")
    ]
    own = [
        f"- Living-Proof-Labs/verification-reports-action@{commit}/{line}"
        for line in OWN.read_text().splitlines()
        if line and not line.startswith("#")
    ]
    assert out.read_text().splitlines() == base + own


def test_the_tool_refuses_a_ref_that_is_not_a_full_commit(tmp_path):
    completed = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            str(ROOT / "evaluators.yml"),
            str(OWN),
            "Living-Proof-Labs/verification-reports-action",
            "main",
            str(tmp_path / "lines.yml"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode != 0
    assert "40-character commit" in completed.stderr


def test_the_real_g1_smoke_declares_the_own_descriptors_at_the_commit_under_test():
    text = VERIFY.read_text()
    lines_job = _job(text, "smoke-evaluators")
    assert (
        "python tools/declare_own_evaluators.py evaluators.yml tests/smoke/own-evaluators.txt"
        in lines_job
    )
    assert COMMIT in lines_job
    smoke = _job(text, "g1-smoke")
    assert "smoke-evaluators" in smoke
    assert "evaluators: ${{ needs.smoke-evaluators.outputs.lines }}" in smoke
    check = _job(text, "g1-smoke-check")
    assert "python tools/drop_advisory_lines.py artifacts/smoke-evaluators.yml" in check


def test_no_action_code_workflow_or_config_names_a_mock():
    roots = [ROOT / "src", ROOT / "tools", ROOT / ".github", ROOT / "site"]
    files = [ROOT / "action.yml", ROOT / "evaluators.yml"]
    for root in roots:
        files.extend(p for p in root.rglob("*") if p.is_file())
    pattern = re.compile(r"mock-evaluator|livingproof_evaluator_mock|Mock Evaluator")
    named = [str(p.relative_to(ROOT)) for p in files if pattern.search(_text(p))]
    assert named == []


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return ""
