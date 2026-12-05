# SPDX-License-Identifier: Apache-2.0
"""The Action writes nothing into a rendered report (#135).

capability-verifier's Run Integrity lines (``integrity-lines.txt``) were written after
every render and placed into report.md, report.txt and report.html. That is the
verifier's own text, not something the evaluator declared through the contract, so the
Action neither writes nor places it. Each test fails when either call comes back.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from evaluators_run import apply_configuration
from test_evaluators_run import (
    _integrity_document,
    _records,
    _verdict,
    integrity_documents,
    verifier_src,
)

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("report.md", "report.txt", "report.html")


@pytest.fixture(scope="module", autouse=True)
def _loader_import_path():
    verifier_src()


def _layout(tmp_path: Path):
    bundle_path = tmp_path / "bundle" / "manifest.json"
    bundle_path.parent.mkdir(parents=True)
    bundle_path.write_text(
        json.dumps({"results": [{"id": "r1"}], "assessment": {"runs": [{"conclusion": "PASS"}]}})
        + "\n",
        encoding="utf-8",
    )
    evidence = tmp_path / "evidence.json"
    evidence.write_text("{}\n", encoding="utf-8")
    report = tmp_path / "report"
    report.mkdir()
    return bundle_path, evidence, report


def _rendered(report: Path) -> dict[str, str]:
    return {name: (report / name).read_text(encoding="utf-8") for name in PAGES}


def _assert_nothing_added(report: Path, expected: dict[str, str]) -> None:
    assert not (report / "integrity-lines.txt").exists()
    pages = _rendered(report)
    for name, text in pages.items():
        assert "Run Integrity" not in text, name
        assert "integrity-status" not in text, name
        assert "NOT RUN" not in text, name
    assert pages == expected


def _render_and_remember(rendered: dict):
    def render(image, manifest, report_dir, links):
        del image, manifest, links
        _verdict(report_dir)
        rendered.update(_rendered(report_dir))

    return render


def test_a_run_integrity_result_is_neither_written_nor_placed(tmp_path):
    bundle_path, evidence, report = _layout(tmp_path)

    def runner(command, **kwargs):
        del kwargs
        out = Path(command[command.index("--out") + 1])
        out.mkdir(parents=True, exist_ok=True)
        (out / "evaluators-provenance.json").write_text(
            json.dumps([{"outcome": "result"}]) + "\n", encoding="utf-8"
        )
        target = Path(command[command.index("--bundle") + 1])
        bundle = json.loads(target.read_text(encoding="utf-8"))
        bundle["results"][0]["evaluator_results"] = [_integrity_document("2099-01-01T00:00:00Z")]
        target.write_text(json.dumps(bundle) + "\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    rendered: dict[str, str] = {}
    failed = apply_configuration(
        lines=["owner/repo@v1.2.3/descriptor.json"],
        evidence=evidence,
        bundle_path=bundle_path,
        report_dir=report,
        out=tmp_path / "out",
        provenance_records=_records(),
        runner=runner,
        render=_render_and_remember(rendered),
    )
    assert failed is False
    stored = json.loads(bundle_path.read_text(encoding="utf-8"))
    assert [d["evaluator"]["id"] for d in integrity_documents(stored)] == [
        "livingproof-run-integrity"
    ]
    _assert_nothing_added(report, rendered)


def test_a_missing_result_is_recorded_but_not_placed(tmp_path):
    bundle_path, evidence, report = _layout(tmp_path)
    stderr = "refused: 'main' is not a declaration line\n"

    def runner(command, **kwargs):
        del command, kwargs
        return subprocess.CompletedProcess([], 1, "", stderr)

    rendered: dict[str, str] = {}
    failed = apply_configuration(
        lines=["owner/repo@main/descriptor.json"],
        evidence=evidence,
        bundle_path=bundle_path,
        report_dir=report,
        out=tmp_path / "out",
        provenance_records=_records(),
        runner=runner,
        render=_render_and_remember(rendered),
    )
    assert failed is True
    missing = json.loads(bundle_path.read_text(encoding="utf-8"))["assessment"]
    assert missing["integrity_not_run"]["reason"] == stderr.strip()
    _assert_nothing_added(report, rendered)


def test_a_render_failure_is_recorded_but_not_placed(tmp_path):
    bundle_path, evidence, report = _layout(tmp_path)
    _verdict(report)  # the report the trial jobs left
    before = _rendered(report)

    def runner(command, **kwargs):
        del kwargs
        out = Path(command[command.index("--out") + 1])
        out.mkdir(parents=True, exist_ok=True)
        (out / "evaluators-provenance.json").write_text(
            json.dumps([{"outcome": "result"}]) + "\n", encoding="utf-8"
        )
        return subprocess.CompletedProcess(command, 0, "", "")

    def render(image, manifest, report_dir, links):
        raise RuntimeError("reporter json exited 1")

    failed = apply_configuration(
        lines=["owner/repo@v1.2.3/descriptor.json"],
        evidence=evidence,
        bundle_path=bundle_path,
        report_dir=report,
        out=tmp_path / "out",
        provenance_records=_records(),
        runner=runner,
        render=render,
        configuration="stock",
    )
    assert failed is True
    missing = json.loads(bundle_path.read_text(encoding="utf-8"))["assessment"]
    assert missing["integrity_not_run"]["reason"] == "stock: reporter json exited 1"
    _assert_nothing_added(report, before)


def test_the_action_names_no_verifier_report_text_helper():
    names = ("integrity_report_lines", "place_integrity_lines", "integrity-lines.txt")
    for path in sorted((ROOT / "src").rglob("*")):
        if path.is_file() and path.suffix in {".py", ".mjs", ".js", ".sh", ".yml", ".yaml"}:
            text = path.read_text(encoding="utf-8")
            for name in names:
                assert name not in text, f"{path.relative_to(ROOT)} names {name}"
    action = (ROOT / "action.yml").read_text(encoding="utf-8")
    for name in names:
        assert name not in action
