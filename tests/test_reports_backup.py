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


def archive(missing=False, *, build=None):
    if build is None:
        build = dict(
            source_commit=SHA,
            source_dirty=False,
            run_id="10",
            run_attempt="1",
            workflow_run="https://github.com/owner/repo/actions/runs/10",
        )
    data = {
        "build.json": json.dumps(build),
        "reports/site.json": '{"runs":1}',
        "reports/index.html": '<a href="robot/scenario/runs/10/">Report</a>',
        "reports/robot/scenario/runs/10/run.json": '{"run":{"id":"10"}}',
        "reports/robot/scenario/runs/10/index.html": "old report",
    }
    parent = "reports/robot/scenario/runs/10/"
    data[parent + "SHA256SUMS"] = "".join(
        hashlib.sha256(value.encode()).hexdigest() + "  " + name[len(parent) :] + "\n"
        for name, value in data.items()
        if name.startswith(parent)
    )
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
        size_in_bytes=len(data),
        digest="sha256:" + hashlib.sha256(data).hexdigest(),
        workflow_run=dict(id=10, head_sha=SHA, repository_id=7, head_repository_id=7),
    )
    responses = {
        "/repos/owner/repo": {"id": 7},
        "/repos/owner/repo/pages": {"html_url": "https://site/"},
        "/repos/owner/repo/deployments": [dict(id=5, sha=SHA)],
        "/repos/owner/repo/deployments/5/statuses": [
            dict(
                id=1,
                created_at="2026-11-30T12:06:52Z",
                state="success",
                log_url="https://github.com/owner/repo/actions/runs/10/job/30",
            )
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

    def download(url, token, destination):
        assert url == "https://api.github.com/repos/owner/repo/actions/artifacts/20/zip"
        assert token == "test-token"
        destination.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    monkeypatch.setattr(restore, "_read_json", read)
    monkeypatch.setattr(backup, "download", download)
    monkeypatch.setattr(
        backup,
        "_public",
        lambda url: zipfile.ZipFile(io.BytesIO(data)).read(url.removeprefix("https://site/")),
    )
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
        monkeypatch.setattr(
            backup,
            "download",
            lambda url, tok, dest: (dest.write_bytes(data), hashlib.sha256(data).hexdigest())[1],
        )
    with pytest.raises(restore.SiteError):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())


def test_restore_entry_point_recovers_live_history(api, monkeypatch, tmp_path):
    monkeypatch.setattr(restore, "_list_pages_artifacts", lambda *a, **k: ([], "none listed"))
    monkeypatch.setattr(restore, "live_history", lambda url: url + "reports/site.json")
    found = restore.restore(
        tmp_path,
        REPO,
        current_run=11,
        token="test-token",
        site_url="https://site/",
        retained_history=True,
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
    monkeypatch.setattr(
        backup,
        "download",
        lambda url, tok, dest: (dest.write_bytes(data), hashlib.sha256(data).hexdigest())[1],
    )
    with pytest.raises(restore.SiteError):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())


def test_success_time_not_deployment_creation_order(api):
    responses, _ = api
    responses["/repos/owner/repo/deployments"].insert(0, dict(id=6, sha="b" * 40))
    responses["/repos/owner/repo/deployments/6/statuses"] = [
        dict(
            id=2,
            state="success",
            created_at="2026-11-30T11:00:00Z",
            log_url="https://github.com/owner/repo/actions/runs/9/job/29",
        )
    ]
    run, _ = backup.last_deployment(
        REPO, "test-token", "https://api.github.com", "main", 11, None, None
    )
    assert run["_deployment_id"] == 5


def test_ambiguous_success_time_refused(api):
    responses, _ = api
    responses["/repos/owner/repo/deployments"].append(dict(id=6, sha=SHA))
    responses["/repos/owner/repo/deployments/6/statuses"] = [
        dict(responses["/repos/owner/repo/deployments/5/statuses"][0], id=2)
    ]
    with pytest.raises(restore.SiteError, match="Ambiguous"):
        backup.last_deployment(REPO, "test-token", "https://api.github.com", "main", 11, None, None)


def test_new_success_during_restore_leaves_destination_empty(api, monkeypatch, tmp_path):
    responses, _ = api
    original = backup.validate_and_stage

    def race(*args):
        result = original(*args)
        responses["/repos/owner/repo/deployments/5/statuses"][0]["created_at"] = (
            "2026-11-30T13:00:00Z"
        )
        return result

    monkeypatch.setattr(backup, "validate_and_stage", race)
    with pytest.raises(restore.SiteError, match="deployment changed"):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())
    assert not list(tmp_path.parent.glob(".history-*"))


@pytest.mark.parametrize(
    "case", ["empty", "partial", "malformed", "duplicate", "missing-file", "missing-run"]
)
def test_complete_live_checksum_and_index_coverage_required(api, monkeypatch, tmp_path, case):
    _, artifact = api
    with zipfile.ZipFile(io.BytesIO(archive())) as z:
        entries = {n: z.read(n) for n in z.namelist()}
    name = "reports/robot/scenario/runs/10/SHA256SUMS"
    if case == "empty":
        entries[name] = b""
    elif case == "partial":
        entries[name] = entries[name].splitlines(keepends=True)[0]
    elif case == "malformed":
        entries[name] = b"not-a-sha256  index.html\n"
    elif case == "duplicate":
        entries[name] += entries[name].splitlines(keepends=True)[0]
    elif case == "missing-file":
        del entries["reports/robot/scenario/runs/10/run.json"]
    else:
        entries["reports/index.html"] += b'<a href="robot/scenario/runs/11/">another run</a>'
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for n, data in entries.items():
            z.writestr(n, data)
    data = output.getvalue()
    artifact["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()
    artifact["size_in_bytes"] = len(data)
    monkeypatch.setattr(
        backup,
        "download",
        lambda url, tok, dest: (dest.write_bytes(data), hashlib.sha256(data).hexdigest())[1],
    )
    # Even a self-consistent digest/live checksum file cannot bless incomplete coverage.
    monkeypatch.setattr(backup, "_public", lambda url: entries[url.removeprefix("https://site/")])
    with pytest.raises(restore.SiteError):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("advertised", [None, "1000"])
def test_download_is_bounded_before_materializing(monkeypatch, tmp_path, advertised):
    class Response(io.BytesIO):
        headers = {} if advertised is None else {"Content-Length": advertised}
        reads = []

        def read(self, count=-1):
            assert 0 < count <= 17
            self.reads.append(count)
            return super().read(count)

    response = Response(b"x" * 32)
    monkeypatch.setattr(restore, "_open_once", lambda *a: response)
    with pytest.raises(restore.SiteError, match="size exceeds bound"):
        backup.download(
            "https://api.github.com/artifact", "test-token", tmp_path / "archive", limit=16
        )
    assert not response.reads if advertised else response.reads
    assert not (tmp_path / "archive").exists() or (tmp_path / "archive").stat().st_size <= 16


def test_expanded_storage_bound_before_extract(api, monkeypatch, tmp_path):
    monkeypatch.setattr(backup, "MAX_EXPANDED", 10)
    with pytest.raises(restore.SiteError, match="bound exceeded"):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())


def test_public_identity_change_before_commit_refused(api, monkeypatch, tmp_path):
    original = backup._public
    calls = 0

    def read(url):
        nonlocal calls
        if url.endswith("/build.json"):
            calls += 1
            if calls > 1:
                return b"changed"
        return original(url)

    monkeypatch.setattr(backup, "_public", read)
    with pytest.raises(restore.SiteError, match="Live history changed"):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())


def test_advertised_artifact_size_refused_without_download(api, monkeypatch, tmp_path):
    _, artifact = api
    artifact["size_in_bytes"] = backup.MAX_COMPRESSED + 1
    monkeypatch.setattr(backup, "download", lambda *a: pytest.fail("must not download"))
    with pytest.raises(restore.SiteError, match="advertised size"):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())


def test_success_during_final_metadata_scan_refused(api, monkeypatch, tmp_path):
    original = backup.last_deployment
    public = backup._public
    scans = 0

    def last(*args, **kwargs):
        nonlocal scans
        scans += 1
        result = original(*args, **kwargs)
        if scans == 2:
            monkeypatch.setattr(
                backup,
                "_public",
                lambda url: b"new deployment" if url.endswith("/build.json") else public(url),
            )
        return result

    monkeypatch.setattr(backup, "last_deployment", last)
    with pytest.raises(restore.SiteError, match="final deployment check"):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())


def bind_archive(monkeypatch, artifact, repository, build):
    prefix = f"/repos/{repository}"
    data = archive(build=build)
    digest = hashlib.sha256(data).hexdigest()
    artifact.update(size_in_bytes=len(data), digest="sha256:" + digest)

    def download(url, token, destination):
        assert url == f"https://api.github.com{prefix}/actions/artifacts/20/zip"
        assert token == "test-token"
        destination.write_bytes(data)
        return digest

    monkeypatch.setattr(backup, "download", download)
    monkeypatch.setattr(
        backup,
        "_public",
        lambda url: zipfile.ZipFile(io.BytesIO(data)).read(url.removeprefix("https://site/")),
    )


def rebind_repository(api, repository):
    responses, artifact = api
    for path in list(responses):
        responses[path.replace(REPO, repository)] = responses.pop(path)
    prefix = f"/repos/{repository}"
    statuses = responses[prefix + "/deployments/5/statuses"]
    statuses[0]["log_url"] = f"https://github.com/{repository}/actions/runs/10/job/30"
    return prefix, responses, artifact


@pytest.fixture
def g1_api(api, monkeypatch):
    repository = backup.G1_REPOSITORY
    prefix, responses, artifact = rebind_repository(api, repository)
    run = responses[prefix + "/actions/runs/10"]
    run.update(path=backup.G1_RELEASE_WORKFLOW, event="workflow_run")
    responses[prefix + "/actions/jobs/30"]["name"] = backup.G1_DEPLOY_JOB
    artifact["name"] = "repository-manual-v2.4.12-10.1"
    responses[prefix + "/releases/tags/v2.4.12"] = dict(
        tag_name="v2.4.12",
        immutable=True,
        draft=False,
        prerelease=False,
        published_at="2026-11-30T12:00:00Z",
    )
    responses[prefix + "/git/ref/tags/v2.4.12"] = dict(object=dict(type="tag", sha="b" * 40))
    responses[prefix + "/git/tags/" + "b" * 40] = dict(object=dict(type="commit", sha=SHA))
    identity = dict(
        kind="release",
        source_commit=SHA,
        source_dirty=False,
        run_id="10",
        run_attempt="1",
        release_tag="v2.4.12",
        release_version="2.4.12",
        release_url=f"https://github.com/{repository}/releases/tag/v2.4.12",
    )

    def set_archive(build):
        bind_archive(monkeypatch, artifact, repository, build)

    set_archive(identity)
    return prefix, responses, artifact, identity, set_archive


def recover_g1(tmp_path):
    return backup.recover(
        tmp_path,
        backup.G1_REPOSITORY,
        "test-token",
        "https://api.github.com",
        "main",
        11,
        None,
        backup.G1_RELEASE_WORKFLOW,
        False,
    )


def test_g1_exact_retained_archive_and_legacy_live_identity(g1_api, tmp_path):
    assert recover_g1(tmp_path)["id"] == 20
    assert (tmp_path / "robot/scenario/runs/10/index.html").read_text() == "old report"
    assert not (tmp_path / "build.json").exists()


@pytest.mark.parametrize(
    "name",
    [
        "repository-manual-v2.4.12-10.2",
        "repository-manual-v2.4.12-11.1",
        "repository-manual-v2.4.012-10.1",
        "repository-manual-v2.4.12-rc1-10.1",
        "repository-manual-v2.4.12-10.1-extra",
        "unitree-g1-documentation-review-1",
    ],
)
def test_g1_rejects_other_archive_names(g1_api, tmp_path, name):
    _, _, artifact, _, _ = g1_api
    artifact["name"] = name
    with pytest.raises(restore.SiteError, match="unique retained documentation archive"):
        recover_g1(tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "case", ["wrong-path", "wrong-event", "wrong-job", "mutable", "wrong-commit"]
)
def test_g1_rejects_unbound_release(g1_api, tmp_path, case):
    prefix, responses, _, _, _ = g1_api
    if case == "wrong-path":
        responses[prefix + "/actions/runs/10"]["path"] = ".github/workflows/manual.yml"
    elif case == "wrong-event":
        responses[prefix + "/actions/runs/10"]["event"] = "workflow_dispatch"
    elif case == "wrong-job":
        responses[prefix + "/actions/jobs/30"]["name"] = "unrelated / deploy"
    elif case == "mutable":
        responses[prefix + "/releases/tags/v2.4.12"]["immutable"] = False
    else:
        responses[prefix + "/git/tags/" + "b" * 40]["object"]["sha"] = "c" * 40
    with pytest.raises(restore.SiteError):
        recover_g1(tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("release_tag", "v2.4.11"),
        ("release_version", "2.4.11"),
        ("source_dirty", True),
        ("run_attempt", "2"),
        ("workflow_run", "https://github.com/owner/repo/actions/runs/10"),
    ],
)
def test_g1_legacy_build_must_still_match_authenticated_release(g1_api, tmp_path, field, value):
    _, _, _, identity, set_archive = g1_api
    identity[field] = value
    set_archive(identity)
    with pytest.raises(restore.SiteError, match="manual identities do not match"):
        recover_g1(tmp_path)
    assert not list(tmp_path.iterdir())


def test_existing_repo_does_not_accept_g1_name(api, tmp_path):
    _, artifact = api
    artifact["name"] = "repository-manual-v2.4.12-10.1"
    with pytest.raises(restore.SiteError, match="unique retained documentation archive"):
        recover(tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.fixture
def scenario_api(api, monkeypatch):
    repository = backup.SCENARIO_REPOSITORY
    prefix, responses, artifact = rebind_repository(api, repository)
    artifact["name"] = f"docs-{SHA}-1"
    bind_archive(
        monkeypatch,
        artifact,
        repository,
        dict(
            source_commit=SHA,
            source_dirty=False,
            run_id="10",
            run_attempt="1",
            workflow_run=f"https://github.com/{repository}/actions/runs/10",
        ),
    )
    return prefix, responses, artifact


def recover_scenario(tmp_path):
    return backup.recover(
        tmp_path,
        backup.SCENARIO_REPOSITORY,
        "test-token",
        "https://api.github.com",
        "main",
        11,
        None,
        ".github/workflows/verify.yml",
        False,
    )


def test_scenario_exact_source_and_attempt_archive(scenario_api, tmp_path):
    assert recover_scenario(tmp_path)["id"] == 20
    assert (tmp_path / "robot/scenario/runs/10/index.html").read_text() == "old report"
    assert not (tmp_path / "build.json").exists()


@pytest.mark.parametrize(
    "name",
    [f"docs-{'b' * 40}-1", f"docs-{SHA}-2", f"docs-{SHA[:12]}-1", f"docs-{SHA}-1-extra"],
)
def test_scenario_rejects_wrong_source_or_attempt_name(scenario_api, tmp_path, name):
    _, _, artifact = scenario_api
    artifact["name"] = name
    with pytest.raises(restore.SiteError, match="unique retained documentation archive"):
        recover_scenario(tmp_path)
    assert not list(tmp_path.iterdir())


def test_scenario_refuses_a_different_deploy_job(scenario_api, tmp_path):
    prefix, responses, _ = scenario_api
    responses[prefix + "/actions/jobs/30"]["name"] = "manual / deploy"
    with pytest.raises(restore.SiteError, match="deployment provenance does not match"):
        recover_scenario(tmp_path)
    assert not list(tmp_path.iterdir())
