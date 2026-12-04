# SPDX-License-Identifier: Apache-2.0
"""Transport checks for the completed public Verifier output, not a mock robot."""

import hashlib
import json
from pathlib import Path

import pytest

import evaluators_run
from declared_output import consume_downloaded

COMMIT = "a" * 40
LINE = "example/check@v1.0.0/evaluator.json"


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def setup(tmp_path, grade="PASS"):
    evidence = tmp_path / "evidence/test-evidence-stock/manifest.json"
    write(evidence, {"transport": "synthetic"})
    digest = hashlib.sha256(evidence.read_bytes()).hexdigest()
    verified = tmp_path / "verified/test-verified-stock"
    lines = [] if grade is None else [LINE]
    provenance = [{"line": line, "outcome": "result"} for line in lines]
    decisions = [] if grade is None else [{"result_id": "one", "status": grade}]
    judgment = {"decisions": decisions, "input_sha256": digest, "provenance": provenance}
    if grade:
        judgment["grade"] = grade
    bundle = {
        "producer": {"id": "capability-verifier", "version": "1.0.0", "commit": COMMIT},
        "results": [{"id": "one", "provenance": {"input_sha256": digest}, "evidence": []}],
        "assessment": {"decisions": decisions, "runs": [{"grade": grade}]},
    }
    write(verified / "judgments.json", judgment)
    write(verified / "evaluators/evaluators-provenance.json", provenance)
    write(verified / "bundle/manifest.json", bundle)
    plan = {
        "evaluators": {"lines": lines},
        "definitions": [
            {
                "execution": "capability-verifier",
                "artifactPrefix": "test-",
                "configurations": ["stock"],
                "provenance": [
                    {"name": "capability-verifier", "commit": COMMIT, "tag": "v1.0.0"},
                    {
                        "name": "livingproof-capability-report",
                        "tag": "v4.0.11",
                        "digest": "sha256:" + "b" * 64,
                    },
                ],
            }
        ],
    }
    target = tmp_path / "reports/test-capability-report-stock"
    target.mkdir(parents=True)
    (target / "report.html").write_text("previous")
    return plan, verified, target


def renderer(image, manifest, out, links):
    assert links is None
    bundle = json.loads(manifest.read_bytes())
    for name in ("report.json", "report.html", "report.md", "report.txt"):
        (out / name).write_text(json.dumps(bundle))


@pytest.mark.parametrize("grade", [None, "PASS", "FAIL"])
def test_consumes_all_declarations_once_without_a_loader(tmp_path, grade, monkeypatch):
    plan, verified, target = setup(tmp_path, grade)
    before = (verified / "bundle/manifest.json").read_bytes()
    monkeypatch.setattr(evaluators_run, "executable_lines", lambda *a: pytest.fail("kind filter"))
    monkeypatch.setattr(evaluators_run, "record_missing", lambda *a: pytest.fail("private helper"))
    consume_downloaded(plan, tmp_path, render=renderer)
    assert (verified / "bundle/manifest.json").read_bytes() == before
    assert (
        json.loads((target / "report.json").read_bytes())["assessment"]["runs"][0]["grade"] == grade
    )
    assert (target / "SHA256SUMS").is_file()


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "refused",
        "failure",
        "declaration",
        "source",
        "input",
        "grade",
        "uncited",
        "symlink",
        "render",
    ],
)
def test_refuses_without_replacing_previous_report(tmp_path, problem):
    plan, verified, target = setup(tmp_path)
    judgment = json.loads((verified / "judgments.json").read_bytes())
    if problem == "missing":
        (verified / "judgments.json").unlink()
    elif problem in {"refused", "failure"}:
        judgment["provenance"][0]["outcome"] = problem
        write(verified / "judgments.json", judgment)
        write(verified / "evaluators/evaluators-provenance.json", judgment["provenance"])
    elif problem == "declaration":
        plan["evaluators"]["lines"] = []
    elif problem == "source":
        plan["definitions"][0]["provenance"][0]["commit"] = "c" * 40
    elif problem in {"input", "grade"}:
        judgment["input_sha256" if problem == "input" else "grade"] = "changed"
        write(verified / "judgments.json", judgment)
    elif problem == "uncited":
        write(verified / "reports/extra.json", {})
    elif problem == "symlink":
        path = verified / "judgments.json"
        path.rename(verified / "other.json")
        path.symlink_to("other.json")

    def fail_render(*args):
        raise RuntimeError("renderer refused")

    with pytest.raises((ValueError, RuntimeError)):
        consume_downloaded(plan, tmp_path, render=fail_render if problem == "render" else renderer)
    assert (target / "report.html").read_text() == "previous"
    assert list(target.iterdir()) == [target / "report.html"]


def test_actual_collect_entry_refuses_missing_output(tmp_path, monkeypatch):
    plan, verified, target = setup(tmp_path)
    (verified / "judgments.json").unlink()
    write(tmp_path / "plan.json", plan)
    monkeypatch.setenv("INPUT_PLAN_PATH", str(tmp_path / "plan.json"))
    monkeypatch.setenv("INPUT_DOWNLOAD_ROOT", str(tmp_path))
    monkeypatch.setenv("INPUT_DECLARED_OUTPUT", "true")
    monkeypatch.delenv("INPUT_EVALUATORS", raising=False)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output.txt"))
    assert evaluators_run.main([]) == 2
    assert (tmp_path / "output.txt").read_text() == "failed=true\n"
    assert (target / "report.html").read_text() == "previous"


def test_production_pins_and_mode_are_not_activated():
    text = (Path(__file__).parents[1] / ".github/workflows/report.yml").read_text()
    assert "INPUT_DECLARED_OUTPUT" not in text
    assert "@a9fcc5f6ad87d6ad24fa6a844be6a0ac9bd540a7" in text


@pytest.mark.parametrize("missing", [False, True])
def test_cited_data_is_bound_and_required(tmp_path, missing):
    plan, verified, target = setup(tmp_path)
    data = b'{"samples": []}'
    path = verified / "bundle/manifest.json"
    bundle = json.loads(path.read_bytes())
    bundle["assessment"]["advisory_results"] = {
        "example": {
            "advisory": {
                "details_file": {
                    "uri": "recording.json",
                    "sha256": hashlib.sha256(data).hexdigest(),
                }
            }
        }
    }
    write(path, bundle)
    if not missing:
        (verified / "reports").mkdir()
        (verified / "reports/recording.json").write_bytes(data + b" ")
    with pytest.raises(ValueError):
        consume_downloaded(plan, tmp_path, render=renderer)
    assert (target / "report.html").read_text() == "previous"


def test_actual_collect_entry_refuses_missing_plan(tmp_path, monkeypatch):
    monkeypatch.setenv("INPUT_PLAN_PATH", str(tmp_path / "absent.json"))
    monkeypatch.setenv("INPUT_DECLARED_OUTPUT", "true")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output.txt"))
    assert evaluators_run.main([]) == 2
    assert (tmp_path / "output.txt").read_text() == "failed=true\n"
