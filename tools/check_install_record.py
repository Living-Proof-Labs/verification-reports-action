# SPDX-License-Identifier: Apache-2.0
"""Check that a run with the Action's `install` input used what it was asked to install (#214).

    check_install_record.py REPORT_DIR SPEC DOCKERFILE

REPORT_DIR holds the Action's fixture reports. SPEC is the `install` input, one
`NAME=VERSION`. DOCKERFILE is tools/image-reporter/Dockerfile, whose FROM line names the
pinned livingproof image. The check reads behaviour, not a constant:

- every run.json has an `install` field naming the requested version;
- the Reporter that answers on PATH reports that version, and re-rendering each report.json
  with it gives the report.html the Action wrote, so that Reporter drew the page;
- the pinned image's own Reporter reports a different version, so the install changed it.
"""

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPORTER = "livingproof-capability-report"
VERSION_LINE = re.compile(r"\bversion\s+(\S+)")


def reporter_version(command: list[str]) -> str:
    """The version the Reporter command answers to `--version`."""
    done = subprocess.run([*command, "--version"], capture_output=True, text=True, check=True)
    found = VERSION_LINE.search(done.stdout.splitlines()[0] if done.stdout else "")
    if not found:
        raise SystemExit(f"{' '.join(command)} --version printed no version: {done.stdout!r}")
    return found.group(1)


def rendered_page(run_dir: Path) -> bytes:
    """report.html as the PATH Reporter draws it from the stored report.json, as the Action does."""
    inputs = json.loads((run_dir / "run.json").read_text(encoding="utf-8")).get("inputs")
    with tempfile.TemporaryDirectory() as work:
        page = Path(work) / "report.html"
        command = [
            REPORTER,
            "render",
            str(run_dir / "report.json"),
            "--format",
            "html",
            "-o",
            str(page),
        ]
        if inputs:
            pins = Path(work) / "pins.json"
            pins.write_text(json.dumps(inputs), encoding="utf-8")
            command += ["--pinned-inputs", str(pins)]
        subprocess.run(command, capture_output=True, text=True, check=True)
        return page.read_bytes()


def pinned_image(dockerfile: Path) -> str:
    for line in dockerfile.read_text(encoding="utf-8").splitlines():
        found = re.match(r"FROM\s+(\S+)", line)
        if found:
            return found.group(1)
    raise SystemExit(f"{dockerfile} has no FROM line")


def check(report_dir: Path, spec: str, dockerfile: Path) -> str:
    name, separator, requested = spec.strip().partition("=")
    if not separator or not name or not requested:
        raise SystemExit(f"{spec!r} is not NAME=VERSION")
    runs = sorted(report_dir.glob("*/*/run.json"))
    if not runs:
        raise SystemExit(f"{report_dir} holds no run.json")
    for path in runs:
        installed = (
            json.loads(path.read_text(encoding="utf-8")).get("install", {}).get("installed", [])
        )
        if {"name": name, "version": requested} not in installed:
            raise SystemExit(f"{path} does not record {name} {requested} as installed: {installed}")
    rendered_with = reporter_version([REPORTER])
    if rendered_with != requested:
        raise SystemExit(
            f"the Reporter that rendered is {rendered_with}, not the requested {requested}"
        )
    for path in runs:
        if rendered_page(path.parent) != (path.parent / "report.html").read_bytes():
            raise SystemExit(
                f"{path.parent / 'report.html'} is not what the {requested} Reporter draws"
            )
    entrypoint = ["docker", "run", "--rm", "--entrypoint", REPORTER, pinned_image(dockerfile)]
    shipped = reporter_version(entrypoint)
    if shipped == requested:
        raise SystemExit(f"the pinned image already ships {shipped}; the install proves nothing")
    return (
        f"{len(runs)} runs record {name} {requested}; rendered with {rendered_with}; "
        f"the image ships {shipped}"
    )


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    print(check(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])))
