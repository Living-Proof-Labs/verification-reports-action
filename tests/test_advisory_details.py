# SPDX-License-Identifier: Apache-2.0
"""Advisory details files are copied because a result cites them.

T3–T4. Each test fails when its fix is reverted.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from livingproof_capability_report.core import digest, render
from livingproof_capability_report.site import assemble as reporter_site

import reports_restore
import site_action
from details_files import cited_details_uris
from site_media import write_report_checksums
from test_site import (
    REPO,
    REPO_ID,
    _artifact_entry,
    _make_run_folder,
    _pages_zip_from_docs_root,
    _workflow_run_payload,
)

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = ROOT / "tests/fixtures/old-runs/published"
TEMPLATE_REPORT = (
    PUBLISHED / "production/unitree-g1/stock-mujoco-hallway/runs/45754832566/report.json"
)
THRESHOLDS = (
    PUBLISHED / "production/unitree-g1/stock-mujoco-hallway/runs/45754832566/thresholds.json"
)


OBSERVATIONS = "observations.json"
NOTES = "notes.json"


def _template() -> dict:
    return json.loads(TEMPLATE_REPORT.read_text(encoding="utf-8"))


def _render_report(template: dict, bundle: dict, report_dir: Path) -> str:
    document = json.loads(json.dumps(template))
    document["source_bundle"] = bundle
    document["source_bundle_sha256"] = digest(bundle)
    report_dir.mkdir(parents=True, exist_ok=True)
    html = render(document, "html")
    (report_dir / "report.json").write_text(render(document, "json"), encoding="utf-8")
    (report_dir / "report.html").write_text(html, encoding="utf-8")
    (report_dir / "report.md").write_text(render(document, "markdown"), encoding="utf-8")
    (report_dir / "report.txt").write_text(render(document, "table"), encoding="utf-8")
    return html


def _sums(folder: Path) -> dict[str, str]:
    listed = {}
    for line in (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest_hex, _, name = line.partition("  ")
        listed[name] = digest_hex
    return listed


def _assemble(report_dir: Path, output: Path) -> Path:
    download = report_dir.parent / "download"
    artifact = download / "reports" / "vra-demo-capability-report-stock"
    if artifact.exists():
        shutil.rmtree(artifact)
    shutil.copytree(report_dir, artifact)
    script_path = report_dir.parent / "assemble.mjs"
    module = (ROOT / "src" / "assemble.mjs").as_uri()
    script_path.write_text(
        f"import {{ assembleVerifierDefinition }} from '{module}';\n"
        "const item = JSON.parse(process.env.ITEM);\n"
        "const env = JSON.parse(process.env.ASSEMBLE_ENV);\n"
        "assembleVerifierDefinition(item, process.env.DOWNLOAD, process.env.OUTPUT, env, "
        "'0.0.0');\n",
        encoding="utf-8",
    )
    item = {
        "id": "demo",
        "path": "demo.toml",
        "execution": "capability-verifier",
        "configurations": ["stock"],
        "artifactPrefix": "vra-demo-",
        "procedure": "walk-hallway",
        "robot": {
            "repository": "Living-Proof-Labs/livingproof-unitree-g1",
            "ref": "d554c8243a12849dc7fe8acc1921bb3d4e5239a7",
        },
        "callerRepository": "Living-Proof-Labs/verification-reports-action",
        "provenance": [],
        "lock": {"releases": {}},
    }
    env = {
        "GITHUB_REPOSITORY": "Living-Proof-Labs/verification-reports-action",
        "GITHUB_RUN_ID": "424242",
        "GITHUB_SERVER_URL": "https://github.com",
        "VERIFICATION_CREATED": "2026-11-27T12:00:00Z",
    }
    completed = subprocess.run(
        ["node", str(script_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        env={
            **os.environ,
            "ITEM": json.dumps(item),
            "ASSEMBLE_ENV": json.dumps(env),
            "DOWNLOAD": str(download),
            "OUTPUT": str(output),
        },
    )
    if completed.returncode != 0:
        raise AssertionError(completed.stderr or completed.stdout)
    return output / "demo" / "stock"


def _publish(source: Path, reports: Path) -> Path:
    folder, _key, record = reporter_site.add_run_folder(
        reports,
        source,
        restored_keys=set(),
        seen_in_batch=set(),
    )
    reporter_site.publish_run_page(folder, record, now="2026-11-27T12:00:00Z", days=7, trial=False)
    return folder


def test_checksums_accept_one_advisory_result_or_a_list(tmp_path):
    payload = b'{"n":1}\n'
    report_dir = tmp_path / "report"
    report_dir.mkdir()
    (report_dir / "report.json").write_text("{}\n", encoding="utf-8")
    (report_dir / NOTES).write_bytes(payload)
    one = {"advisory": {"details_file": {"uri": NOTES}}}
    for stored in (one, [one], {"example-advisory": one}, {"example-advisory": [one]}):
        write_report_checksums(report_dir, {"assessment": {"advisory_results": stored}})
        assert _sums(report_dir)[NOTES] == hashlib.sha256(payload).hexdigest()
    assert cited_details_uris({"assessment": {"advisory_results": [one]}}) == [NOTES]


def test_a_refused_advisory_result_publishes_with_no_details_file(tmp_path):
    """T3. advisory_not_run is a Reporter NOT RUN card and does not fail the build."""
    template = _template()
    bundle = json.loads(json.dumps(template["source_bundle"]))
    bundle["assessment"]["advisory_not_run"] = {
        "example-advisory": {"outcome": "refused", "reason": "the evaluator refused the run"}
    }
    report_dir = tmp_path / "report"
    html = _render_report(template, bundle, report_dir)
    assert "NOT RUN" in html
    assert "evaluator-example-advisory" in html
    shutil.copyfile(THRESHOLDS, report_dir / "thresholds.json")
    for name in ("report.json", "report.html", "report.md", "report.txt", "thresholds.json"):
        pass
    write_report_checksums(report_dir, bundle)
    assembled = _assemble(report_dir, tmp_path / "assembled")
    published = _publish(assembled, tmp_path / "site")
    page = (published / "index.html").read_text(encoding="utf-8")
    assert "NOT RUN" in page
    assert not (published / NOTES).exists()
    assert not (published / OBSERVATIONS).exists()


def _history_transport(monkeypatch, docs: Path) -> None:
    archive = _pages_zip_from_docs_root(docs)

    def request(url, token):
        del token
        path = urllib.parse.urlsplit(url).path.rstrip("/")
        if path in {f"/repos/{REPO}", "/repos/Living-Proof-Labs/verification-reports-action"}:
            value = {"id": REPO_ID, "full_name": path[len("/repos/") :]}
        elif path.endswith("/jobs"):
            value = {"jobs": [{"name": "deploy", "conclusion": "success"}]}
        elif "/actions/runs/" in path:
            value = _workflow_run_payload(90, event="push")
        else:
            value = {"artifacts": [_artifact_entry(5, "main", 90, "2026-11-26T00:00:00Z")]}
        return io.BytesIO(json.dumps(value).encode())

    monkeypatch.setattr(reports_restore, "_request", request)
    monkeypatch.setattr(reports_restore, "_open_once", lambda url, token: io.BytesIO(archive))


def _merge_published_history(destination: Path) -> dict[str, bytes]:
    reports = destination / "reports"
    for name in ("production", "peer"):
        shutil.copytree(PUBLISHED / name / "unitree-g1", reports / "unitree-g1", dirs_exist_ok=True)
    kept = {}
    for folder in sorted(reports.glob("*/*/runs/*")):
        for label in ("index.html", "health.json", "run.json", "SHA256SUMS"):
            path = folder / label
            kept[str(path.relative_to(reports))] = path.read_bytes()
        for path in folder.glob("report.*"):
            kept[str(path.relative_to(reports))] = path.read_bytes()
    return kept


def test_old_published_runs_restore_byte_for_byte_and_evidence_still_expires(tmp_path, monkeypatch):
    """T4. Runs published before this change restore, and evidence still expires."""
    docs = tmp_path / "archive"
    original = _merge_published_history(docs)
    _history_transport(monkeypatch, docs)
    new_run = _make_run_folder(
        tmp_path / "incoming",
        "new",
        repository="Living-Proof-Labs/livingproof-unitree-g1",
        caller="Living-Proof-Labs/verification-reports-action",
        variant="unitree-g1-stock-mujoco-hallway",
        run_id="88888888888",
        created="2026-11-27T12:00:00Z",
    )
    output = tmp_path / "restored-site"
    site_action.run_site_action(
        {
            "INPUT_RUNS_DIR": str(new_run.parent),
            "INPUT_OUTPUT_DIR": str(output),
            "INPUT_RESTORE_HISTORY": "true",
            "INPUT_RESET_HISTORY": "false",
            "GITHUB_WORKSPACE": str(tmp_path),
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REPOSITORY": "Living-Proof-Labs/verification-reports-action",
            "GITHUB_RUN_ID": "88888888888",
        }
    )
    restored = output
    for relative, data in original.items():
        assert (restored / relative).read_bytes() == data, relative
    history = (restored / "unitree-g1/stock-mujoco-hallway/index.html").read_text(encoding="utf-8")
    assert "45754832566" in history
    assert "45760910690" in history
    assert "88888888888" in history
    # An old run past retention still builds. Evidence expires. health.json stays.
    expired_docs = tmp_path / "expired-archive"
    _merge_published_history(expired_docs)
    _history_transport(monkeypatch, expired_docs)
    expired = tmp_path / "expired-site"
    site_action.run_site_action(
        {
            "INPUT_RUNS_DIR": str(new_run.parent),
            "INPUT_OUTPUT_DIR": str(expired),
            "INPUT_RESTORE_HISTORY": "true",
            "INPUT_RESET_HISTORY": "false",
            "INPUT_EVIDENCE_RETENTION_DAYS": "7",
            "GITHUB_WORKSPACE": str(tmp_path),
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REPOSITORY": "Living-Proof-Labs/verification-reports-action",
            "GITHUB_RUN_ID": "88888888888",
        }
    )
    # The new run's timestamp is the build clock, so force a later clock through render.
    reporter_site.render(
        expired,
        now="2027-02-01T00:00:00Z",
        days=7,
        repository="Living-Proof-Labs/verification-reports-action",
    )
    old = expired / "unitree-g1/stock-mujoco-hallway/runs/45754832566"
    assert (old / "health.json").is_file()
    assert not (old / "evidence/video/trial-01-fail.mp4").exists()
    assert not (old / "evidence/mcap/mcap/trial-01.mcap").exists()
    assert not (old / "evidence/mcap/media.json").exists()
