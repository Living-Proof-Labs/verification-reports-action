# SPDX-License-Identifier: Apache-2.0
"""The collect job's one remaining step: re-render each verifier report with site media links.

The trial already ran every declared line and the verified bundle holds every result, so this
step runs no evaluator and adds nothing to the bundle. Each test fails when its fix is reverted.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from site_media import (
    main,
    render_with_reporter,
    reporter_docker_command,
    reporter_image,
    run_downloaded,
    site_evidence_links,
)

ROOT = Path(__file__).resolve().parents[1]


def _records():
    return [
        {
            "name": "livingproof-capability-report",
            "tag": "v3.17.0",
            "digest": "sha256:" + "ab" * 32,
        }
    ]


def _verdict(report_dir: Path) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    text = "Hallway: overall FAIL.\n"
    (report_dir / "report.md").write_text(text, encoding="utf-8")
    (report_dir / "report.txt").write_text(text, encoding="utf-8")
    (report_dir / "report.html").write_text(
        "<p class='stored-status'>Hallway: overall FAIL.</p>\n", encoding="utf-8"
    )
    (report_dir / "report.json").write_text("{}\n", encoding="utf-8")


def _render(image, manifest, report_dir, links):
    del manifest, links
    assert "3.16.0" not in image
    assert image.startswith("ghcr.io/living-proof-labs/livingproof-capability-report:3.17.0@")
    _verdict(report_dir)


def test_reporter_docker_runs_as_the_current_user_and_keeps_the_image_entrypoint(tmp_path):
    image = reporter_image(_records())
    manifest = tmp_path / "bundle" / "manifest.json"
    manifest.parent.mkdir()
    manifest.write_text("{}\n", encoding="utf-8")
    report = tmp_path / "report"
    report.mkdir()
    links = tmp_path / "links" / "evidence-links.json"
    links.parent.mkdir()
    links.write_text("{}\n", encoding="utf-8")
    command = reporter_docker_command(
        image, manifest, report, links, fmt="html", output="report.html"
    )
    assert command[command.index("--user") + 1] == f"{os.getuid()}:{os.getgid()}"
    assert command[command.index("-w") + 1] == "/out"
    assert "--entrypoint" not in command
    assert command[command.index(image) + 1] == "render"
    assert "3.16.0" not in image
    text = reporter_docker_command(image, manifest, report, None, text=True)
    assert text[-2:] == ["render", "/out/report.json"]


def test_reporter_image_follows_the_lock_pin():
    image = reporter_image(_records())
    assert (
        image
        == "ghcr.io/living-proof-labs/livingproof-capability-report:3.17.0@" + "sha256:" + "ab" * 32
    )
    assert "3.16.0" not in image


def _out_mount(command) -> Path:
    args = list(command)
    for index, arg in enumerate(args):
        if arg == "-v" and index + 1 < len(args) and args[index + 1].endswith(":/out"):
            return Path(args[index + 1][: -len(":/out")])
    raise AssertionError("the reporter command does not mount /out")


def test_render_uses_an_empty_directory_when_the_report_already_exists(tmp_path):
    report = tmp_path / "report"
    report.mkdir()
    (report / "report.json").write_text('{"old": true}\n', encoding="utf-8")
    (report / "report.md").write_text("old md\n", encoding="utf-8")
    (report / "report.html").write_text("old html\n", encoding="utf-8")
    (report / "report.txt").write_text("old txt\n", encoding="utf-8")
    (report / "thresholds.json").write_text("{}\n", encoding="utf-8")
    manifest = tmp_path / "bundle" / "manifest.json"
    manifest.parent.mkdir()
    manifest.write_text("{}\n", encoding="utf-8")

    def runner(command):
        host = _out_mount(command)
        args = list(command)
        if "-o" in args:
            target = Path(args[args.index("-o") + 1]).name
            if (host / target).exists():
                raise FileExistsError(f"[Errno 17] File exists: '/out/{target}'")
            (host / target).write_text(f"rendered {target}\n", encoding="utf-8")
            return subprocess.CompletedProcess(command, 0, "", "")
        return subprocess.CompletedProcess(command, 0, "rendered text\n", "")

    render_with_reporter(reporter_image(_records()), manifest, report, None, runner=runner)
    assert (report / "report.json").read_text(encoding="utf-8") == "rendered report.json\n"
    assert (report / "report.md").read_text(encoding="utf-8") == "rendered report.md\n"
    assert (report / "report.html").read_text(encoding="utf-8") == "rendered report.html\n"
    assert (report / "report.txt").read_text(encoding="utf-8") == "rendered text\n"
    assert (report / "thresholds.json").read_text(encoding="utf-8") == "{}\n"


RUN_URL = (
    "https://github.com/Living-Proof-Labs/verification-reports-action/actions/runs/46110994356"
)
ARTIFACT_URL = RUN_URL + "/artifacts/"


def _real_links_document() -> dict:
    """The links artifact the verifier workflow uploaded for the real G1 run 46110994356."""
    return {
        "run": RUN_URL,
        "links": [
            {
                "label": "MCAP, all 1 trials",
                "url": ARTIFACT_URL + "15249926376",
                "kind": "mcap",
            },
            {
                "label": "video",
                "url": ARTIFACT_URL + "15249856767",
                "kind": "video",
                "seed": 1,
                "status": "FAIL",
            },
        ],
    }


def _downloaded_media(download: Path, prefix: str = "vra-unitree-g1-hallway-") -> None:
    """The media artifacts the real run downloaded, named as the verifier names them."""
    video = download / "video" / f"{prefix}video-stock-seed-1-fail"
    video.mkdir(parents=True)
    (video / "trial-01-fail.mp4").write_bytes(b"mp4")
    mcap = download / "mcap" / f"{prefix}mcap-stock"
    (mcap / "mcap").mkdir(parents=True)
    (mcap / "mcap" / "trial-01.mcap").write_bytes(b"mcap")
    (mcap / "mcap" / "trial-01.robot.mcap").write_bytes(b"robot")
    (mcap / "mcap" / "trial-01.binding.json").write_text("{}\n", encoding="utf-8")
    (mcap / "media.json").write_text("{}\n", encoding="utf-8")


def test_artifact_links_become_the_site_paths_of_the_files_the_collect_job_copies(tmp_path):
    download = tmp_path / "downloaded"
    _downloaded_media(download)
    source = tmp_path / "evidence-links.json"
    source.write_text(json.dumps(_real_links_document()) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    resolved = site_evidence_links(source, download, "vra-unitree-g1-hallway-", "stock", out)
    document = json.loads(resolved.read_text(encoding="utf-8"))
    assert document["run"] == RUN_URL
    mcap, video = document["links"]
    assert (mcap["kind"], mcap["label"], mcap["path"]) == (
        "mcap",
        "MCAP, all 1 trials",
        "evidence/mcap/mcap/trial-01.mcap",
    )
    assert (video["kind"], video["seed"], video["status"], video["path"]) == (
        "video",
        1,
        "FAIL",
        "evidence/video/trial-01-fail.mp4",
    )
    assert json.loads(source.read_text(encoding="utf-8")) == _real_links_document()


def test_each_trial_recording_gets_its_own_link_when_there_are_several(tmp_path):
    download = tmp_path / "downloaded"
    _downloaded_media(download)
    extra = download / "mcap" / "vra-unitree-g1-hallway-mcap-stock" / "mcap"
    (extra / "trial-02.mcap").write_bytes(b"mcap")
    source = tmp_path / "evidence-links.json"
    source.write_text(json.dumps(_real_links_document()) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    resolved = site_evidence_links(source, download, "vra-unitree-g1-hallway-", "stock", out)
    links = json.loads(resolved.read_text(encoding="utf-8"))["links"]
    mcaps = [(link["label"], link["path"]) for link in links if link["kind"] == "mcap"]
    assert mcaps == [
        ("MCAP trial-01", "evidence/mcap/mcap/trial-01.mcap"),
        ("MCAP trial-02", "evidence/mcap/mcap/trial-02.mcap"),
    ]


def test_a_link_with_no_downloaded_file_is_left_for_the_reporter_to_drop(tmp_path):
    download = tmp_path / "downloaded"
    download.mkdir()
    document = _real_links_document()
    document["links"].append({"label": "notes", "path": "evidence/notes.txt", "kind": "note"})
    source = tmp_path / "evidence-links.json"
    source.write_text(json.dumps(document) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    resolved = site_evidence_links(source, download, "vra-unitree-g1-hallway-", "stock", out)
    assert json.loads(resolved.read_text(encoding="utf-8")) == document


def test_a_failing_video_is_matched_by_trial_and_status_not_by_name_order(tmp_path):
    download = tmp_path / "downloaded"
    _downloaded_media(download)
    other = download / "video" / "vra-unitree-g1-hallway-video-stock-seed-2-pass"
    other.mkdir(parents=True)
    (other / "trial-02-pass.mp4").write_bytes(b"mp4")
    source = tmp_path / "evidence-links.json"
    source.write_text(json.dumps(_real_links_document()) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    out.mkdir()
    resolved = site_evidence_links(source, download, "vra-unitree-g1-hallway-", "stock", out)
    video = json.loads(resolved.read_text(encoding="utf-8"))["links"][1]
    assert video["path"] == "evidence/video/trial-01-fail.mp4"


def test_the_reporter_renders_the_site_paths_not_the_artifact_addresses(tmp_path):
    download = tmp_path / "downloaded"
    prefix = "vra-unitree-g1-hallway-"
    _downloaded_media(download, prefix)
    links = download / "links" / f"{prefix}links-stock" / "evidence-links.json"
    links.parent.mkdir(parents=True)
    links.write_text(json.dumps(_real_links_document()) + "\n", encoding="utf-8")
    evidence = download / "evidence" / f"{prefix}evidence-stock" / "manifest.json"
    evidence.parent.mkdir(parents=True)
    evidence.write_text("{}\n", encoding="utf-8")
    bundle_path = download / "verified" / f"{prefix}verified-stock" / "bundle" / "manifest.json"
    bundle_path.parent.mkdir(parents=True)
    bundle_path.write_text(json.dumps({"assessment": {"runs": [{}]}}) + "\n", encoding="utf-8")
    _verdict(download / "reports" / f"{prefix}capability-report-stock")
    seen = {}

    def render(image, manifest, report_dir, links):
        del image, manifest
        seen["links"] = json.loads(Path(links).read_text(encoding="utf-8"))
        _verdict(report_dir)

    run_downloaded(
        {
            "definitions": [
                {
                    "execution": "capability-verifier",
                    "id": "hallway",
                    "path": "hallway.toml",
                    "artifactPrefix": prefix,
                    "configurations": ["stock"],
                    "provenance": _records(),
                }
            ],
        },
        download,
        tmp_path / "out",
        render=render,
    )
    paths = [link.get("path") for link in seen["links"]["links"]]
    assert paths == ["evidence/mcap/mcap/trial-01.mcap", "evidence/video/trial-01-fail.mp4"]
    assert seen["links"]["run"] == RUN_URL


def _one_configuration(download: Path, prefix: str = "vra-unitree-g1-hallway-") -> Path:
    """A verified bundle, its capability report and media, as the trial uploads them."""
    _downloaded_media(download, prefix)
    links = download / "links" / f"{prefix}links-stock" / "evidence-links.json"
    links.parent.mkdir(parents=True)
    links.write_text(json.dumps(_real_links_document()) + "\n", encoding="utf-8")
    bundle = download / "verified" / f"{prefix}verified-stock" / "bundle" / "manifest.json"
    bundle.parent.mkdir(parents=True)
    bundle.write_text(
        json.dumps({"results": [{"id": "stock-seed-01", "evaluator_results": [{}]}]}) + "\n",
        encoding="utf-8",
    )
    _verdict(download / "reports" / f"{prefix}capability-report-stock")
    return bundle


def _plan(prefix: str = "vra-unitree-g1-hallway-") -> dict:
    return {
        "definitions": [
            {
                "execution": "capability-verifier",
                "id": "hallway",
                "path": "hallway.toml",
                "artifactPrefix": prefix,
                "configurations": ["stock"],
                "provenance": _records(),
            }
        ]
    }


def test_the_bundle_the_trial_wrote_is_rendered_unchanged_with_no_verifier_loaded(tmp_path):
    # The trial runs every declared line and its bundle holds every result, so this step must
    # not import capability-verifier, run a line, or add a result: it only renders.
    download = tmp_path / "downloaded"
    bundle = _one_configuration(download)
    before = bundle.read_bytes()
    script = f"""
import json, sys
sys.path.insert(0, {str(ROOT / "src")!r})
import site_media
seen = []
def render(image, manifest, report_dir, links):
    seen.append(str(manifest))
    for name in ("report.json", "report.md", "report.html", "report.txt"):
        (report_dir / name).write_text("rendered\\n", encoding="utf-8")
count = site_media.run_downloaded(json.loads(sys.argv[1]), __import__("pathlib").Path(sys.argv[2]),
    __import__("pathlib").Path(sys.argv[3]), render=render)
print(json.dumps({{"count": count, "seen": seen,
    "verifier": any(name.startswith("capability_verifier") for name in sys.modules)}}))
"""
    completed = subprocess.run(
        [sys.executable, "-I", "-c", script, json.dumps(_plan()), str(download), str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    result = json.loads(completed.stdout.strip().splitlines()[-1])
    assert result == {"count": 1, "seen": [str(bundle)], "verifier": False}
    assert bundle.read_bytes() == before
    sums = download / "reports" / "vra-unitree-g1-hallway-capability-report-stock" / "SHA256SUMS"
    assert sorted(line.split("  ")[1] for line in sums.read_text().splitlines()) == [
        "report.html",
        "report.json",
        "report.md",
        "report.txt",
    ]


def test_a_missing_verified_bundle_fails_the_step(tmp_path, monkeypatch, capsys):
    download = tmp_path / "downloaded"
    bundle = _one_configuration(download)
    bundle.unlink()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(_plan()) + "\n", encoding="utf-8")
    monkeypatch.setenv("INPUT_PLAN_PATH", str(plan))
    monkeypatch.setenv("INPUT_DOWNLOAD_ROOT", str(download))
    assert main() == 1
    assert "verified bundle or capability report for stock is missing" in capsys.readouterr().err


def test_a_plan_with_no_verifier_definition_renders_nothing(tmp_path):
    def render(*args):
        raise AssertionError("nothing to render")

    assert (
        run_downloaded({"definitions": [{"execution": "fixture"}]}, tmp_path, tmp_path, render) == 0
    )
