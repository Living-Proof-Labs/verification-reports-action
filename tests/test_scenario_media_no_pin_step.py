# SPDX-License-Identifier: Apache-2.0
"""Run the pinned scenario-media step with no lock pin (capability-verifier#277).

The action passes no evaluator-commit, so an action caller whose declared Scenario line
routes to the wrapper reaches the step's no-pin branch. That branch maps the world check's
exit status: 10 means the evidence has a world document (fail loudly), 11 means none (write
NO-MEDIA-RESULTS.txt and succeed), and any other status means it could not tell and must
fail. Since capability-verifier v4.0.0 an empty declaration is skip: no Scenario card and
no world check (capability-verifier#292). The text of the pinned workflow only
shows the branch exists; these tests run the pinned step itself with a stand-in python3
that returns each status, so a pin that moves to a release with a different no-pin branch
fails here.
"""

from __future__ import annotations

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

from test_evaluators_run import verifier_src

STEP_NAME = "Scenario evaluator on the recordings"


def _step_script() -> str:
    workflow = verifier_src().parent / ".github" / "workflows" / "scenario.yml"
    lines = workflow.read_text(encoding="utf-8").splitlines()
    job = lines.index("  scenario-media:")
    start = next(i for i in range(job, len(lines)) if STEP_NAME in lines[i])
    run = next(i for i in range(start, len(lines)) if re.match(r"\s+run: \|\s*$", lines[i]))
    indent = len(lines[run]) - len(lines[run].lstrip()) + 2
    body = []
    for line in lines[run + 1 :]:
        if line.strip() and len(line) - len(line.lstrip()) < indent:
            break
        body.append(line[indent:] if line.strip() else "")
    return "\n".join(body)


SCENARIO_LINE = "Living-Proof-Labs/livingproof-evaluator-scenario@v1.8.0/livingproof-evaluator.json"


def _run(tmp_path: Path, status: int, *, evaluators: str = SCENARIO_LINE, route: str = "wrapper"):
    work = tmp_path / "work"
    (work / "evidence").mkdir(parents=True)
    (work / "evidence" / "manifest.json").write_text("{}\n", encoding="utf-8")
    (work / "src").mkdir()
    bindir = tmp_path / "bin"
    bindir.mkdir()
    python3 = bindir / "python3"
    python3.write_text(f"#!/bin/sh\nexit {status}\n")
    python3.chmod(python3.stat().st_mode | stat.S_IXUSR)
    # Stand-in for `uv run --no-sync python -m capability_verifier.evaluators route`.
    uv = bindir / "uv"
    uv.write_text(f"#!/bin/sh\nprintf '%s\\n' '{route}'\n")
    uv.chmod(uv.stat().st_mode | stat.S_IXUSR)
    env = {
        "PATH": f"{bindir}{os.pathsep}/usr/bin{os.pathsep}/bin",
        "EVALUATORS": evaluators,
        "EVALUATOR_COMMIT": "",
        "EVALUATOR_REPOSITORY": "",
        "EVALUATOR_TAG": "",
        "RUNNER_TEMP": str(tmp_path),
    }
    done = subprocess.run(
        ["bash", "-e", "-c", _step_script()],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    notes = list((work / "evaluator-results").rglob("NO-MEDIA-RESULTS.txt"))
    return done, notes


def test_the_step_script_is_found():
    assert "capability_verifier.scenario_parameters" in _step_script()


def test_status_10_is_a_world_document_and_fails_without_a_pin(tmp_path):
    done, notes = _run(tmp_path, 10)
    assert done.returncode != 0
    assert "evaluator-commit" in done.stderr
    assert not notes


def test_status_11_is_no_world_document_and_writes_the_note(tmp_path):
    done, notes = _run(tmp_path, 11)
    assert done.returncode == 0, done.stderr
    assert len(notes) == 1
    assert "no world document" in notes[0].read_text(encoding="utf-8")


@pytest.mark.parametrize("status", [0, 1, 2, 12, 127, 137])
def test_any_other_status_fails_without_the_note(tmp_path, status):
    done, notes = _run(tmp_path, status)
    assert done.returncode != 0
    assert "could not tell whether the evidence has a world document" in done.stderr
    assert not notes


def test_an_empty_declaration_is_skip_with_no_world_check_and_no_scenario_card(tmp_path):
    # capability-verifier v4.0.0 removed the undeclared Scenario fallback: no line, no card.
    done, notes = _run(tmp_path, 10, evaluators="")
    assert done.returncode == 0, done.stderr
    assert not notes
    skip = tmp_path / "work" / "evaluator-results" / "NO-SCENARIO-RESULTS.txt"
    assert skip.read_text(encoding="utf-8") == "no scenario evaluator declared\n"
    assert not (tmp_path / "work" / "evaluator-results" / "livingproof-scenario-media").exists()
