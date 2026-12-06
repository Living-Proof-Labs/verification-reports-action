# SPDX-License-Identifier: Apache-2.0
"""Re-render each verifier report so its media links name the site's paths.

The trial already ran every declared evaluator line, and the verified bundle holds every
result. Nothing here runs, attaches or judges an evaluator: each configuration's verified
bundle is rendered again with the lock's reporter image, with the evidence links rewritten
to the paths collect copies under ``evidence/``, and the report checksums are rewritten.
capability-report#398 moves this into the reporter, and then this step goes away.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

REPORTER_IMAGE = "ghcr.io/living-proof-labs/livingproof-capability-report"


def reporter_image(records: list) -> str:
    """The reporter image the lock's provenance record names. Not this repo's dev pin."""
    record = next(
        (
            item
            for item in records
            if isinstance(item, dict) and item.get("name") == "livingproof-capability-report"
        ),
        None,
    )
    if record is None:
        raise RuntimeError("resolved pins are missing the reporter")
    tag = str(record.get("tag") or "")
    if tag.startswith("v"):
        tag = tag[1:]
    digest = str(record.get("digest") or "")
    image = f"{REPORTER_IMAGE}:{tag}@{digest}"
    if not digest.startswith("sha256:") or tag == "":
        raise RuntimeError(f"reporter image is not a resolved ref. found {image}")
    return image


def write_report_checksums(report_dir: Path, bundle: dict | None = None) -> None:
    """Hash report files, thresholds.json, and each cited advisory details file.

    Details files come from ``bundle.assessment.advisory_results``. One result
    or a list is accepted. Only the cited relative paths are listed, not a glob.
    """
    from details_files import DetailsPathError, cited_details_uris, safe_relative

    lines = []
    seen: set[str] = set()

    def add(relative: str, data: bytes) -> None:
        if relative in seen:
            return
        seen.add(relative)
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {relative}")

    for name in sorted(path.name for path in report_dir.glob("report.*") if path.is_file()):
        add(name, (report_dir / name).read_bytes())
    thresholds = sorted(
        path.relative_to(report_dir).as_posix()
        for path in report_dir.rglob("thresholds.json")
        if path.is_file() and not path.is_symlink()
    )
    for relative in thresholds:
        add(relative, (report_dir / relative).read_bytes())
    cited: list[str] = []
    for uri in cited_details_uris(bundle or {}):
        try:
            relative = safe_relative(uri).as_posix()
        except DetailsPathError as exc:
            raise RuntimeError(str(exc)) from exc
        if relative not in seen and relative not in cited:
            cited.append(relative)
    for relative in sorted(cited):
        current = report_dir
        for part in PurePosixPath(relative).parts:
            current = current / part
            if current.is_symlink():
                raise RuntimeError(f"cited details file {relative} is a symlink")
        if not current.is_file():
            raise RuntimeError(f"cited details file {relative} is missing")
        add(relative, current.read_bytes())
    (report_dir / "SHA256SUMS").write_text(
        "\n".join(lines) + ("\n" if lines else ""), encoding="utf-8"
    )


def reporter_docker_command(
    image: str,
    manifest: Path,
    report_dir: Path,
    links: Path | None,
    *,
    text: bool = False,
    fmt: str | None = None,
    output: str | None = None,
) -> list[str]:
    """Run the image's own entrypoint as this user, with a writable working directory.

    The reporter image's entrypoint is the CLI and its default user is root. A
    root-owned report cannot be updated by the collect job, so the container
    uses the current uid and writes under ``/out``.
    """
    mounts = [
        "-v",
        f"{manifest.parent.resolve()}:/bundle:ro",
        "-v",
        f"{report_dir.resolve()}:/out",
    ]
    link_args: list[str] = []
    if links is not None and links.is_file():
        mounts += ["-v", f"{links.parent.resolve()}:/links:ro"]
        link_args = ["--evidence-links", f"/links/{links.name}"]
    command = [
        "docker",
        "run",
        "--rm",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-w",
        "/out",
        *mounts,
        image,
    ]
    if text:
        return command + ["render", "/out/report.json"]
    return command + [
        "render",
        f"/bundle/{manifest.name}",
        *link_args,
        "--format",
        fmt or "",
        "-o",
        f"/out/{output}",
    ]


def render_with_reporter(
    image: str, manifest: Path, report_dir: Path, links: Path | None, runner=None
) -> None:
    """Render into an empty directory, then replace the downloaded report files.

    Reporter 3.17.0 refuses to overwrite an ``-o`` target. The capability-report
    artifact already holds ``report.json``, ``report.md`` and ``report.html``, so
    the container writes into a fresh directory mounted at ``/out``.
    """

    def run(command):
        if runner is not None:
            return runner(command)
        return subprocess.run(command, capture_output=True, text=True, check=False)

    report_dir.mkdir(parents=True, exist_ok=True)
    names = ("report.json", "report.md", "report.html", "report.txt")
    with tempfile.TemporaryDirectory(prefix="vra-reporter-") as scratch_name:
        scratch = Path(scratch_name)
        for fmt, name in (
            ("json", "report.json"),
            ("markdown", "report.md"),
            ("html", "report.html"),
        ):
            completed = run(
                reporter_docker_command(image, manifest, scratch, links, fmt=fmt, output=name)
            )
            _require_ran(completed, f"reporter {fmt}")
        completed = run(reporter_docker_command(image, manifest, scratch, links, text=True))
        _require_ran(completed, "reporter text")
        (scratch / "report.txt").write_text(completed.stdout or "", encoding="utf-8")
        missing = [name for name in names if not (scratch / name).is_file()]
        if missing:
            raise RuntimeError(f"reporter left no {', '.join(missing)}")
        for name in names:
            shutil.move(scratch / name, report_dir / name)


def _require_ran(completed, label: str) -> None:
    code = getattr(completed, "returncode", 0)
    if code not in (0, None):
        detail = (getattr(completed, "stderr", "") or "").strip()
        raise RuntimeError(f"{label} exited {code}. {detail}")


def artifact_dir(parent: Path, prefix: str, kind: str, configuration: str) -> Path | None:
    if not parent.is_dir():
        return None
    direct = parent / f"{prefix}{kind}-{configuration}"
    return direct if direct.is_dir() else None


_SITE_PATH = re.compile(r"[A-Za-z0-9._~!$&'()*+,;=@%/-]{1,240}")
_VIDEO_SUFFIXES = {".mp4", ".webm", ".mov", ".mkv", ".avi"}


def _site_path(root: Path, file: Path, folder: str) -> str | None:
    """The path the site publishes ``file`` at, or None when no page may point at it."""
    relative = f"evidence/{folder}/{file.relative_to(root).as_posix()}"
    if not _SITE_PATH.fullmatch(relative) or "artifact" in relative.lower():
        return None
    return relative


def _trial_video(download: Path, prefix: str, configuration: str, entry: dict) -> str | None:
    seed, status = entry.get("seed"), entry.get("status")
    if type(seed) is not int or status not in {"PASS", "FAIL"}:
        return None
    root = download / "video"
    if not root.is_dir():
        return None
    name = re.compile(
        rf"{re.escape(prefix)}video-{re.escape(configuration)}-seed-0*{seed}-{status.lower()}"
    )
    found = [
        file
        for directory in sorted(root.iterdir())
        if directory.is_dir() and name.fullmatch(directory.name)
        for file in sorted(directory.rglob("*"))
        if file.is_file() and file.suffix.lower() in _VIDEO_SUFFIXES
    ]
    if len(found) != 1:
        return None
    directory = next(parent for parent in found[0].parents if parent.parent == root)
    return _site_path(directory, found[0], "video")


def _trial_recordings(download: Path, prefix: str, configuration: str) -> list[tuple[str, str]]:
    """(name, site path) of each trial recording, not the robot-side copies."""
    root = download / "mcap" / f"{prefix}mcap-{configuration}"
    if not root.is_dir():
        return []
    found = []
    for file in sorted(root.rglob("*.mcap")):
        if not file.is_file() or file.name.endswith(".robot.mcap"):
            continue
        path = _site_path(root, file, "mcap")
        if path:
            found.append((file.stem, path))
    return found


def site_evidence_links(
    links: Path | None, download: Path, prefix: str, configuration: str, out: Path
) -> Path | None:
    """Give the reporter the site paths of the media this job copies into the run folder.

    The verifier workflow uploads each link as a GitHub Actions artifact address. The
    reporter never renders those, so a published page showed 'video' and the MCAP entry as
    plain text. The collect job copies the same files under ``evidence/``, so each link that
    names one is given that relative path. Any other link is passed through unchanged.
    """
    if links is None or not links.is_file():
        return links
    document = json.loads(links.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("links"), list):
        return links
    resolved: list = []
    for entry in document["links"]:
        if not isinstance(entry, dict) or entry.get("path") or not entry.get("url"):
            resolved.append(entry)
        elif entry.get("kind") == "video" and (
            path := _trial_video(download, prefix, configuration, entry)
        ):
            resolved.append({**entry, "path": path})
        elif (
            entry.get("kind") == "mcap"
            and "seed" not in entry
            and (recordings := _trial_recordings(download, prefix, configuration))
        ):
            for name, path in recordings:
                label = entry.get("label") if len(recordings) == 1 else f"MCAP {name}"
                resolved.append({**entry, "label": label, "path": path})
        else:
            resolved.append(entry)
    target = out / "evidence-links.json"
    target.write_text(json.dumps({**document, "links": resolved}, indent=2) + "\n", "utf-8")
    return target


def run_downloaded(plan: dict, download: Path, out_root: Path, render=None) -> int:
    """Re-render every verifier configuration's report. Returns how many were rendered."""
    render = render_with_reporter if render is None else render
    rendered = 0
    for item in plan.get("definitions") or []:
        if not isinstance(item, dict) or item.get("execution") != "capability-verifier":
            continue
        prefix = str(item.get("artifactPrefix") or "")
        records = item.get("provenance") if isinstance(item.get("provenance"), list) else []
        for configuration in item.get("configurations") or []:
            verified_dir = artifact_dir(download / "verified", prefix, "verified", configuration)
            report_dir = artifact_dir(
                download / "reports", prefix, "capability-report", configuration
            )
            bundle_path = verified_dir / "bundle" / "manifest.json" if verified_dir else None
            if bundle_path is None or report_dir is None or not bundle_path.is_file():
                where = item.get("path") or item.get("id")
                raise RuntimeError(
                    f"{where}: verified bundle or capability report for {configuration} is missing"
                )
            links_dir = artifact_dir(download / "links", prefix, "links", configuration)
            links = links_dir / "evidence-links.json" if links_dir else None
            out = out_root / str(item.get("id") or "definition") / str(configuration)
            out.mkdir(parents=True, exist_ok=True)
            links = site_evidence_links(links, download, prefix, str(configuration), out)
            bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
            render(
                reporter_image(records),
                bundle_path,
                report_dir,
                links if links is not None and links.is_file() else None,
            )
            write_report_checksums(report_dir, bundle)
            rendered += 1
    return rendered


def main(argv: list[str] | None = None) -> int:
    del argv
    plan_path = Path(os.environ.get("INPUT_PLAN_PATH") or "")
    download = Path(os.environ.get("INPUT_DOWNLOAD_ROOT") or "downloaded")
    if not plan_path.is_file():
        print("site-media: INPUT_PLAN_PATH is missing", file=sys.stderr)
        return 1
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    try:
        rendered = run_downloaded(plan, download, download / "site-media")
    except Exception as exc:
        print(f"site-media: {exc}", file=sys.stderr)
        return 1
    print(f"site-media: re-rendered {rendered} report(s) with site media links")
    return 0


if __name__ == "__main__":
    sys.exit(main())
