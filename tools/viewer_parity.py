#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build the reports section through src/site_action.py with and without trusted-viewer inputs.

va#75 moved the renderer into the pinned reporter; va#74's trusted-viewer and publication
hooks stay in the action. This drives `run_site_action` three times in a row into one
`published/` tree, the way successive deploys do, from one real G1 run (a Health advisory
with its recording) and the Health viewer release asset, and writes a SHA256SUMS list per
case. Run it on the commit before the move and on the commit after; the lists must match.

    python3 tools/viewer_parity.py OUT_DIR --run DIR --viewer FILE

Cases: `plain` (no viewer inputs), `viewer` (fresh selection and an approved history),
`viewer-history-only` (the third publication drops fresh selection but keeps the approval).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tools")]

CALLER = "Living-Proof-Labs/verification-reports-action"
EVALUATOR = "Living-Proof-Labs/livingproof-evaluator-health@v1.2.0/livingproof-evaluator.json"
DATES = {
    "1001": "2026-11-28T06:00:00Z",
    "1002": "2026-11-29T06:00:00Z",
    "1003": "2027-02-01T06:00:00Z",
}


def write_checksums(folder: Path) -> None:
    """The run folder's SHA256SUMS as the site writes it, so the same input runs on any tree."""
    names = sorted(
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and p.name != "SHA256SUMS"
    )
    lines = [f"{hashlib.sha256((folder / n).read_bytes()).hexdigest()}  {n}" for n in names]
    (folder / "SHA256SUMS").write_text("\n".join(lines) + "\n" if lines else "", encoding="utf-8")


def digests(root: Path) -> str:
    return "".join(
        f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(root).as_posix()}\n"
        for p in sorted(root.rglob("*"))
        if p.is_file()
    )


def publication(work: Path, source: Path, number: str, *, trusted: bool, history: bool) -> None:
    from site_action import run_site_action

    folder = work / f"in-{number}" / "run"
    shutil.copytree(source, folder)
    record = json.loads((folder / "run.json").read_bytes())
    record["run"]["id"] = number
    record["run"]["created"] = DATES[number]
    record["run"]["url"] = f"https://github.com/{CALLER}/actions/runs/{number}"
    (folder / "run.json").write_text(json.dumps(record))
    write_checksums(folder)
    run_site_action(
        {
            "GITHUB_WORKSPACE": str(work),
            "GITHUB_REPOSITORY": CALLER,
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_RUN_ID": number,
            "INPUT_RUNS_DIR": str(folder.parent),
            "INPUT_OUTPUT_DIR": "published",
            "INPUT_RESTORE_HISTORY": "false",
            "INPUT_UPLOAD_ARTIFACT": "false",
            "INPUT_EVALUATORS": "evaluators.yml",
            "INPUT_TRUSTED_VIEWERS": str(work / "evaluators.json") if trusted else "",
            "INPUT_HISTORICAL_VIEWERS": str(work / "history.json") if history else "",
        }
    )


def case(name: str, source: Path, viewer: Path, out: Path) -> None:
    import viewer_release

    registry = json.loads((ROOT / "config/viewers/evaluators.json").read_text())
    approved = json.loads(json.dumps(registry))
    approved[0]["evaluator"]["version"] = "1.2.0"
    trial = json.loads((source / "health.json").read_bytes())["trials"][0]["trial"]
    approved[0]["approved_trials"] = [trial]
    viewer_release.fetch_release_viewer = lambda entry: viewer.read_bytes()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "evaluators.yml").write_text(f"- {EVALUATOR}\n")
        (work / "evaluators.json").write_text(json.dumps(registry))
        (work / "history.json").write_text(json.dumps(approved))
        plans = {
            "plain": [(False, False)] * 3,
            "viewer": [(True, False), (True, True), (True, True)],
            "viewer-history-only": [(True, False), (True, True), (False, True)],
        }[name]
        for number, (trusted, history) in zip(DATES, plans, strict=True):
            publication(work, source, number, trusted=trusted, history=history)
        text = digests(work / "published")
    (out / f"{name}.SHA256SUMS").write_text(text, encoding="utf-8")
    print(f"{name}: {len(text.splitlines())} files")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument(
        "--run", type=Path, required=True, help="one run folder of a real G1 report"
    )
    parser.add_argument(
        "--viewer", type=Path, required=True, help="the Health viewer release asset"
    )
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)
    for name in ("plain", "viewer", "viewer-history-only"):
        case(name, args.run, args.viewer, args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
