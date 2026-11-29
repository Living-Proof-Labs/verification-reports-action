# SPDX-License-Identifier: Apache-2.0
"""A Scenario descriptor with the catalog-root conditionals passes the Action's check.

livingproof-evaluator v1.13.0 added the optional {specs_root} and {worlds_root}
inputs, written as {"if": "specs_root", "then": [...]} items in the argument lists.
The Action validates every declared descriptor with the pinned capability-verifier
loader (VERIFIER_API_SHA), which checks it against the implementation schema of the
evaluator contract that release pins. Before capability-verifier v4.2.0 that contract
was v1.12.1, which refuses the conditionals: "descriptor does not match the
implementation schema" (Released Reports Action smoke on scenario PR 78, run
46217285674). The fixture is livingproof-evaluator.json from
livingproof-evaluator-scenario PR 78 at e805f35360cd1560aec48cd18aad3e9546bfc170.

The loader runs as released. Only its outside world is stood in: the contract tag
resolves to the commit the loader pins, and the contract schemas are served from the
schemas the same capability-verifier release vendors for its own tests.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from test_evaluators_run import verifier_src

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTOR = ROOT / "tests/fixtures/catalog-roots/scenario-e805f35.json"
LINE = (
    "Living-Proof-Labs/livingproof-evaluator-scenario@"
    "e805f35360cd1560aec48cd18aad3e9546bfc170/livingproof-evaluator.json"
)
CONTRACT_REPOSITORY = "Living-Proof-Labs/livingproof-evaluator"


@pytest.fixture(scope="module")
def loader():
    src = verifier_src()
    import capability_verifier.evaluators as module

    return module, src.parent / "tests/fixtures/evaluator-schemas"


def _prepare(module, schemas: Path, raw: bytes):
    pinned_tag, pinned_commit = module._PINNED_CONTRACT

    def fetch(url: str) -> bytes:
        prefix = f"https://raw.githubusercontent.com/{CONTRACT_REPOSITORY}/{pinned_commit}/schema/"
        if url.startswith(prefix):
            path = schemas / url[len(prefix) :]
            if path.is_file():
                return path.read_bytes()
        raise module.NotFound(url)

    def resolve(repository, tag):
        assert (repository, tag) == (CONTRACT_REPOSITORY, pinned_tag), (repository, tag)
        return pinned_commit

    def run(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, "", "")

    return module.prepare(LINE, fetch=fetch, resolve=resolve, run=run, injected={LINE: raw})


def test_the_fixture_is_scenario_pr_78_with_both_conditionals():
    document = json.loads(DESCRIPTOR.read_text(encoding="utf-8"))
    conditionals = [
        item["if"]
        for arguments in (document["arguments"], document["media"]["arguments"])
        for item in arguments
        if isinstance(item, dict)
    ]
    assert conditionals == ["specs_root", "worlds_root", "specs_root", "worlds_root"]


def test_the_pinned_loader_pins_evaluator_contract_v1_13_0(loader):
    module, _schemas = loader
    assert module._PINNED_CONTRACT == ("v1.13.0", "109f25cbe83ad0f01f6f773737c10e7fb5092dec")


def test_a_catalog_root_descriptor_passes_the_actions_descriptor_check(loader):
    module, schemas = loader
    prepared = _prepare(module, schemas, DESCRIPTOR.read_bytes())
    assert [item.document["id"] for item in prepared] == ["livingproof-scenario"]
    assert prepared[0].document == json.loads(DESCRIPTOR.read_text(encoding="utf-8"))


def test_a_misnamed_conditional_is_still_refused(loader):
    module, schemas = loader
    document = json.loads(DESCRIPTOR.read_text(encoding="utf-8"))
    document["arguments"][-1]["if"] = "worlds_dir"
    with pytest.raises(module.Refusal, match="implementation schema"):
        _prepare(module, schemas, json.dumps(document).encode("utf-8"))
