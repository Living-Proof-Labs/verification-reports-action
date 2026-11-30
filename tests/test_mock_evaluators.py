# SPDX-License-Identifier: Apache-2.0
"""Mock evaluators, moved from livingproof-evaluator (#147).

Two plainly fake advisory evaluators write card information only. These are
livingproof-evaluator's four mock tests, unchanged except for where the mocks live
(`mock/` here, `src/` there) and where the contract schemas come from (the pinned
livingproof-evaluator release).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib

import pytest

from mock_support import ROOT, SCHEMA_ROOT, load_json, schema_errors

MOCKS = {"a": "Mock Evaluator A", "b": "Mock Evaluator B"}
LABEL = "demo data from mock evaluators"


def descriptor(name: str) -> dict:
    return load_json(ROOT / "mock" / f"mock-evaluator-{name}.json")


@pytest.mark.parametrize("name", sorted(MOCKS))
def test_mock_descriptor_is_a_valid_advisory_implementation(name):
    document = descriptor(name)
    assert schema_errors(load_json(SCHEMA_ROOT / "implementation.schema.json"), document) == []
    assert document["id"] == f"mock-evaluator-{name}"
    assert (document["kind"], document["grading"]) == ("advisory", "none")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    # The loader installs this repository's root at the descriptor's commit.
    assert document["package"]["name"] == project["project"]["name"]
    assert project["build-system"]["build-backend"]
    module = document["entrypoint"]["module"]
    assert "mock" in module
    packages = project["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"]
    assert f"mock/{module}" in packages
    assert (ROOT / "mock" / module / "__main__.py").is_file()


def _evidence(tmp_path, count=2):
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    results = []
    for index in range(1, count + 1):
        data = json.dumps({"trial": index}).encode()
        (evidence / f"trial-{index:02d}.json").write_bytes(data)
        results.append(
            {
                "index": index,
                "path": f"trial-{index:02d}.json",
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    manifest = evidence / "manifest.json"
    manifest.write_text(
        json.dumps({"format": "livingproof-hallway-evidence/2.0.0", "trials": {"results": results}})
    )
    return manifest, results


def _run(name, manifest, out):
    document = descriptor(name)
    values = {"evidence_manifest": str(manifest), "result": str(out)}
    arguments = [
        re.sub(r"\{(\w+)\}", lambda match: values[match[1]], item)
        for item in document["arguments"]
        if isinstance(item, str)
    ]
    env = dict(os.environ, PYTHONPATH=str(ROOT / "mock"))
    return subprocess.run(
        [sys.executable, "-m", document["entrypoint"]["module"], *arguments],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


@pytest.mark.parametrize("name", sorted(MOCKS))
def test_mock_writes_a_trial_bound_card_only_result(tmp_path, name):
    manifest, results = _evidence(tmp_path)
    out = tmp_path / "out" / "result.json"
    completed = _run(name, manifest, out)
    assert completed.returncode == 0, completed.stderr
    document = json.loads(out.read_text())
    assert schema_errors(load_json(SCHEMA_ROOT / "evaluator-result.schema.json"), document) == []
    assert document["format"] == descriptor(name)["result"]
    assert document["evaluator"]["id"] == descriptor(name)["id"]
    assert document["descriptor"]["title"] == MOCKS[name]
    assert LABEL in document["descriptor"]["purpose"].lower()
    assert LABEL in document["advisory"]["summary"].lower()
    assert document["advisory"]["trials"] == [
        {"index": item["index"], "observation_sha256": item["sha256"]} for item in results
    ]
    # Card information only: no details file, no scenario or integrity payload.
    assert set(document["advisory"]) == {"summary", "details", "trials"}
    assert "scenario" not in document and "integrity" not in document


def test_mock_refuses_an_observation_that_does_not_match_its_digest(tmp_path):
    manifest, _ = _evidence(tmp_path, count=1)
    (manifest.parent / "trial-01.json").write_text("changed")
    out = tmp_path / "out" / "result.json"
    completed = _run("a", manifest, out)
    assert completed.returncode == 2
    assert descriptor("a")["exit_codes"]["2"] == "refused"
    assert not out.exists()
