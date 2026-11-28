# SPDX-License-Identifier: Apache-2.0
"""``python -m example_trial_count MANIFEST [--media DIR] --out RESULT``.

Reads a hallway evidence manifest and writes one advisory result document. Exit 0 with
the result, exit 2 when the manifest cannot be read.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="example_trial_count")
    parser.add_argument("manifest")
    parser.add_argument("--media")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    path = Path(args.manifest)
    try:
        data = path.read_bytes()
        manifest = json.loads(data)
        trials = manifest["trials"]
    except (OSError, ValueError, KeyError) as exc:
        print(f"cannot read the evidence manifest: {exc}", file=sys.stderr)
        return 2
    count = len(trials)
    icon = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16">'
        '<rect width="16" height="16" fill="none"/></svg>'
    )
    result = {
        "format": "livingproof-evaluator-result/1.3.0",
        "evaluator": {
            "id": "example-trial-count",
            "version": "0.1.0",
            "kind": "advisory",
            "execution": "deterministic",
            "display_name": "Trial count",
            "publisher": "Test fixture",
            "icon": icon,
        },
        "inputs": [
            {
                "role": "evidence-manifest",
                "uri": "evidence/manifest.json",
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        ],
        "timestamps": {
            "started_at": "2026-11-26T00:00:00Z",
            "completed_at": "2026-11-26T00:00:01Z",
        },
        "descriptor": {
            "title": "Trial count",
            "purpose": "Counts the recorded trials. It does not grade the robot.",
            "version": "0.1.0",
            "tier": "observation",
            "icon": icon,
            "icon_accessible_name": "Trial count",
        },
        "advisory": {
            "summary": f"The evidence records {count} trial(s).",
            "details": "A test evaluator added by its descriptor only. Nothing here is a grade.",
        },
    }
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
