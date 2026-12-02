# SPDX-License-Identifier: Apache-2.0
"""Recover reports from a retained manual belonging to the last actual Pages deploy."""

import hashlib
import io
import json
import re
import stat
import tarfile
import zipfile
from pathlib import PurePosixPath

import reports_restore as restore


def _pages(repository, token, api, resource, key=None, **query):
    for page in range(1, 11):
        payload = restore._read_json(
            restore._api_url(
                api,
                "repos",
                *repository.split("/"),
                resource,
                query={**query, "per_page": 100, "page": page},
            ),
            token,
        )
        batch = payload[key] if key else payload
        if not isinstance(batch, list):
            raise restore.SiteError("Invalid retained history API response")
        yield from batch
        if len(batch) < 100:
            return
    raise restore.SiteError("Retained history lookup exceeded pagination limit")


def last_deployment(repository, token, api, branch, current_run, pages_job, deploy_workflow):
    """Bind the Pages success status to its actual job, attempt, SHA and repository."""
    repository_id = restore._repository_id(repository, token, api)
    for deployment in _pages(repository, token, api, "deployments", environment="github-pages"):
        statuses = list(_pages(repository, token, api, f"deployments/{deployment['id']}/statuses"))
        successful = [s for s in statuses if s.get("state") == "success"]
        if not successful:
            continue
        status = successful[0]
        match = re.fullmatch(
            rf"https://github\.com/{re.escape(repository)}/actions/runs/(\d+)/job/(\d+)",
            status.get("log_url", ""),
        )
        if not match:
            raise restore.SiteError("Cannot bind the last successful Pages deployment to a job")
        run_id, job_id = map(int, match.groups())
        run = restore._workflow_run(repository, run_id, token, api)
        job = restore._read_json(
            restore._api_url(api, "repos", *repository.split("/"), "actions/jobs", job_id), token
        )
        if (
            run_id == current_run
            or not restore._fetched_run_is_pages_deploy(
                run, repository_id, branch, deploy_workflow=deploy_workflow
            )
            or deployment.get("sha") != run.get("head_sha")
            or job.get("head_sha") != run.get("head_sha")
            or job.get("run_id") != run_id
            or job.get("conclusion") != "success"
            or not restore._matches_pages_job(job.get("name"), pages_job)
            or job.get("run_attempt") != run.get("run_attempt")
        ):
            raise restore.SiteError("Last successful Pages deployment provenance does not match")
        return run, repository_id
    return None


def select(repository, token, api, branch, current_run, pages_job=None, deploy_workflow=None):
    if not token:
        raise restore.SiteError("Retained history recovery requires authenticated GitHub access")
    bound = last_deployment(repository, token, api, branch, current_run, pages_job, deploy_workflow)
    if bound is None:
        return None
    run, repository_id = bound
    artifacts = list(
        _pages(repository, token, api, f"actions/runs/{run['id']}/artifacts", "artifacts")
    )
    candidates = [
        a
        for a in artifacts
        if a.get("name", "").endswith(f"-documentation-review-{run['run_attempt']}")
        and not a.get("expired")
    ]
    if len(candidates) != 1:
        raise restore.SiteError(
            "Last Pages deployment has no unique retained documentation archive"
        )
    artifact = candidates[0]
    if (
        not restore._listed_run_is_this_repository(artifact, repository_id)
        or artifact["workflow_run"].get("id") != run["id"]
        or artifact["workflow_run"].get("head_sha") != run["head_sha"]
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", artifact.get("digest", ""))
    ):
        raise restore.SiteError("Retained documentation archive provenance or digest is missing")
    return artifact, run


def pages_layout(data, artifact, run, repository):
    """Validate a complete manual ZIP before adapting its reports to the existing extractor."""
    if "sha256:" + hashlib.sha256(data).hexdigest() != artifact["digest"]:
        raise restore.SiteError("Retained documentation archive digest mismatch")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if (
                len(entries) > restore.MAX_RESTORED_FILES
                or sum(i.file_size for i in entries) > restore.MAX_RESTORED_BYTES
            ):
                raise restore.SiteError("Retained documentation archive exceeds size limits")
            names = [i.filename for i in entries]
            if len(names) != len(set(names)):
                raise restore.SiteError("Duplicate retained documentation path")
            for entry in entries:
                path = PurePosixPath(entry.filename)
                mode = entry.external_attr >> 16
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in entry.filename
                    or stat.S_ISLNK(mode)
                    or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR))
                ):
                    raise restore.SiteError("Unsafe retained documentation path")
            build = json.loads(archive.read("build.json"))
            if (
                build.get("source_commit") != run["head_sha"]
                or str(build.get("run_id")) != str(run["id"])
                or str(build.get("run_attempt")) != str(run["run_attempt"])
                or build.get("workflow_run")
                != f"https://github.com/{repository}/actions/runs/{run['id']}"
                or build.get("source_dirty") is not False
            ):
                raise restore.SiteError("Retained manual build identity mismatch")
            marker = json.loads(archive.read("reports/site.json"))
            manifests = [
                n for n in names if re.fullmatch(r"reports/[^/]+/[^/]+/runs/[^/]+/run.json", n)
            ]
            if (
                not manifests
                or marker.get("runs") != len(manifests)
                or "reports/index.html" not in names
            ):
                raise restore.SiteError("Retained archive is missing report history")
            for name in manifests:
                record = json.loads(archive.read(name))
                parent = PurePosixPath(name).parent
                if str(record.get("run", {}).get("id")) != parent.name:
                    raise restore.SiteError("Historical run identity mismatch")
                archive.read(str(parent / "index.html"))
                sums = archive.read(str(parent / "SHA256SUMS")).decode()
                for line in sums.splitlines():
                    expected, relative = line.split(maxsplit=1)
                    relative = relative.lstrip("*")
                    path = PurePosixPath(relative)
                    if path.is_absolute() or ".." in path.parts or "\\" in relative:
                        raise restore.SiteError("Unsafe historical checksum path")
                    if hashlib.sha256(archive.read(str(parent / path))).hexdigest() != expected:
                        raise restore.SiteError("Historical file checksum mismatch")
            tar_bytes = io.BytesIO()
            with tarfile.open(fileobj=tar_bytes, mode="w") as tar:
                for entry in entries:
                    if entry.filename.startswith("reports/") and not entry.is_dir():
                        contents = archive.read(entry)
                        info = tarfile.TarInfo(entry.filename)
                        info.size = len(contents)
                        info.mode = 0o600
                        tar.addfile(info, io.BytesIO(contents))
    except (KeyError, ValueError, zipfile.BadZipFile, UnicodeError) as error:
        raise restore.SiteError(f"Invalid retained report history: {error}") from error
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("artifact.tar", tar_bytes.getvalue())
    return output.getvalue()


def recover(
    destination, repository, token, api, branch, current_run, pages_job, deploy_workflow, dry_run
):
    selected = select(repository, token, api, branch, current_run, pages_job, deploy_workflow)
    if selected is None:
        return None
    artifact, run = selected
    if dry_run:
        return artifact
    # Construct the authenticated endpoint rather than trusting a metadata-provided URL.
    data = restore._download_pages_archive(
        restore._api_url(
            api, "repos", *repository.split("/"), "actions/artifacts", artifact["id"], "zip"
        ),
        token,
    )
    layout = pages_layout(data, artifact, run, repository)
    if any(destination.iterdir()):
        raise restore.SiteError("Retained history recovery requires an empty destination")
    restore.extract_pages_reports(layout, destination)
    return artifact
