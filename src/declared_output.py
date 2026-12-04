# SPDX-License-Identifier: Apache-2.0
"""Consume a completed public Verifier run without re-executing evaluators.

This source-review route is not enabled by report.yml until its workflow, API
and image pins can move together to a released producer of judgments.json.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path

from details_files import safe_relative


def read_file(root: Path, relative: str) -> bytes:
    current = root
    if root.is_symlink():
        raise ValueError("artifact root is a symlink")
    for part in safe_relative(relative).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError(f"artifact path is a symlink: {relative}")
    if not current.is_file():
        raise ValueError(f"artifact file is missing: {relative}")
    return current.read_bytes()


def document(root: Path, relative: str) -> dict:
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    value = json.loads(read_file(root, relative), object_pairs_hook=pairs)
    if not isinstance(value, dict):
        raise ValueError(f"expected object: {relative}")
    return value


def validate_output(verified: Path, evidence: Path, lines: list[str], records: list) -> dict:
    """Bind transport to the plan's producer and the exact selected input/declarations.

    No evaluator verdict is recomputed here. Authenticity of the workflow, release
    and image is still established by the ordinary plan and artifact download gates.
    """
    judgment = document(verified, "judgments.json")
    bundle = document(verified, "bundle/manifest.json")
    producers = [r for r in records if r.get("name") == "capability-verifier"]
    if len(producers) != 1 or not re.fullmatch(r"[0-9a-f]{40}", producers[0].get("commit", "")):
        raise ValueError("expected one resolved Verifier source commit")
    producer = bundle.get("producer", {})
    if (
        producer.get("id") != "capability-verifier"
        or producer.get("commit") != producers[0]["commit"]
    ):
        raise ValueError("bundle producer does not match the resolved Verifier")
    tag = producers[0].get("tag")
    if tag and producer.get("version") != tag.removeprefix("v"):
        raise ValueError("bundle producer version does not match the resolved release")
    digest = hashlib.sha256(read_file(evidence.parent, evidence.name)).hexdigest()
    if judgment.get("input_sha256") != digest:
        raise ValueError("judgments do not bind the downloaded evidence manifest")
    provenance = judgment.get("provenance")
    stored = json.loads(read_file(verified, "evaluators/evaluators-provenance.json"))
    if not isinstance(provenance, list) or provenance != stored:
        raise ValueError("execution provenance is missing or differs")
    if [p.get("line") for p in provenance] != lines or any(
        p.get("outcome") != "result" for p in provenance
    ):
        raise ValueError("declared execution is missing, refused, failed or mismatched")
    rows = bundle.get("results")
    if not isinstance(rows, list) or not rows:
        raise ValueError("verified bundle has no trial results")
    for row in rows:
        if row.get("provenance", {}).get("input_sha256") != digest:
            raise ValueError("bundle trial does not bind the input manifest")
        for item in row.get("evidence", []):
            raw = read_file(verified / "bundle", item["path"])
            if hashlib.sha256(raw).hexdigest() != item.get("sha256"):
                raise ValueError("bundle evidence checksum mismatch")
    assessment = bundle.get("assessment", {})
    decisions = [
        {"result_id": d["result_id"], "status": d["status"]}
        for d in assessment.get("decisions", [])
    ]
    if decisions != judgment.get("decisions"):
        raise ValueError("stored decisions differ from completed judgments")
    runs = assessment.get("runs")
    if (
        not isinstance(runs, list)
        or not runs
        or any(r.get("grade") != judgment.get("grade") for r in runs)
    ):
        raise ValueError("stored run grade differs from completed judgments")
    return bundle


def exported_data(verified: Path, bundle: dict) -> dict[str, bytes]:
    """Only cited, digest-bound JSON data may accompany the rendered report."""
    citations = {}
    required = set()

    def visit(value):
        if isinstance(value, dict):
            uri, digest = value.get("uri"), value.get("sha256")
            if (
                isinstance(uri, str)
                and isinstance(digest, str)
                and re.fullmatch(r"[0-9a-f]{64}", digest)
            ):
                if uri in citations and citations[uri] != digest:
                    raise ValueError("conflicting data citations")
                citations[uri] = digest
            if value.get("role") in {"thresholds", "recording"}:
                required.add(uri)
            details = value.get("details_file")
            if isinstance(details, dict):
                required.add(details.get("uri"))
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(bundle)
    root = verified / "reports"
    if not root.exists():
        if required:
            raise ValueError("required cited data is missing")
        return {}
    if root.is_symlink():
        raise ValueError("exported data root is a symlink")
    found = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError("exported data contains a symlink")
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        raw = read_file(root, relative)
        if (
            path.suffix != ".json"
            or relative not in citations
            or hashlib.sha256(raw).hexdigest() != citations[relative]
        ):
            raise ValueError(f"uncited or invalid exported data: {relative}")
        if relative in {"report.json", "SHA256SUMS"}:
            raise ValueError("exported data conflicts with rendered output")
        found[relative] = raw
    if not required.issubset(found):
        raise ValueError("required cited data is missing")
    return found


def consume_downloaded(plan: dict, download: Path, *, render=None) -> None:
    from evaluators_run import (
        artifact_dir,
        render_with_reporter,
        reporter_image,
        site_evidence_links,
    )

    render = render or render_with_reporter
    lines = plan.get("evaluators", {}).get("lines", [])
    if not isinstance(lines, list) or any(not isinstance(line, str) for line in lines):
        raise ValueError("expected declaration lines")
    count = 0
    for definition in plan.get("definitions", []):
        if definition.get("execution") != "capability-verifier":
            continue
        prefix = definition["artifactPrefix"]
        records = definition["provenance"]
        for configuration in definition["configurations"]:
            verified = artifact_dir(download / "verified", prefix, "verified", configuration)
            evidence = artifact_dir(download / "evidence", prefix, "evidence", configuration)
            if verified is None or evidence is None:
                raise ValueError("completed Verifier output or evidence is missing")
            bundle = validate_output(verified, evidence / "manifest.json", lines, records)
            data = exported_data(verified, bundle)
            target = download / "reports" / f"{prefix}capability-report-{configuration}"
            if target.is_symlink():
                raise ValueError("report output is a symlink")
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent, prefix=".declared-") as temporary:
                stage = Path(temporary) / "report"
                stage.mkdir()
                for relative, raw in data.items():
                    path = stage / relative
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(raw)
                links_dir = artifact_dir(download / "links", prefix, "links", configuration)
                links = links_dir / "evidence-links.json" if links_dir else None
                links = site_evidence_links(links, download, prefix, configuration, stage)
                render(reporter_image(records), verified / "bundle/manifest.json", stage, links)
                for name in ("report.json", "report.html", "report.md", "report.txt"):
                    read_file(stage, name)
                sums = [
                    hashlib.sha256(p.read_bytes()).hexdigest()
                    + "  "
                    + p.relative_to(stage).as_posix()
                    for p in sorted(stage.rglob("*"))
                    if p.is_file()
                ]
                (stage / "SHA256SUMS").write_text("\n".join(sums) + "\n")
                # Old downloaded pages are replaced only after all validation and rendering.
                backup = Path(temporary) / "previous"
                if target.exists():
                    target.rename(backup)
                try:
                    stage.rename(target)
                except BaseException:
                    if backup.exists():
                        backup.rename(target)
                    raise
                if backup.exists():
                    shutil.rmtree(backup)
            count += 1
    if count == 0:
        raise ValueError("plan contains no Verifier configurations")
