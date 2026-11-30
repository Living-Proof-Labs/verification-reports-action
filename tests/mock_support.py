# SPDX-License-Identifier: Apache-2.0
"""Contract schema loaders for the mock evaluator tests (#147).

The schemas come from the livingproof-evaluator release pinned as a test dependency
(`livingproof_evaluator_schema`), not from a copy in this repository.
"""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator
from livingproof_evaluator_schema import SCHEMA_ROOT as _SCHEMA_ROOT
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = Path(str(_SCHEMA_ROOT))


def load_json(path: Path) -> object:
    return json.loads(path.read_text())


def schema_registry() -> Registry:
    resources = []
    for path in SCHEMA_ROOT.rglob("*.schema.json"):
        contents = json.loads(path.read_text())
        resources.append((contents["$id"], Resource.from_contents(contents)))
    return Registry().with_resources(resources)


def schema_errors(schema: dict, instance: object) -> list[str]:
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema, registry=schema_registry())
    errors = sorted(validator.iter_errors(instance), key=lambda error: list(error.absolute_path))
    return [
        f"{'/'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}"
        for error in errors
    ]
