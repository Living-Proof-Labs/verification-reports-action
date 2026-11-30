# SPDX-License-Identifier: Apache-2.0
"""#116: the Action names no evaluator for a viewer and imports no reporter viewer code.

Aaron's decision (2026-11-30): the trusted-viewer path is removed. Runs that were already
published with a viewer restore byte for byte; nothing re-renders or re-checks the viewer.
`tests/fixtures/old-runs/viewer/published/` is a reports tree main 90edcce published with
the Health viewer (see its README).
"""

from __future__ import annotations

import io
import json
import re
import shutil
import urllib.parse
from pathlib import Path

import reports_restore
import site_action
from test_site import (
    REPO,
    REPO_ID,
    _artifact_entry,
    _make_run_folder,
    _pages_zip_from_docs_root,
    _workflow_run_payload,
)

ROOT = Path(__file__).resolve().parents[1]
CALLER = "Living-Proof-Labs/verification-reports-action"
PUBLISHED = ROOT / "tests/fixtures/old-runs/viewer/published"
OLD_RUN = "unitree-g1/stock-mujoco-hallway/runs/1001"
FRAME = "trusted-viewer/viewer.html#"
SCANNED = ("src", "config", "docs", ".github", "site", "action.yml", "README.md")
# The keys the removed evaluator-keyed viewer list used, and the names of an evaluator.
VIEWER_LIST_KEYS = re.compile(
    r"evaluator_repository|evaluator_descriptor|recording_format|viewer_registry"
    r"|approved_trials|viewer_sha256|viewer_asset|viewer_tag"
)
EVALUATOR_NAME = re.compile(r"health|livingproof-evaluator-", re.IGNORECASE)


def _scanned_files():
    for name in SCANNED:
        path = ROOT / name
        if path.is_file():
            yield path
        elif path.is_dir():
            yield from (p for p in sorted(path.rglob("*")) if p.is_file())


def test_no_action_file_names_an_evaluator_for_a_viewer():
    offenders = []
    for path in _scanned_files():
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if VIEWER_LIST_KEYS.search(line) or (
                "viewer" in line.lower() and EVALUATOR_NAME.search(line)
            ):
                offenders.append(f"{path.relative_to(ROOT)}:{number}: {line.strip()}")
    assert not (ROOT / "config/viewers").exists(), "config/viewers/ keys viewers on evaluators"
    assert not offenders, "\n".join(offenders)


# An evaluator's repository, or Health by name. The README's evaluators.yml excerpt is the
# Action's own smoke list, pinned to that file by tests/readme-excerpts.test.mjs.
README_EVALUATOR = re.compile(r"Living-Proof-Labs/livingproof-evaluator-[a-z]|\bHealth\b")
SMOKE_EXCERPT = re.compile(r"Excerpt from `evaluators\.yml`:\n\n```yaml\n.*?```\n", re.S)


def test_the_readme_names_no_evaluator_outside_the_smoke_list_excerpt():
    text = SMOKE_EXCERPT.sub("", (ROOT / "README.md").read_text(encoding="utf-8"), count=1)
    named = [line.strip() for line in text.splitlines() if README_EVALUATOR.search(line)]
    assert not named, "\n".join(named)


def test_the_site_action_takes_no_viewer_inputs():
    manifest = (ROOT / "site/action.yml").read_text(encoding="utf-8")
    for name in ("trusted-viewers", "historical-viewers", "publication-approval"):
        assert f"\n  {name}:" not in manifest, name


def test_the_action_imports_no_reporter_viewer_code():
    # stamp_pinned_inputs_html.py is #129's to remove; nothing else may import the reporter.
    importing = sorted(
        path.name
        for path in (ROOT / "src").glob("*.py")
        if "livingproof_capability_report" in path.read_text(encoding="utf-8")
    )
    assert set(importing) <= {"stamp_pinned_inputs_html.py"}, importing


def _snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def _history_transport(monkeypatch, docs: Path) -> None:
    archive = _pages_zip_from_docs_root(docs)

    def request(url, token):
        del token
        path = urllib.parse.urlsplit(url).path.rstrip("/")
        if path in {f"/repos/{REPO}", f"/repos/{CALLER}"}:
            value = {"id": REPO_ID, "full_name": path[len("/repos/") :]}
        elif path.endswith("/jobs"):
            value = {"jobs": [{"name": "deploy", "conclusion": "success"}]}
        elif "/actions/runs/" in path:
            value = _workflow_run_payload(90, event="push")
        else:
            value = {"artifacts": [_artifact_entry(5, "main", 90, "2026-11-28T07:00:00Z")]}
        return io.BytesIO(json.dumps(value).encode())

    monkeypatch.setattr(reports_restore, "_request", request)
    monkeypatch.setattr(reports_restore, "_open_once", lambda url, token: io.BytesIO(archive))


def _publish(tmp_path: Path, monkeypatch, history: Path, name: str, run_id: str, created: str):
    docs = tmp_path / f"{name}-archive"
    shutil.copytree(history, docs / "reports")
    _history_transport(monkeypatch, docs)
    incoming = _make_run_folder(
        tmp_path / f"{name}-incoming",
        "new",
        repository="Living-Proof-Labs/livingproof-unitree-g1",
        caller=CALLER,
        variant="unitree-g1-stock-mujoco-hallway",
        run_id=run_id,
        created=created,
    )
    output = tmp_path / f"{name}-site"
    site_action.run_site_action(
        {
            "INPUT_RUNS_DIR": str(incoming.parent),
            "INPUT_OUTPUT_DIR": str(output),
            "INPUT_RESTORE_HISTORY": "true",
            "INPUT_RESET_HISTORY": "false",
            "GITHUB_WORKSPACE": str(tmp_path),
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REPOSITORY": CALLER,
            "GITHUB_RUN_ID": run_id,
        }
    )
    return output


def test_a_run_published_with_a_viewer_restores_byte_for_byte(tmp_path, monkeypatch):
    before = _snapshot(PUBLISHED / OLD_RUN)
    assert FRAME in before["index.html"].decode("utf-8")
    site = _publish(tmp_path, monkeypatch, PUBLISHED, "next", "1002", "2026-11-29T06:00:00Z")
    assert _snapshot(site / OLD_RUN) == before
    history = (site / "unitree-g1/stock-mujoco-hallway/index.html").read_text(encoding="utf-8")
    assert "1001" in history and "1002" in history
    assert FRAME not in (site / "unitree-g1/stock-mujoco-hallway/runs/1002/index.html").read_text()


def test_evidence_expiry_republishes_an_old_viewer_run_as_a_plain_page(tmp_path, monkeypatch):
    # Expiry rewrites every expired run's page. With no viewer path, the old run's page comes
    # back plain; its trusted-viewer/ files are left as they were, and the next build keeps it.
    before = _snapshot(PUBLISHED / OLD_RUN)
    site = _publish(tmp_path, monkeypatch, PUBLISHED, "expired", "1003", "2027-02-01T06:00:00Z")
    page = (site / OLD_RUN / "index.html").read_text(encoding="utf-8")
    assert FRAME not in page and "<iframe" not in page
    for name in ("trusted-viewer/viewer.html", "trusted-viewer/data/recording.json"):
        assert (site / OLD_RUN / name).read_bytes() == before[name]
    assert not list((site / OLD_RUN / "evidence").rglob("*.mp4"))
    again = _publish(tmp_path, monkeypatch, site, "after", "1004", "2027-02-02T06:00:00Z")
    assert _snapshot(again / OLD_RUN) == _snapshot(site / OLD_RUN)
