# SPDX-License-Identifier: Apache-2.0
"""The schemas the loader tests stand in are the pinned contract's own schemas.

test_catalog_root_descriptor.py and the descriptor-only harness serve the evaluator
contract schemas from the copy the pinned capability-verifier vendors under
tests/fixtures/evaluator-schemas, instead of fetching them. In a real run the loader
fetches them from livingproof-evaluator at the commit _PINNED_CONTRACT names. This
test fetches every vendored schema that way, with the loader's own fetch, and requires
the bytes to match, so a vendored copy that drifts from the contract the Action
actually enforces fails here rather than hiding behind the stand-in.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from test_evaluators_run import verifier_src

CONTRACT_REPOSITORY = "Living-Proof-Labs/livingproof-evaluator"


@pytest.fixture(scope="module")
def loader():
    src = verifier_src()
    import capability_verifier.evaluators as module

    return module, src.parent / "tests/fixtures/evaluator-schemas"


def _vendored(schemas: Path) -> list[Path]:
    return sorted(path for path in schemas.rglob("*.json") if path.is_file())


def test_the_pinned_loader_vendors_the_implementation_and_descriptor_schemas(loader):
    _module, schemas = loader
    names = {path.relative_to(schemas).as_posix() for path in _vendored(schemas)}
    assert {"implementation.schema.json", "descriptor.schema.json"} <= names


def test_every_vendored_schema_matches_the_pinned_contract_commit(loader):
    module, schemas = loader
    _tag, commit = module._PINNED_CONTRACT
    base = f"https://raw.githubusercontent.com/{CONTRACT_REPOSITORY}/{commit}/schema/"
    drifted = []
    for path in _vendored(schemas):
        name = path.relative_to(schemas).as_posix()
        if module.fetch_bytes(base + name) != path.read_bytes():
            drifted.append(name)
    assert drifted == [], f"vendored schemas differ from contract {commit}: {drifted}"
