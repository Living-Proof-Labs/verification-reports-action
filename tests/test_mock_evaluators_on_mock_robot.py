# SPDX-License-Identifier: Apache-2.0
"""Each mock evaluator runs on the Action's mock robot and writes the stored result (#147).

The evidence manifest lists the mock robot's one placeholder observation. The result,
less its run timestamps, must equal the committed one in tests/fixtures/mock-results.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest

from mock_support import ROOT

OBSERVATION = ROOT / "tests/fixtures/robot/expected/fixture-hallway/stock/evidence/observation.json"
STORED = ROOT / "tests/fixtures/mock-results"


@pytest.mark.parametrize("name", ["a", "b"])
def test_each_mock_writes_the_stored_result_on_the_mock_robot(tmp_path, name):
    shutil.copyfile(OBSERVATION, tmp_path / "observation.json")
    digest = hashlib.sha256(OBSERVATION.read_bytes()).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "format": "livingproof-hallway-evidence/2.0.0",
                "trials": {"results": [{"index": 1, "path": "observation.json", "sha256": digest}]},
            }
        )
    )
    descriptor = json.loads((ROOT / "mock" / f"mock-evaluator-{name}.json").read_text())
    out = tmp_path / "result.json"
    values = {"evidence_manifest": str(manifest), "result": str(out)}
    arguments = [values.get(item.strip("{}"), item) for item in descriptor["arguments"]]
    completed = subprocess.run(
        [sys.executable, "-m", descriptor["entrypoint"]["module"], *arguments],
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONPATH=str(ROOT / "mock")),
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    produced = json.loads(out.read_text())
    produced.pop("timestamps")
    assert produced == json.loads((STORED / f"mock-evaluator-{name}.json").read_text())
