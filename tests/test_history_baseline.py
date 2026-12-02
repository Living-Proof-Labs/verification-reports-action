# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
import zipfile

import pytest

import history_baseline as baseline
import reports_backup as backup
import reports_restore as restore

REPO = "owner/repo"
SHA = "a" * 40
PRODUCER = dict(
    id=20, run_attempt=1, head_sha=SHA, branch="main", workflow=".github/workflows/docs.yml"
)


@pytest.fixture
def publication(tmp_path, monkeypatch):
    prior = dict(
        id=10,
        run_attempt=1,
        head_sha=SHA,
        _deployment_id=50,
        _success_id=60,
        _success_time="2026-12-02T01:00:00Z",
    )
    current = [prior]
    artifact = dict(id=70, digest="sha256:" + "b" * 64)
    history = {"reports/site.json": hashlib.sha256(b"history").hexdigest()}
    receipt = baseline.capture(REPO, "main", prior, artifact, history)
    tar = tmp_path / "artifact.tar"
    tar.write_bytes(b"benign deterministic tar stand-in")
    receipt = baseline.seal(receipt, tar, PRODUCER)
    bundle = tmp_path / "bundle.zip"
    metadata = dict(
        expired=False, workflow_run=dict(id=20, head_sha=SHA, repository_id=1, head_repository_id=1)
    )

    def pack(value):
        with zipfile.ZipFile(bundle, "w") as z:
            z.write(tar, "artifact.tar")
            z.writestr("history-baseline.json", json.dumps(value))
        metadata["digest"] = "sha256:" + hashlib.sha256(bundle.read_bytes()).hexdigest()

    pack(receipt)

    def api(url, token):
        assert token == "test-token"
        if url.endswith("/actions/artifacts/80"):
            return metadata
        if url.endswith("/actions/artifacts/70"):
            return artifact
        if url.endswith("/pages"):
            return {"html_url": "https://site/"}
        raise AssertionError(url)

    monkeypatch.setattr(restore, "_read_json", api)
    monkeypatch.setattr(restore, "_repository_id", lambda *a: 1)
    monkeypatch.setattr(
        restore,
        "_workflow_run",
        lambda *a: dict(
            PRODUCER,
            event="push",
            head_branch="main",
            path=PRODUCER["workflow"],
            repository={"id": 1},
            head_repository={"id": 1},
        ),
    )
    monkeypatch.setattr(backup, "last_deployment", lambda *a: (current[0], 1))
    monkeypatch.setattr(backup, "_public", lambda *a: b"history")
    return bundle, receipt, pack, current, metadata


def validate(publication):
    return baseline.validate(publication[0], 80, REPO, PRODUCER, "test-token")


def test_matching_baseline_accepts_without_publishing(publication):
    assert validate(publication) == publication[1]["built_tar_sha256"]


def test_sequential_same_sha_build_loses_to_new_success(publication):
    assert validate(publication)
    publication[3][0] = dict(
        publication[3][0],
        id=11,
        _deployment_id=51,
        _success_id=61,
        _success_time="2026-12-02T02:00:00Z",
    )
    assert publication[3][0]["head_sha"] == PRODUCER["head_sha"]
    with pytest.raises(restore.SiteError, match="Stale history baseline"):
        validate(publication)


@pytest.mark.parametrize("change", ["attempt", "status", "tar", "missing", "producer", "artifact"])
def test_missing_or_mismatched_baseline_refused(publication, change):
    _, receipt, pack, current, metadata = publication
    if change == "attempt":
        current[0] = dict(current[0], run_attempt=2)
    elif change == "status":
        current[0] = dict(current[0], _success_id=99)
    elif change == "artifact":
        metadata["digest"] = "sha256:" + "0" * 64
    else:
        if change == "tar":
            receipt["built_tar_sha256"] = "0" * 64
        if change == "missing":
            receipt.pop("history")
        if change == "producer":
            receipt["producer"] = dict(PRODUCER, id=99)
        pack(receipt)
    with pytest.raises(restore.SiteError):
        validate(publication)


def test_default_off_retains_existing_live_history_refusal(monkeypatch, tmp_path):
    monkeypatch.setattr(restore, "_list_pages_artifacts", lambda *a, **k: ([], "none"))
    monkeypatch.setattr(restore, "live_history", lambda *a: "https://site/reports/site.json")
    monkeypatch.setattr(backup, "recover", lambda *a: pytest.fail("must remain disabled"))
    with pytest.raises(restore.SiteError, match="Refusing"):
        restore.restore(tmp_path, REPO, token="test-token", site_url="https://site/")


def test_default_off_retains_expired_artifact_refusal(monkeypatch, tmp_path):
    item = dict(
        id=1,
        name="github-pages",
        expired=True,
        created_at="2026-12-01",
        workflow_run={"id": 10, "head_branch": "main"},
    )
    monkeypatch.setattr(restore, "_list_pages_artifacts", lambda *a, **k: ([item], ""))
    monkeypatch.setattr(restore, "_repository_id", lambda *a: 1)
    monkeypatch.setattr(restore, "_artifact_is_pages_deploy", lambda *a, **k: True)
    monkeypatch.setattr(restore, "_conclusion_of", lambda *a, **k: lambda run: "success")
    monkeypatch.setattr(backup, "recover", lambda *a: pytest.fail("must remain disabled"))
    with pytest.raises(restore.SiteError, match="expired"):
        restore.restore(tmp_path, REPO, token="test-token", site_url="https://site/")


def test_validation_entry_point_has_no_publish_operation(publication, monkeypatch, capsys):
    import sys

    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "history_baseline.py",
            "--bundle",
            str(publication[0]),
            "--artifact-id",
            "80",
            "--repository",
            REPO,
            "--producer-run",
            "20",
            "--producer-attempt",
            "1",
            "--producer-sha",
            SHA,
            "--producer-workflow",
            PRODUCER["workflow"],
        ],
    )
    baseline.main()
    assert "Validated Pages tar sha256:" in capsys.readouterr().out


def test_success_during_validation_refused(publication, monkeypatch):
    current = publication[3]

    def public(url):
        current[0] = dict(current[0], _success_id=99)
        return b"history"

    monkeypatch.setattr(backup, "_public", public)
    with pytest.raises(restore.SiteError, match="during validation"):
        validate(publication)
