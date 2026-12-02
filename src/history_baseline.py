# SPDX-License-Identifier: Apache-2.0
"""Local prototype: seal a recovery baseline and validate under the caller's deploy lock.

This module never acquires a lock or deploys. The caller must hold its sole Pages
publication lock continuously from validation through deployment.
"""

import argparse
import hashlib
import json
import re
import zipfile
from pathlib import Path

import reports_backup as backup
import reports_restore as restore

LIMIT = 1024 * 1024
FORMAT = "pages-history-baseline/1"


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def identity(run):
    return {
        key: run[key]
        for key in (
            "id",
            "head_sha",
            "run_attempt",
            "_deployment_id",
            "_success_id",
            "_success_time",
        )
    }


def capture(repository, branch, run, artifact, observed):
    return dict(
        format=FORMAT,
        repository=repository,
        branch=branch,
        deployment=identity(run),
        archive={"id": artifact["id"], "digest": artifact["digest"]},
        history=observed,
        history_digest=_digest(observed),
    )


def write(path, receipt):
    data = json.dumps(receipt, sort_keys=True).encode()
    if len(data) > LIMIT:
        raise restore.SiteError("History baseline exceeds size bound")
    path.write_bytes(data)


def seal(receipt, built_tar, producer):
    """Seal after the final tar is built, before uploading a ZIP containing both files."""
    if built_tar.stat().st_size > backup.MAX_EXPANDED:
        raise restore.SiteError("Built Pages tar exceeds prototype size bound")
    with built_tar.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    return dict(receipt, built_tar_sha256=digest, producer=producer)


def validate(bundle, artifact_id, repository, producer, token, api="https://api.github.com"):
    """Single pre-deployment gate; expected producer values come from trusted job outputs."""
    if not token or bundle.stat().st_size > backup.MAX_COMPRESSED:
        raise restore.SiteError("Authenticated bounded publication bundle is required")
    root = (api, "repos", *repository.split("/"))
    metadata = restore._read_json(restore._api_url(*root, "actions/artifacts", artifact_id), token)
    with bundle.open("rb") as source:
        actual = "sha256:" + hashlib.file_digest(source, "sha256").hexdigest()
    repo_id = restore._repository_id(repository, token, api)
    run = restore._workflow_run(repository, producer["id"], token, api)
    if (
        metadata.get("expired") is not False
        or metadata.get("digest") != actual
        or not restore._listed_run_is_this_repository(metadata, repo_id)
        or metadata["workflow_run"].get("id") != producer["id"]
        or metadata["workflow_run"].get("head_sha") != producer["head_sha"]
        or not restore._fetched_run_is_pages_deploy(
            run, repo_id, producer["branch"], deploy_workflow=producer["workflow"]
        )
        or run.get("run_attempt") != producer["run_attempt"]
        or run.get("head_sha") != producer["head_sha"]
    ):
        raise restore.SiteError("Publication artifact producer or digest mismatch")
    with zipfile.ZipFile(bundle) as archive:
        if sorted(archive.namelist()) != ["artifact.tar", "history-baseline.json"]:
            raise restore.SiteError("Publication bundle must contain exactly tar and baseline")
        if (
            archive.getinfo("history-baseline.json").file_size > LIMIT
            or archive.getinfo("artifact.tar").file_size > backup.MAX_EXPANDED
        ):
            raise restore.SiteError("Publication bundle expanded size exceeds bound")
        receipt = json.loads(archive.read("history-baseline.json"))
        with archive.open("artifact.tar") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
    if (
        receipt.get("format") != FORMAT
        or receipt.get("repository") != repository
        or receipt.get("producer") != producer
        or receipt.get("branch") != producer["branch"]
        or receipt.get("built_tar_sha256") != digest
        or not receipt.get("history")
        or receipt.get("history_digest") != _digest(receipt["history"])
    ):
        raise restore.SiteError("Missing or mismatched history baseline")
    bound = backup.last_deployment(
        repository, token, api, producer["branch"], producer["id"], None, None
    )
    if bound is None or identity(bound[0]) != receipt.get("deployment"):
        raise restore.SiteError("Stale history baseline: Pages success changed")
    prior = restore._read_json(
        restore._api_url(*root, "actions/artifacts", receipt["archive"]["id"]), token
    )
    if prior.get("digest") != receipt["archive"]["digest"]:
        raise restore.SiteError("Retained archive identity changed")
    pages = restore._read_json(restore._api_url(*root, "pages"), token)
    site_url = pages.get("html_url", "").rstrip("/") + "/"
    if not site_url.startswith("https://"):
        raise restore.SiteError("Cannot establish protected Pages origin")
    for name, expected in receipt["history"].items():
        backup._safe_path(name)
        if not re.fullmatch("[0-9a-f]{64}", expected):
            raise restore.SiteError("Malformed history digest")
        if hashlib.sha256(backup._public(site_url + name)).hexdigest() != expected:
            raise restore.SiteError("Live history differs from sealed baseline")
    # A second selection catches a success during public evidence reads.
    again = backup.last_deployment(
        repository, token, api, producer["branch"], producer["id"], None, None
    )
    if again is None or identity(again[0]) != receipt["deployment"]:
        raise restore.SiteError("Pages success changed during validation")
    return digest


def main():
    import os

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--artifact-id", type=int, required=True)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--producer-run", type=int, required=True)
    parser.add_argument("--producer-attempt", type=int, required=True)
    parser.add_argument("--producer-sha", required=True)
    parser.add_argument("--producer-workflow", required=True)
    parser.add_argument("--branch", default="main")
    args = parser.parse_args()
    producer = dict(
        id=args.producer_run,
        run_attempt=args.producer_attempt,
        head_sha=args.producer_sha,
        workflow=args.producer_workflow,
        branch=args.branch,
    )
    try:
        digest = validate(
            args.bundle, args.artifact_id, args.repository, producer, os.environ.get("GITHUB_TOKEN")
        )
    except (restore.SiteError, KeyError, ValueError, OSError, zipfile.BadZipFile) as error:
        parser.exit(1, f"History baseline validation refused: {error}\n")
    print(f"Validated Pages tar sha256:{digest}")


if __name__ == "__main__":
    main()
