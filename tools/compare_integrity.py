# SPDX-License-Identifier: Apache-2.0
"""Compare Run Integrity from the declarative bundle with the previous command.

The pass/fail check runs livingproof-evaluator-run v1.9.0
(73176b6bf92067d805aaaa52b947cb5817976788) the previous way and diffs that
document against the bundle's Run Integrity result. capability-verifier v5 stores that
result with the ordinary evaluator results: in ``results[].evaluator_results``, found by
``evaluator.kind == "integrity"``, not in a separate slot. Timestamps and version
stamps are ignored. The compared view is the run status, the percentage, and
the findings.

``--baseline`` prints a second diff and does not change the exit code. Use it
for an older evaluator-run result. Differences there are a version change.

``--verdicts SNAPSHOT --report REPORT`` compares the Scenario side of one collected
``report.json`` with a committed view: the grades, the decisions, and each trial's
steps with their verdicts and findings. Only the evaluator version stamp is ignored.
A result placed twice, or not at all, is a difference.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

EVALUATOR_REPOSITORY = "https://github.com/Living-Proof-Labs/livingproof-evaluator-run.git"
EVALUATOR_COMMIT = "73176b6bf92067d805aaaa52b947cb5817976788"
TIME_KEYS = {"timestamps", "started_at", "completed_at", "generated_at", "created_at", "timestamp"}


def strip_stamps(value, parent=None):
    """Drop timestamps and the version stamps on an evaluator or a descriptor."""
    if isinstance(value, dict):
        kept = {}
        for key, item in value.items():
            if key in TIME_KEYS:
                continue
            if key == "version" and parent in {"evaluator", "descriptor"}:
                continue
            kept[key] = strip_stamps(item, key)
        return kept
    if isinstance(value, list):
        return [strip_stamps(item, parent) for item in value]
    return value


def view(document: dict) -> dict:
    integrity = document.get("integrity") if isinstance(document.get("integrity"), dict) else {}
    run = integrity.get("run") if isinstance(integrity.get("run"), dict) else {}
    findings = integrity.get("findings")
    if findings is None:
        findings = integrity.get("checks")
    return {
        "status": run.get("test_system_status"),
        "percentage": run.get("percentage"),
        "findings": strip_stamps(findings, "findings"),
        "integrity": strip_stamps(integrity, "integrity"),
    }


def is_integrity(document: object) -> bool:
    evaluator = document.get("evaluator") if isinstance(document, dict) else None
    return isinstance(evaluator, dict) and evaluator.get("kind") == "integrity"


def _evaluator_results(bundle: dict) -> list[tuple[dict, list]]:
    results = bundle.get("results") if isinstance(bundle.get("results"), list) else []
    return [
        (result, result["evaluator_results"])
        for result in results
        if isinstance(result, dict) and isinstance(result.get("evaluator_results"), list)
    ]


def documents_from_bundle(bundle: dict) -> list[dict]:
    """Run Integrity results, read like any other evaluator result."""
    return [
        document
        for _, documents in _evaluator_results(bundle)
        for document in documents
        if is_integrity(document)
    ]


def results_without_integrity(bundle: dict) -> list:
    """The bundle's trial results with each Run Integrity result taken out.

    Run Integrity carries timestamps that differ between two collects of the same
    run, so it is compared on its own, by ``view``, and not with the other results.
    """
    results = json.loads(json.dumps(bundle.get("results") or []))
    for result in results:
        if isinstance(result, dict) and isinstance(result.get("evaluator_results"), list):
            result["evaluator_results"] = [
                document for document in result["evaluator_results"] if not is_integrity(document)
            ]
    return results


def _evaluator_id(document: dict) -> object:
    evaluator = document.get("evaluator") if isinstance(document, dict) else None
    return evaluator.get("id") if isinstance(evaluator, dict) else None


def paired_documents(documents: list[dict], evaluator_id: object) -> list[dict]:
    """Every result from the evaluator with this id. A result with no id pairs with nothing."""
    if evaluator_id is None:
        return []
    return [document for document in documents if _evaluator_id(document) == evaluator_id]


def different(left: dict, right: dict) -> bool:
    return view(left) != view(right)


def checkout(dest: Path) -> Path:
    if not (dest / ".git").is_dir():
        dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "git",
                "clone",
                "--filter=blob:none",
                "--no-checkout",
                EVALUATOR_REPOSITORY,
                str(dest),
            ],
            check=True,
        )
    head = subprocess.run(
        ["git", "-C", str(dest), "rev-parse", "HEAD"], capture_output=True, text=True
    )
    if head.stdout.strip() != EVALUATOR_COMMIT:
        subprocess.run(
            ["git", "-C", str(dest), "fetch", "--depth", "1", "origin", EVALUATOR_COMMIT],
            check=True,
        )
        subprocess.run(["git", "-C", str(dest), "checkout", "--detach", "FETCH_HEAD"], check=True)
    subprocess.run(["uv", "sync", "--locked"], cwd=dest, check=True)
    return dest


def run_previous(checkout_dir: Path, evidence: Path, media: Path | None, out: Path) -> dict:
    command = ["uv", "run", "--no-sync", "python", "-m", "livingproof_evaluator_run", str(evidence)]
    if media is not None:
        command += ["--media", str(media)]
    command += ["--out", str(out)]
    env = os.environ.copy()
    env["PYTHONPATH"] = "src"
    completed = subprocess.run(command, cwd=checkout_dir, env=env, capture_output=True, text=True)
    if completed.returncode != 0:
        sys.stderr.write(completed.stderr)
        raise SystemExit(completed.returncode or 1)
    return json.loads(out.read_text(encoding="utf-8"))


def print_view(label: str, document: dict) -> None:
    shown = view(document)
    print(f"## {label}")
    print(f"status: {shown['status']}")
    print(f"percentage: {shown['percentage']}")
    print("findings:")
    print(json.dumps(shown["findings"], indent=2, sort_keys=True))


def scenario_view(report: dict) -> dict:
    """The grade, the decisions and the Scenario steps of one collected report.json."""
    bundle = report["source_bundle"]
    assessment = bundle["assessment"]
    runs = [item for item in assessment.get("runs") or [] if isinstance(item, dict)]
    decisions = [item for item in assessment.get("decisions") or [] if isinstance(item, dict)]
    scenarios = []
    for result in bundle.get("results") or []:
        if not isinstance(result, dict):
            continue
        for document in result.get("evaluator_results") or []:
            if not isinstance(document, dict):
                continue
            scenario = (
                document.get("scenario") if isinstance(document.get("scenario"), dict) else {}
            )
            steps = scenario.get("steps")
            if not isinstance(steps, list):
                continue
            evaluator = (
                document.get("evaluator") if isinstance(document.get("evaluator"), dict) else {}
            )
            scenarios.append(
                {
                    "result_id": result.get("id"),
                    "trial_id": scenario.get("trial_id"),
                    "evaluator": evaluator.get("id"),
                    "steps": [
                        {
                            "id": step.get("id"),
                            "verdict": step.get("verdict"),
                            "summary": step.get("summary"),
                        }
                        for step in steps
                        if isinstance(step, dict)
                    ],
                }
            )
    return {
        "grades": [
            item.get("grade") for item in report.get("summaries") or [] if isinstance(item, dict)
        ],
        "run_grades": [item.get("grade") for item in runs],
        "rationales": [item.get("rationale") for item in runs],
        "decisions": [
            {
                "result_id": item.get("result_id"),
                "status": item.get("status"),
                "reason": item.get("reason"),
            }
            for item in decisions
        ],
        "scenarios": scenarios,
    }


def compare_scenario(report_path: Path, snapshot_path: Path) -> int:
    """Exit 0 when the report's Scenario view equals the committed one."""
    found = scenario_view(_load(report_path))
    expected = _load(snapshot_path)
    if found == expected:
        print(f"no difference: {report_path} matches {snapshot_path}")
        return 0
    for key in sorted(set(found) | set(expected)):
        if found.get(key) != expected.get(key):
            print(f"{key} differs")
            print(f"  expected: {json.dumps(expected.get(key), sort_keys=True)}")
            print(f"  found:    {json.dumps(found.get(key), sort_keys=True)}")
    return 1


ADVISORY_CUE = re.compile(r"""eval-cue['"]>Advisory<""")
NOT_RUN = re.compile(r"NOT RUN")


def run_folders(root: Path) -> dict[str, Path]:
    found = {}
    for path in sorted(root.rglob("run.json")):
        if path.is_file() and not path.is_symlink():
            found[path.parent.relative_to(root).as_posix()] = path.parent
    return found


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def file_bytes(folder: Path, relative: str) -> dict[str, bytes]:
    base = folder / relative
    if not base.exists():
        return {}
    found = {}
    paths = [base] if base.is_file() else sorted(item for item in base.rglob("*") if item.is_file())
    for path in paths:
        if path.is_symlink():
            raise SystemExit(f"{path} is a symlink")
        found[path.relative_to(folder).as_posix()] = path.read_bytes()
    return found


def compare_on_off(
    on_root: Path,
    off_root: Path,
    *,
    grade: str | None = None,
    advisory_lines: int | None = None,
) -> int:
    """Compare two collected reports. Exit 0 when grade, scenario, integrity and evidence match.

    The on report has one advisory card per advisory line. The off report has
    none, and no extra NOT RUN placeholder.
    """
    on_runs = run_folders(on_root)
    off_runs = run_folders(off_root)
    if on_runs.keys() != off_runs.keys() or not on_runs:
        print(f"run folders differ: {sorted(on_runs)} vs {sorted(off_runs)}")
        return 1
    failed = False
    for key in sorted(on_runs):
        on = on_runs[key]
        off = off_runs[key]
        on_report = _load(on / "report.json")
        off_report = _load(off / "report.json")
        on_grades = [
            item.get("grade") for item in on_report.get("summaries") or [] if isinstance(item, dict)
        ]
        off_grades = [
            item.get("grade")
            for item in off_report.get("summaries") or []
            if isinstance(item, dict)
        ]
        if on_grades != off_grades:
            print(f"{key}: grades differ {on_grades} vs {off_grades}")
            failed = True
        if grade is not None and grade not in on_grades:
            print(f"{key}: grade is {on_grades}, expected {grade}")
            failed = True
        on_bundle = on_report.get("source_bundle") if isinstance(on_report, dict) else {}
        off_bundle = off_report.get("source_bundle") if isinstance(off_report, dict) else {}
        if not isinstance(on_bundle, dict) or not isinstance(off_bundle, dict):
            print(f"{key}: report has no source bundle")
            return 1
        if results_without_integrity(on_bundle) != results_without_integrity(off_bundle):
            print(f"{key}: scenario results differ")
            failed = True
        on_integrity = documents_from_bundle(on_bundle)
        off_integrity = documents_from_bundle(off_bundle)
        if not on_integrity or not off_integrity:
            print(f"{key}: a report has no Run Integrity result to compare")
            failed = True
        if len(on_integrity) != len(off_integrity) or any(
            different(left, right) for left, right in zip(on_integrity, off_integrity)
        ):
            print(f"{key}: Run Integrity differs")
            failed = True
        if file_bytes(on, "evidence") != file_bytes(off, "evidence"):
            print(f"{key}: evidence bytes differ")
            failed = True
        on_html = (on / "report.html").read_text(encoding="utf-8")
        off_html = (off / "report.html").read_text(encoding="utf-8")
        on_cards = len(ADVISORY_CUE.findall(on_html))
        off_cards = len(ADVISORY_CUE.findall(off_html))
        if advisory_lines is not None and on_cards != advisory_lines:
            print(f"{key}: advisory cards {on_cards}, expected {advisory_lines}")
            failed = True
        if off_cards != 0:
            print(f"{key}: advisory-off report has {off_cards} advisory cards")
            failed = True
        if len(NOT_RUN.findall(on_html)) != len(NOT_RUN.findall(off_html)):
            print(f"{key}: NOT RUN placeholder differs")
            failed = True
        if "placeholder" in off_html.lower():
            print(f"{key}: advisory-off report contains a placeholder")
            failed = True
    if failed:
        return 1
    print("no difference")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--media", type=Path)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument(
        "--evaluator", type=Path, default=Path("/tmp/livingproof-evaluator-run-v1.9.0")
    )
    parser.add_argument("--out", type=Path, default=Path("/tmp/integrity-previous.json"))
    parser.add_argument("--on", type=Path, help="collected report with advisory lines")
    parser.add_argument("--off", type=Path, help="collected report without advisory lines")
    parser.add_argument("--grade", help="robot grade both reports must show")
    parser.add_argument(
        "--advisory-lines", type=int, help="advisory cards expected on the on report"
    )
    parser.add_argument("--verdicts", type=Path, help="committed Scenario view to compare with")
    parser.add_argument("--report", type=Path, help="collected report.json for --verdicts")
    args = parser.parse_args(argv)
    if args.verdicts is not None or args.report is not None:
        if args.verdicts is None or args.report is None:
            parser.error("--verdicts and --report are used together")
        return compare_scenario(args.report, args.verdicts)
    if args.on is not None or args.off is not None:
        if args.on is None or args.off is None:
            parser.error("--on and --off are used together")
        return compare_on_off(
            args.on,
            args.off,
            grade=args.grade,
            advisory_lines=args.advisory_lines,
        )
    if args.evidence is None or args.bundle is None:
        parser.error("--evidence and --bundle are required")
    previous = run_previous(checkout(args.evaluator), args.evidence, args.media, args.out)
    bundle = json.loads(args.bundle.read_text(encoding="utf-8"))
    stored = documents_from_bundle(bundle)
    print_view("previous command", previous)
    if not stored:
        print("bundle has no Run Integrity result; at least one is required")
        return 1
    # A run may carry several Run Integrity results. The ones compared are the results of the
    # evaluator the previous command ran, matched by evaluator.id: every one of them is
    # compared, and a result with no evaluator.id is never paired with another that has none.
    previous_id = _evaluator_id(previous)
    if previous_id is None:
        print(
            "the previous command's result names no evaluator.id, so no bundle result can be "
            "matched to it"
        )
        return 1
    same = paired_documents(stored, previous_id)
    if not same:
        print(
            f"bundle has {len(stored)} Run Integrity results and none from evaluator "
            f"{previous_id!r}; at least one is required"
        )
        return 1
    failed = False
    for index, document in enumerate(same, start=1):
        print_view(f"bundle ({index} of {len(same)})", document)
        if different(previous, document):
            failed = True
            print(f"difference in bundle result {index}: status, percentage, or findings")
    if not failed:
        print("no difference")
    if args.baseline is not None:
        baseline_doc = json.loads(args.baseline.read_text(encoding="utf-8"))
        if "assessment" in baseline_doc:
            baseline_docs = paired_documents(documents_from_bundle(baseline_doc), previous_id)
            baseline_doc = baseline_docs[0] if baseline_docs else {}
        print_view("baseline (version change, not a pass/fail)", baseline_doc)
        if any(different(document, baseline_doc) for document in same):
            print("version change: the baseline view differs")
        else:
            print("version change: none")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
