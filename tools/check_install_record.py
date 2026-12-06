# SPDX-License-Identifier: Apache-2.0
"""Check that a run with the Action's `install` input used what it was asked to install (#214).

    check_install_record.py REPORT_DIR SPEC DOCKERFILE SITE_DIR

REPORT_DIR holds the Action's fixture reports. SPEC is the `install` input, one
`NAME=VERSION`. DOCKERFILE is tools/image-reporter/Dockerfile, whose FROM line names the
pinned livingproof image. SITE_DIR is the reports section that `./site` built from REPORT_DIR
with the same `install`, and runs before this check, so the Reporter on PATH is the one that
`./site` put there. The check reads behaviour, not a constant:

- every run.json has an `install` field naming the requested version;
- the Reporter that answers on PATH reports that version, and re-rendering each report.json
  with it gives the report.html the Action wrote, so that Reporter drew the page;
- the pinned image's own Reporter reports a different version, so the install changed it;
- the site build ran: its marker counts the runs, and each run folder in it holds a run.json
  with the install record the run was built from (the site adds fields of its own). A site
  step that did not get `install` would leave the image's Reporter on PATH, which the version
  check above refuses.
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


def check_site(site_dir: Path, runs: list[Path]) -> None:
    """The built section has every run, each run.json carrying the install record it came from."""
    marker = site_dir / "site.json"
    if not marker.is_file():
        raise SystemExit(f"{marker} is missing: the site was not built")
    if json.loads(marker.read_text(encoding="utf-8")).get("runs") != len(runs):
        raise SystemExit(f"{marker} does not count the {len(runs)} runs")
    for path in runs:
        source = json.loads(path.read_text(encoding="utf-8")).get("install")
        scenario = f"{path.parent.parent.name}-{path.parent.name}"
        built = sorted(site_dir.glob(f"*/{scenario}/runs/*/run.json"))
        if (
            len(built) != 1
            or json.loads(built[0].read_text(encoding="utf-8")).get("install") != source
        ):
            raise SystemExit(f"the site has no run folder carrying the install record of {path}")


def pinned_image(dockerfile: Path) -> str:
    for line in dockerfile.read_text(encoding="utf-8").splitlines():
        found = re.match(r"FROM\s+(\S+)", line)
        if found:
            return found.group(1)
    raise SystemExit(f"{dockerfile} has no FROM line")


def check(report_dir: Path, spec: str, dockerfile: Path, site_dir: Path) -> str:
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
    check_site(site_dir, runs)
    entrypoint = ["docker", "run", "--rm", "--entrypoint", REPORTER, pinned_image(dockerfile)]
    shipped = reporter_version(entrypoint)
    if shipped == requested:
        raise SystemExit(f"the pinned image already ships {shipped}; the install proves nothing")
    return (
        f"{len(runs)} runs record {name} {requested}; rendered with {rendered_with}; "
        f"the site holds them; the image ships {shipped}"
    )


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit(__doc__)
    print(check(Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), Path(sys.argv[4])))
