# SPDX-License-Identifier: Apache-2.0
"""Recover reports from a retained manual belonging to the last actual Pages deploy."""

import hashlib
import json
import re
import shutil
import stat
import tempfile
import urllib.error
import urllib.parse
import zipfile
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath

import reports_restore as restore

MAX_COMPRESSED = 64 * 1024**2
MAX_EXPANDED = 128 * 1024**2
MAX_DOCUMENT = 4 * 1024**2
MAX_FILES = 10000
CHUNK = 64 * 1024
G1_REPOSITORY = "Living-Proof-Labs/livingproof-unitree-g1"
G1_RELEASE_WORKFLOW = ".github/workflows/release.yml"
G1_DEPLOY_JOB = "deploy-manual / deploy"
SCENARIO_REPOSITORY = "Living-Proof-Labs/livingproof-evaluator-scenario"
HISTORICAL_DEPLOY = {
    G1_REPOSITORY: (G1_RELEASE_WORKFLOW, "workflow_run", G1_DEPLOY_JOB),
    SCENARIO_REPOSITORY: (".github/workflows/verify.yml", "push", "deploy"),
}
STABLE_TAG = r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
GIT_SHA = re.compile(r"[a-f0-9]{40}")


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
    successes = []
    for deployment in _pages(repository, token, api, "deployments", environment="github-pages"):
        statuses = list(_pages(repository, token, api, f"deployments/{deployment['id']}/statuses"))
        for status in statuses:
            if status.get("state") == "success":
                try:
                    timestamp = datetime.fromisoformat(status["created_at"].replace("Z", "+00:00"))
                    if timestamp.tzinfo is None:
                        raise ValueError("timezone missing")
                except (KeyError, ValueError) as error:
                    raise restore.SiteError("Pages success timestamp is not verifiable") from error
                successes.append((timestamp, deployment, status))
    if successes:
        successes.sort(key=lambda item: item[0], reverse=True)
        timestamp, deployment, status = successes[0]
        if any(t == timestamp and d["id"] != deployment["id"] for t, d, _ in successes[1:]):
            raise restore.SiteError("Ambiguous latest successful Pages deployment")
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
        expected = HISTORICAL_DEPLOY.get(repository)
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
            or (
                expected is not None
                and (
                    branch != "main"
                    or run.get("id") != run_id
                    or (run.get("path"), run.get("event"), job.get("name")) != expected
                )
            )
        ):
            raise restore.SiteError("Last successful Pages deployment provenance does not match")
        run = dict(
            run,
            _deployment_id=deployment["id"],
            _success_id=status.get("id"),
            _success_time=status["created_at"],
        )
        return run, repository_id
    return None


def _g1_retained_tag(name, run):
    """Recognize only the name emitted by G1's exact historical release attempt."""
    if not isinstance(name, str):
        return None
    attempt = restore._github_id(run.get("run_attempt"))
    run_id = restore._github_id(run.get("id"))
    if attempt is None or attempt < 1 or run_id is None or run_id < 1:
        return None
    match = re.fullmatch(rf"repository-manual-({STABLE_TAG})-{run_id}\.{attempt}", name)
    return match[1] if match and len(match[1]) <= 64 else None


def _verify_g1_retained_tag(repository, token, api, tag, run):
    """Bind the eligible archive's tag through the immutable release and actual Git ref."""

    def read(*path):
        return restore._read_json(
            restore._api_url(api, "repos", *repository.split("/"), *path), token
        )

    release = read("releases", "tags", tag)
    if (
        release.get("tag_name") != tag
        or release.get("immutable") is not True
        or release.get("draft") is not False
        or release.get("prerelease") is not False
        or not release.get("published_at")
    ):
        raise restore.SiteError("G1 retained manual must refer to the immutable stable release")
    target = read("git", "ref", "tags", tag).get("object") or {}
    for _ in range(4):
        if target.get("type") != "tag" or not GIT_SHA.fullmatch(target.get("sha") or ""):
            break
        target = read("git", "tags", target["sha"]).get("object") or {}
    if (
        target.get("type") != "commit"
        or not GIT_SHA.fullmatch(target.get("sha") or "")
        or target["sha"] != run.get("head_sha")
    ):
        raise restore.SiteError("G1 retained manual tag does not match the deployed commit")


def _scenario_retained_name(run):
    attempt = restore._github_id(run.get("run_attempt"))
    sha = run.get("head_sha")
    if attempt is None or attempt < 1 or not isinstance(sha, str) or not GIT_SHA.fullmatch(sha):
        raise restore.SiteError("Invalid Scenario retained archive source")
    return f"docs-{sha}-{attempt}"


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
    if repository == G1_REPOSITORY:
        candidates = [
            a
            for a in artifacts
            if a.get("expired") is False and _g1_retained_tag(a.get("name"), run)
        ]
    elif repository == SCENARIO_REPOSITORY:
        expected_name = _scenario_retained_name(run)
        candidates = [
            a for a in artifacts if a.get("expired") is False and a.get("name") == expected_name
        ]
    else:
        candidates = [
            a
            for a in artifacts
            if a.get("name", "").endswith(f"-documentation-review-{run['run_attempt']}")
            and a.get("expired") is False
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
    if repository == G1_REPOSITORY:
        tag = _g1_retained_tag(artifact["name"], run)
        _verify_g1_retained_tag(repository, token, api, tag, run)
    return artifact, run


def download(url, token, destination, limit=MAX_COMPRESSED):
    """Stream to bounded private storage; never materialize a complete response."""
    current = url
    home = restore._host(url)
    for _ in range(restore._MAX_REDIRECTS + 1):
        if urllib.parse.urlsplit(current).scheme != "https":
            raise restore.SiteError("Retained archive download requires HTTPS")
        try:
            with restore._open_once(
                current, token if restore._host(current) == home else None
            ) as response:
                length = response.headers.get("Content-Length")
                if length is not None and (not length.isdigit() or int(length) > limit):
                    raise restore.SiteError("Retained archive advertised size exceeds bound")
                total = 0
                digest = hashlib.sha256()
                with destination.open("xb") as output:
                    while True:
                        block = response.read(min(CHUNK, limit - total + 1))
                        if not block:
                            break
                        total += len(block)
                        if total > limit:
                            raise restore.SiteError("Retained archive streamed size exceeds bound")
                        output.write(block)
                        digest.update(block)
                return digest.hexdigest()
        except urllib.error.HTTPError as error:
            try:
                if error.code not in restore._REDIRECTS:
                    raise restore.SiteError("Retained archive download failed") from error
                current = restore._redirect_target(current, error)
            finally:
                error.close()
    raise restore.SiteError("Too many retained archive redirects")


def _public(url):
    # Never send credentials or follow redirects when reading public evidence.
    with restore._open_once(url, None) as response:
        data = response.read(MAX_DOCUMENT + 1)
        if len(data) > MAX_DOCUMENT:
            raise restore.SiteError("Live history document exceeds bound")
        return data


def _safe_path(name):
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "\\" in name or str(path) != name.rstrip("/"):
        raise restore.SiteError("Unsafe retained documentation path")
    return path


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.extend(value for key, value in attrs if key == "href" and value)


def validate_and_stage(archive_path, run, repository, site_url, staging, *, g1_release_tag=None):
    """Bind live indexes/checksums to all retained historical files, then stage."""
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        names = [entry.filename for entry in entries if not entry.is_dir()]
        if (
            len(entries) > MAX_FILES
            or sum(e.file_size for e in entries) > MAX_EXPANDED
            or len(names) != len(set(names))
        ):
            raise restore.SiteError("Retained archive size or duplicate-path bound exceeded")
        for entry in entries:
            _safe_path(entry.filename)
            if stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise restore.SiteError("Unsafe retained documentation entry")

        def document(name):
            if archive.getinfo(name).file_size > MAX_DOCUMENT:
                raise restore.SiteError("Retained history document exceeds bound")
            return archive.read(name)

        build_bytes = document("build.json")
        build = json.loads(build_bytes)
        workflow_url = f"https://github.com/{repository}/actions/runs/{run['id']}"
        if repository == G1_REPOSITORY and g1_release_tag:
            identity_matches = (
                build.get("kind") == "release"
                and build.get("release_tag") == g1_release_tag
                and build.get("release_version") == g1_release_tag[1:]
                and build.get("release_url")
                == f"https://github.com/{repository}/releases/tag/{g1_release_tag}"
                and build.get("workflow_run", workflow_url) == workflow_url
            )
        else:
            identity_matches = build.get("workflow_run") == workflow_url
        if (
            build.get("source_commit") != run["head_sha"]
            or str(build.get("run_id")) != str(run["id"])
            or str(build.get("run_attempt")) != str(run["run_attempt"])
            or not identity_matches
            or build.get("source_dirty") is not False
            or _public(site_url + "build.json") != build_bytes
        ):
            raise restore.SiteError("Live and retained manual identities do not match")
        observed = {"build.json": hashlib.sha256(build_bytes).hexdigest()}
        pending = ["reports/index.html"]
        visited = set()
        indexed_runs = set()
        while pending:
            name = pending.pop()
            if name in visited:
                continue
            if len(visited) >= MAX_FILES:
                raise restore.SiteError("Too many live history indexes")
            visited.add(name)
            public = _public(site_url + name)
            if public != document(name):
                raise restore.SiteError("Live index differs from retained history")
            observed[name] = hashlib.sha256(public).hexdigest()
            parser = _Links()
            parser.feed(public.decode("utf-8"))
            for link in parser.links:
                url = urllib.parse.urldefrag(urllib.parse.urljoin(site_url + name, link))[0]
                if not url.startswith(site_url + "reports/"):
                    continue
                relative = urllib.parse.unquote(url[len(site_url) :])
                if "?" in relative:
                    raise restore.SiteError("Ambiguous live history link")
                if relative.endswith("/"):
                    relative += "index.html"
                _safe_path(relative)
                if relative.endswith("/index.html"):
                    pending.append(relative)
                    if re.fullmatch(r"reports/[^/]+/[^/]+/runs/[^/]+/index.html", relative):
                        indexed_runs.add(relative.removesuffix("/index.html"))
        manifests = {
            n.removesuffix("/run.json")
            for n in names
            if re.fullmatch(r"reports/[^/]+/[^/]+/runs/[^/]+/run.json", n)
        }
        marker_bytes = document("reports/site.json")
        marker = json.loads(marker_bytes)
        if (
            not manifests
            or indexed_runs != manifests
            or marker.get("runs") != len(manifests)
            or _public(site_url + "reports/site.json") != marker_bytes
        ):
            raise restore.SiteError("Retained archive is missing live-indexed history")
        observed["reports/site.json"] = hashlib.sha256(marker_bytes).hexdigest()
        for parent in manifests:
            record = json.loads(document(parent + "/run.json"))
            if str(record.get("run", {}).get("id")) != parent.rsplit("/", 1)[-1]:
                raise restore.SiteError("Historical run identity mismatch")
            sums_name = parent + "/SHA256SUMS"
            sums = document(sums_name)
            if _public(site_url + sums_name) != sums:
                raise restore.SiteError("Live historical checksums differ")
            observed[sums_name] = hashlib.sha256(sums).hexdigest()
            checked = set()
            for line in sums.decode().splitlines():
                match = re.fullmatch(r"([0-9a-f]{64})  (.+)", line)
                if not match:
                    raise restore.SiteError("Malformed historical checksum record")
                expected, relative = match.groups()
                _safe_path(relative)
                target = parent + "/" + relative
                if target in checked or relative == "SHA256SUMS":
                    raise restore.SiteError("Duplicate historical checksum record")
                checked.add(target)
                with archive.open(target) as source:
                    digest = hashlib.file_digest(source, "sha256").hexdigest()
                if digest != expected:
                    raise restore.SiteError("Historical file checksum mismatch")
            required = {n for n in names if n.startswith(parent + "/") and n != sums_name}
            if not checked or checked != required:
                raise restore.SiteError("Incomplete historical checksum coverage")
        for name in names:
            if name.startswith("reports/"):
                target = staging / name[len("reports/") :]
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(name) as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output, CHUNK)
        return observed


def recover(
    destination, repository, token, api, branch, current_run, pages_job, deploy_workflow, dry_run
):
    selected = select(repository, token, api, branch, current_run, pages_job, deploy_workflow)
    if selected is None:
        return None
    artifact, run = selected
    if dry_run:
        return artifact
    pages = restore._read_json(
        restore._api_url(api, "repos", *repository.split("/"), "pages"), token
    )
    site_url = pages.get("html_url", "")
    parsed = urllib.parse.urlsplit(site_url)
    if parsed.scheme != "https" or not parsed.netloc or parsed.query or parsed.fragment:
        raise restore.SiteError("Cannot establish live Pages origin")
    site_url = site_url.rstrip("/") + "/"
    if any(destination.iterdir()):
        raise restore.SiteError("Retained history recovery requires an empty destination")
    with tempfile.TemporaryDirectory(prefix=".history-", dir=destination.parent) as directory:
        temporary = Path(directory)
        compressed = temporary / "archive.zip"
        staging = temporary / "reports"
        staging.mkdir()
        advertised = artifact.get("size_in_bytes")
        if not isinstance(advertised, int) or not 0 < advertised <= MAX_COMPRESSED:
            raise restore.SiteError("Retained archive advertised size exceeds bound")
        actual_digest = download(
            restore._api_url(
                api, "repos", *repository.split("/"), "actions/artifacts", artifact["id"], "zip"
            ),
            token,
            compressed,
        )
        if "sha256:" + actual_digest != artifact["digest"]:
            raise restore.SiteError("Retained documentation archive digest mismatch")
        try:
            if repository == G1_REPOSITORY:
                observed = validate_and_stage(
                    compressed,
                    run,
                    repository,
                    site_url,
                    staging,
                    g1_release_tag=_g1_retained_tag(artifact["name"], run),
                )
            else:
                observed = validate_and_stage(compressed, run, repository, site_url, staging)
        except (KeyError, ValueError, zipfile.BadZipFile, UnicodeError) as error:
            raise restore.SiteError("Invalid retained report history") from error
        for name, expected in observed.items():
            if hashlib.sha256(_public(site_url + name)).hexdigest() != expected:
                raise restore.SiteError("Live history changed during recovery")
        bound = last_deployment(
            repository, token, api, branch, current_run, pages_job, deploy_workflow
        )
        if bound != (run, restore._repository_id(repository, token, api)):
            raise restore.SiteError("Pages deployment changed during recovery")
        if hashlib.sha256(_public(site_url + "build.json")).hexdigest() != observed["build.json"]:
            raise restore.SiteError("Live history changed during final deployment check")
        if any(destination.iterdir()):
            raise restore.SiteError("Restore destination changed during recovery")
        staging.replace(destination)
    import history_baseline

    return dict(
        artifact,
        _history_baseline=history_baseline.capture(repository, branch, run, artifact, observed),
    )
