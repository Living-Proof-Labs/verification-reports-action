# SPDX-License-Identifier: Apache-2.0
"""The install smoke check reads what ran, and fails when the install did not take (#214)."""

import json
import stat
from pathlib import Path

import pytest

import check_install_record

REQUESTED = "5.0.40"
SHIPPED = "5.2.0"
SPEC = f"livingproof-capability-report={REQUESTED}"


def _command(path: Path, version: str) -> None:
    """A Reporter that answers --version and draws a page that names its version."""
    path.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = render ]; then\n'
        '  while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; shift; done\n'
        f"  printf 'page drawn by {version}' > \"$out\"; exit 0\n"
        "fi\n"
        f"echo 'livingproof-capability-report, version {version}'\n",
        encoding="utf-8",
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def box(tmp_path, monkeypatch):
    """Recorded installs, a Reporter on PATH, and a docker whose image ships another version."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _command(bin_dir / "livingproof-capability-report", REQUESTED)
    # The fake docker answers as the image's own Reporter: `docker run ... IMAGE --version`.
    (bin_dir / "docker").write_text(
        "#!/usr/bin/env bash\n"
        f"echo 'livingproof-capability-report, version {SHIPPED}'\n"
        f"echo \"$@\" > '{tmp_path}/docker-args'\n",
        encoding="utf-8",
    )
    (bin_dir / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    reports = tmp_path / "reports"
    for definition in ("fixture-hallway", "fixture-scenario"):
        run = reports / definition / "stock"
        run.mkdir(parents=True)
        record = {
            "install": {
                "installed": [{"name": "livingproof-capability-report", "version": REQUESTED}]
            }
        }
        (run / "run.json").write_text(json.dumps(record), encoding="utf-8")
        (run / "report.json").write_text("{}", encoding="utf-8")
        (run / "report.html").write_text(f"page drawn by {REQUESTED}", encoding="utf-8")
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(
        "# note\nFROM ghcr.io/example/livingproof:9.9.9@sha256:abc\n", encoding="utf-8"
    )
    return reports, dockerfile, bin_dir, tmp_path


def test_passes_when_the_record_and_the_renderer_name_the_request(box):
    reports, dockerfile, _bin, tmp = box
    message = check_install_record.check(reports, SPEC, dockerfile)
    assert REQUESTED in message and SHIPPED in message
    assert (
        "ghcr.io/example/livingproof:9.9.9@sha256:abc --version"
        in (tmp / "docker-args").read_text()
    )


def test_fails_when_a_run_json_has_no_install_record(box):
    reports, dockerfile, *_ = box
    (reports / "fixture-scenario" / "stock" / "run.json").write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit, match="does not record"):
        check_install_record.check(reports, SPEC, dockerfile)


def test_fails_when_the_record_names_another_version(box):
    reports, dockerfile, *_ = box
    with pytest.raises(SystemExit, match="does not record"):
        check_install_record.check(reports, "livingproof-capability-report=5.0.41", dockerfile)


def test_fails_when_the_renderer_is_not_the_requested_version(box):
    reports, dockerfile, bin_dir, _tmp = box
    _command(bin_dir / "livingproof-capability-report", SHIPPED)
    with pytest.raises(SystemExit, match="rendered is"):
        check_install_record.check(reports, SPEC, dockerfile)


def test_fails_when_the_page_was_drawn_by_another_reporter(box):
    reports, dockerfile, *_ = box
    page = reports / "fixture-hallway" / "stock" / "report.html"
    page.write_text(f"page drawn by {SHIPPED}", encoding="utf-8")
    with pytest.raises(SystemExit, match="is not what"):
        check_install_record.check(reports, SPEC, dockerfile)


def test_pins_in_run_json_are_passed_to_the_render(box):
    reports, dockerfile, bin_dir, tmp = box
    for path in reports.glob("*/*/run.json"):
        record = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(
            json.dumps({**record, "inputs": [{"name": "a", "status": "fixture"}]}), encoding="utf-8"
        )
    (bin_dir / "livingproof-capability-report").write_text(
        "#!/usr/bin/env bash\n"
        f"echo \"$@\" >> '{tmp}/render-args'\n"
        'if [ "$1" = render ]; then\n'
        '  while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; shift; done\n'
        f"  printf 'page drawn by {REQUESTED}' > \"$out\"; exit 0\n"
        "fi\n"
        f"echo 'livingproof-capability-report, version {REQUESTED}'\n",
        encoding="utf-8",
    )
    check_install_record.check(reports, SPEC, dockerfile)
    assert "--pinned-inputs" in (tmp / "render-args").read_text()


def test_fails_when_the_image_already_ships_the_requested_version(box):
    reports, dockerfile, bin_dir, _tmp = box
    _command(bin_dir / "docker", REQUESTED)
    with pytest.raises(SystemExit, match="already ships"):
        check_install_record.check(reports, SPEC, dockerfile)


def test_refuses_a_spec_that_is_not_name_equals_version(box):
    reports, dockerfile, *_ = box
    with pytest.raises(SystemExit, match="NAME=VERSION"):
        check_install_record.check(reports, "livingproof-capability-report", dockerfile)


def test_fails_when_there_are_no_runs(tmp_path, box):
    _reports, dockerfile, *_ = box
    with pytest.raises(SystemExit, match="no run.json"):
        check_install_record.check(tmp_path / "empty", SPEC, dockerfile)
