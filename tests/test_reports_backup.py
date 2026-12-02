# SPDX-License-Identifier: Apache-2.0
import hashlib
import io
import json
import zipfile

import pytest

import reports_backup as backup
import reports_restore as restore

REPO = "owner/repo"
SHA = "a" * 40
RUN = dict(
    id=10,
    head_sha=SHA,
    head_branch="main",
    event="push",
    run_attempt=1,
    repository={"id": 7},
    head_repository={"id": 7},
    path=".github/workflows/verify.yml",
)


def archive(missing=False):
    data = {
        "build.json": json.dumps(
            dict(
                source_commit=SHA,
                source_dirty=False,
                run_id="10",
                run_attempt="1",
                workflow_run="https://github.com/owner/repo/actions/runs/10",
            )
        ),
        "reports/site.json": '{"runs":1}',
        "reports/index.html": "index",
        "reports/robot/scenario/runs/10/run.json": '{"run":{"id":"10"}}',
        "reports/robot/scenario/runs/10/index.html": "old report",
        "reports/robot/scenario/runs/10/SHA256SUMS": hashlib.sha256(b"old report").hexdigest()
        + "  index.html\n",
    }
    if missing:
        del data["reports/robot/scenario/runs/10/run.json"]
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for name, value in data.items():
            z.writestr(name, value)
    return output.getvalue()


@pytest.fixture
def api(monkeypatch):
    data = archive()
    artifact = dict(
        id=20,
        name="evaluator-documentation-review-1",
        expired=False,
        digest="sha256:" + hashlib.sha256(data).hexdigest(),
        workflow_run=dict(id=10, head_sha=SHA, repository_id=7, head_repository_id=7),
    )
    responses = {
        "/repos/owner/repo": {"id": 7},
        "/repos/owner/repo/deployments": [dict(id=5, sha=SHA)],
        "/repos/owner/repo/deployments/5/statuses": [
            dict(state="success", log_url="https://github.com/owner/repo/actions/runs/10/job/30")
        ],
        "/repos/owner/repo/actions/runs/10": RUN.copy(),
        "/repos/owner/repo/actions/jobs/30": dict(
            run_id=10, head_sha=SHA, run_attempt=1, conclusion="success", name="deploy"
        ),
        "/repos/owner/repo/actions/runs/10/artifacts": {"artifacts": [artifact]},
    }

    def read(url, token):
        from urllib.parse import urlsplit

        assert token == "test-token"
        return responses[urlsplit(url).path]

    def download(url, token):
        assert url == "https://api.github.com/repos/owner/repo/actions/artifacts/20/zip"
        assert token == "test-token"
        return data

    monkeypatch.setattr(restore, "_read_json", read)
    monkeypatch.setattr(restore, "_download_pages_archive", download)
    return responses, artifact


def recover(tmp_path):
    return backup.recover(
        tmp_path,
        REPO,
        "test-token",
        "https://api.github.com",
        "main",
        11,
        None,
        ".github/workflows/verify.yml",
        False,
    )


def test_authenticated_selection_download_and_reports_only(api, tmp_path):
    assert recover(tmp_path)["id"] == 20
    assert (tmp_path / "robot/scenario/runs/10/index.html").read_text() == "old report"
    assert not (tmp_path / "build.json").exists()


@pytest.mark.parametrize(
    "case", ["digest", "fork", "attempt", "failed-job", "missing", "ambiguous"]
)
def test_rejects_unbound_or_incomplete_recovery(api, tmp_path, monkeypatch, case):
    responses, artifact = api
    if case == "digest":
        artifact["digest"] = "sha256:" + "0" * 64
    elif case == "fork":
        artifact["workflow_run"]["head_repository_id"] = 99
    elif case == "attempt":
        responses["/repos/owner/repo/actions/jobs/30"]["run_attempt"] = 2
    elif case == "failed-job":
        responses["/repos/owner/repo/actions/jobs/30"]["conclusion"] = "failure"
    elif case == "ambiguous":
        responses["/repos/owner/repo/actions/runs/10/artifacts"]["artifacts"] *= 2
    else:
        data = archive(missing=True)
        artifact["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
        monkeypatch.setattr(restore, "_download_pages_archive", lambda *args: data)
    with pytest.raises(restore.SiteError):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())


def test_restore_entry_point_recovers_live_history(api, monkeypatch, tmp_path):
    monkeypatch.setattr(restore, "_list_pages_artifacts", lambda *a, **k: ([], "none listed"))
    monkeypatch.setattr(restore, "live_history", lambda url: url + "reports/site.json")
    found = restore.restore(
        tmp_path, REPO, current_run=11, token="test-token", site_url="https://site/"
    )
    assert found["id"] == 20
    assert (tmp_path / "site.json").is_file()


def test_ordinary_archive_is_preferred(monkeypatch, tmp_path):
    item = dict(
        id=9,
        workflow_run={"id": 10, "head_branch": "main"},
        name="github-pages-1",
        created_at="2026-11-30T12:00:00Z",
    )
    monkeypatch.setattr(restore, "_list_pages_artifacts", lambda *a, **k: ([item], ""))
    monkeypatch.setattr(restore, "_repository_id", lambda *a: 7)
    monkeypatch.setattr(restore, "_artifact_is_pages_deploy", lambda *a, **k: True)
    monkeypatch.setattr(restore, "_conclusion_of", lambda *a, **k: lambda rid: "success")
    monkeypatch.setattr(backup, "recover", lambda *a: pytest.fail("fallback must not run"))
    assert restore.restore(tmp_path, REPO, current_run=11, token="test-token", dry_run=True) == item


@pytest.mark.parametrize("case", ["traversal", "symlink", "duplicate", "wrong-build", "bad-sum"])
def test_unsafe_archive_refused_before_write(api, tmp_path, monkeypatch, case):
    _, artifact = api
    with zipfile.ZipFile(io.BytesIO(archive())) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    if case == "wrong-build":
        entries["build.json"] = b"{}"
    elif case == "bad-sum":
        entries["reports/robot/scenario/runs/10/index.html"] = b"changed"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, data in entries.items():
            z.writestr(n, data)
        if case == "traversal":
            z.writestr("reports/../escape", b"bad")
        elif case == "symlink":
            info = zipfile.ZipInfo("reports/link")
            info.external_attr = 0o120777 << 16
            z.writestr(info, b"/outside")
        elif case == "duplicate":
            with pytest.warns(UserWarning):
                z.writestr("reports/site.json", b"{}")
    data = out.getvalue()
    artifact["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
    monkeypatch.setattr(restore, "_download_pages_archive", lambda *a: data)
    with pytest.raises(restore.SiteError):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())
