# SPDX-License-Identifier: Apache-2.0
"""Write one mock advisory result: card information only, bound to every trial.

A mock checks nothing. It reads the evidence manifest only to name the trials it
was given, refuses an observation whose bytes do not match the manifest digest,
and writes title, purpose and a one-line summary. The report shows its default
card content. Exit 0 writes a result; exit 2 is a refusal and writes nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

VERSION = "0.0.0"
RESULT_FORMAT = "livingproof-evaluator-result/1.3.0"
LABEL = "Demo data from mock evaluators."
ICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
    '<rect width="16" height="16" fill="none"/></svg>'
)
MOCKS = {"a": "Mock Evaluator A", "b": "Mock Evaluator B"}


class Refused(Exception):
    pass


def _trials(manifest: Path) -> list[dict]:
    try:
        document = json.loads(manifest.read_bytes())
        entries = document["trials"]["results"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise Refused(f"unreadable evidence manifest: {exc}") from exc
    if not isinstance(entries, list) or not entries:
        raise Refused("the evidence manifest lists no trials")
    trials = []
    for entry in entries:
        try:
            index, path, digest = entry["index"], entry["path"], entry["sha256"]
            data = (manifest.parent / path).read_bytes()
        except (OSError, KeyError, TypeError) as exc:
            raise Refused(f"unreadable trial entry: {exc}") from exc
        if hashlib.sha256(data).hexdigest() != digest:
            raise Refused(f"trial {index} observation does not match its digest")
        trials.append({"index": index, "path": path, "sha256": digest})
    return trials


def result(name: str, manifest: Path, started: datetime) -> dict:
    title = MOCKS[name]
    trials = _trials(manifest)
    listed = ", ".join(str(trial["index"]) for trial in trials)
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    return {
        "format": RESULT_FORMAT,
        "evaluator": {
            "id": f"mock-evaluator-{name}",
            "version": VERSION,
            "kind": "advisory",
            "execution": "deterministic",
            "display_name": title,
            "publisher": "Living Proof Labs (mock)",
            "icon": ICON,
        },
        "inputs": [
            {
                "role": "evidence-manifest",
                "uri": manifest.name,
                "sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
            },
            *(
                {"role": "observation", "uri": trial["path"], "sha256": trial["sha256"]}
                for trial in trials
            ),
        ],
        "timestamps": {
            "started_at": started.strftime(stamp),
            "completed_at": datetime.now(UTC).strftime(stamp),
        },
        "descriptor": {
            "title": title,
            "purpose": f"{LABEL} {title} is a plainly fake evaluator. It checks nothing.",
            "version": VERSION,
            "tier": "observation",
            "icon": ICON,
            "icon_accessible_name": title,
        },
        "advisory": {
            "summary": f"{LABEL} {title} was given trial {listed} and checked nothing.",
            "details": (
                f"{LABEL} {title} demonstrates an evaluator card with card information "
                "only. It does not grade, observe or check the run."
            ),
            "trials": [
                {"index": trial["index"], "observation_sha256": trial["sha256"]} for trial in trials
            ],
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m livingproof_evaluator_mock",
        description="Write a mock advisory result. Demo data from mock evaluators.",
    )
    parser.add_argument("--mock", choices=sorted(MOCKS), required=True)
    parser.add_argument("evidence_manifest", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    started = datetime.now(UTC)
    try:
        document = result(args.mock, args.evidence_manifest, started)
    except Refused as exc:
        print(f"{MOCKS[args.mock]} refused: {exc}", file=sys.stderr)
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
