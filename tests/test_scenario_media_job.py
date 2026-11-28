# SPDX-License-Identifier: Apache-2.0
"""The pinned scenario-media job must run on the declared path (capability-verifier#277).

The action no longer passes evaluator-commit. If scenario-media still requires
that pin, the job is skipped for every action caller. Walk-hallway has no world
document, so the skip is invisible there. A scenario that declares media (a
world document) would lose its media-phase results with no error. The action
cannot un-skip a reusable-workflow job; this test fails until a
capability-verifier release changes the gate and the pin moves.
"""

from __future__ import annotations

import re

from test_evaluators_run import verifier_src


def _scenario_media_if() -> str:
    text = (verifier_src().parent / ".github" / "workflows" / "scenario.yml").read_text(
        encoding="utf-8"
    )
    block = re.search(r"\n  scenario-media:\n(.*?)\n    runs-on:", text, flags=re.S)
    assert block is not None, "scenario.yml has no scenario-media job"
    match = re.search(r"^    if: (.+)$", block.group(1), flags=re.M)
    assert match is not None, "scenario-media has no job-level if"
    return match.group(1)


def test_the_pinned_scenario_media_job_runs_when_evaluators_are_declared():
    """The job must not require evaluator-commit when the evaluators input is set."""
    condition = _scenario_media_if()
    assert "inputs.evaluators" in condition, (
        "scenario-media in the pinned capability-verifier is still gated on "
        "evaluator-commit only, so a declared Scenario line skips the job "
        f"(capability-verifier#277): {condition}"
    )


def _scenario_text() -> str:
    return (verifier_src().parent / ".github" / "workflows" / "scenario.yml").read_text(
        encoding="utf-8"
    )


def test_the_pinned_declared_steps_read_the_catalog_the_job_fetched():
    """Both declared scenario phases pass the fetched catalog as --specs-root (cv#272).

    Without it the loader looks for the parameter file in the workflow-src checkout and the
    declared Scenario line cannot run on a caller's evidence.
    """
    text = _scenario_text()
    for phase in ("trial", "media"):
        pattern = rf"--phase {phase} \\\n\s+--specs-root \.specs-hallway \\\n"
        assert re.search(pattern, text), f"declared scenario {phase} step has no --specs-root"


def test_the_pinned_wrapper_media_step_cannot_skip_a_world_graded_run_silently():
    """With no lock pin the wrapper media step must tell 'no world document' from 'could not tell'.

    The action passes no evaluator-commit. A wrapper run that read any error as 'no world
    document' would write a note and succeed for a world-graded scenario
    (capability-verifier#277, fixed in v3.1.5).
    """
    text = _scenario_text()
    assert "could not tell whether the evidence has a world document" in text
    assert "raise SystemExit(10 if world else 11)" in text
