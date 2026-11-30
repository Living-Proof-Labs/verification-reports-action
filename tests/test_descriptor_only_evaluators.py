# SPDX-License-Identifier: Apache-2.0
"""Slice 4 of #54: an evaluator is added or removed by its descriptor line alone.

The Action's collect step runs for real: ``executable_lines``, ``apply_configuration``, the
capability-verifier loader pinned in ``test_evaluators_run`` (validation against the contract
schemas, install, run, result checks, placement on the bundle) and the installed
``livingproof-capability-report`` Python package (the dev dependency in ``uv.lock``, currently
3.21.0) rendering the report. That is not the Action's reporter container image (lock pin
v3.17.0); the image is not run here. The ``v3.17.0`` record in ``REPORTER`` is only used to
build an image name for provenance.

What is stood in, because it needs the network or a published package: the loader's descriptor
and schema fetch (served from ``tests/fixtures`` and the pinned verifier checkout), tag
resolution, and the install step. The test evaluator runs for real from
``tests/fixtures/descriptor-only/example_trial_count``. Run Integrity returns the recorded
result for the G1 trial. Health returns the genuine result the published Health v1.3.0 wrote
for the recorded evidence (``tests/fixtures/descriptor-only/health-real``), and refuses when
it is given no media directory, as the published package does.

Each test names the wiring it covers and fails when that wiring is reverted.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from livingproof_capability_report.core import digest, render

import evaluators_run
from evaluators_run import apply_configuration, executable_lines, resolve_caller_evaluators
from test_evaluators_run import verifier_src

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/descriptor-only"
RUN = (
    ROOT / "tests/fixtures/old-runs/published/production/unitree-g1/stock-mujoco-hallway/runs"
    "/45754832566"
)
EVIDENCE = RUN / "evidence" / "manifest.json"
RECORDED = json.loads((RUN / "report.json").read_text(encoding="utf-8"))
COMMIT = "c" * 40
CONTRACT = ("Living-Proof-Labs/livingproof-evaluator", "v1.13.0")
CONTRACT_COMMIT = "109f25cbe83ad0f01f6f773737c10e7fb5092dec"
EXAMPLE_LINE = "Living-Proof-Labs/example-trial-count@v0.1.0/livingproof-evaluator.json"
HEALTH_ID = "livingproof-health"
HEALTH_LINE = "Living-Proof-Labs/livingproof-evaluator-health@v1.4.1/livingproof-evaluator.json"
EXAMPLE_ID = "example-trial-count"
GENUINE_HEALTH_RESULT = FIXTURES / "health-real" / "result.json"
MEDIA = RUN / "evidence" / "mcap"
DESCRIPTORS = {
    "livingproof-evaluator-scenario": "scenario.json",
    "livingproof-evaluator-run": "run.json",
    "livingproof-evaluator-health": "health.json",
    "example-trial-count": "../example_trial_count/livingproof-evaluator.json",
}
REPORTER = [
    {"name": "livingproof-capability-report", "tag": "v3.17.0", "digest": "sha256:" + "ab" * 32}
]


@pytest.fixture(scope="module")
def loader():
    src = verifier_src()
    import capability_verifier.evaluators as module

    return module, src.parent / "tests/fixtures/evaluator-schemas"


def _evaluator_lines() -> list[str]:
    """The Action's own list, read the way a caller's list is, plus Health as a caller's line.

    #116 took Health out of the Action's own smoke list; these tests still use it as a real
    advisory evaluator a caller lists.
    """
    return resolve_caller_evaluators("evaluators.yml", ROOT)["lines"] + [HEALTH_LINE]


def _health(line: str) -> bool:
    return "livingproof-evaluator-health" in line


def _without_health(lines: list[str]) -> list[str]:
    return [line for line in lines if not _health(line)]


def _genuine_health_result() -> dict:
    """The unmodified result Health v1.3.0 wrote for the recorded G1 evidence."""
    return json.loads(GENUINE_HEALTH_RESULT.read_text(encoding="utf-8"))


def _health_details_bytes() -> bytes:
    """Health's health.json for the replay, built from the production run's recorded document."""
    recorded = json.loads((RUN / "health.json").read_text(encoding="utf-8"))
    recorded["evaluator_version"] = "1.3.0"
    document = {"format": "livingproof-evaluator-health/1", "trials": [recorded]}
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return text.encode("utf-8") + b"\n"


def _recorded_integrity() -> dict:
    return RECORDED["source_bundle"]["assessment"]["integrity_results"]["livingproof-run-integrity"]


class Harness:
    """The loader's outside world: fetch, tag resolution and install, plus a call log."""

    def __init__(self, module, schemas: Path):
        self.module = module
        self.schemas = schemas
        self.installs: list[str] = []
        self.executed: list[str] = []

    def fetch(self, url: str) -> bytes:
        if "/schema/" in url:
            path = self.schemas / url.split("/schema/", 1)[1]
            if not path.is_file():
                raise self.module.NotFound(url)
            return path.read_bytes()
        for repo, name in DESCRIPTORS.items():
            if f"/{repo}/" in url:
                return (FIXTURES / "descriptors" / name).read_bytes()
        raise self.module.NotFound(url)

    @staticmethod
    def resolve(repository, tag):
        return CONTRACT_COMMIT if (repository, tag) == CONTRACT else COMMIT

    def run(self, command, **kwargs):
        command = [str(part) for part in command]
        if command[:2] == ["git", "ls-remote"]:
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[:2] == ["uv", "venv"]:
            Path(command[-1]).mkdir(parents=True, exist_ok=True)
            return subprocess.CompletedProcess(command, 0, "", "")
        if command[:3] == ["uv", "pip", "install"]:
            url = command[-1]
            self.installs.append(url)
            repo = url.removeprefix("git+https://github.com/").split("@")[0]
            package = repo.rsplit("/", 1)[1]
            dist = (
                Path(command[4])
                / "lib/python3.12/site-packages"
                / f"{package.replace('-', '_')}-1.0.0.dist-info"
            )
            dist.mkdir(parents=True)
            (dist / "METADATA").write_text(f"Name: {package}\nVersion: 1.0.0\n", encoding="utf-8")
            (dist / "direct_url.json").write_text(
                json.dumps(
                    {"url": f"https://github.com/{repo}.git", "vcs_info": {"commit_id": COMMIT}}
                ),
                encoding="utf-8",
            )
            return subprocess.CompletedProcess(command, 0, "", "")
        # The evaluator command: <work>/<id>/.venv/bin/python -m <module> ...
        assert command[1] == "-m", command
        module, arguments = command[2], command[3:]
        self.executed.append(module)
        if module == "example_trial_count":
            env = dict(os.environ, PYTHONPATH=str(FIXTURES))
            return subprocess.run(
                [sys.executable, "-m", module, *arguments], capture_output=True, text=True, env=env
            )
        if module == "livingproof_evaluator_health":
            self.health_arguments = arguments
            if "--media" not in arguments:  # what Health does: exit 2, nothing written
                return subprocess.CompletedProcess(
                    command, 2, "", "Health was not run: media missing.\n"
                )
            target = Path(arguments[arguments.index("--out") + 1])
            target.write_bytes(GENUINE_HEALTH_RESULT.read_bytes())
            (target.parent / "health.json").write_bytes(_health_details_bytes())
            return subprocess.CompletedProcess(command, 0, "", "")
        target = Path(arguments[arguments.index("--out") + 1])
        if module == "livingproof_evaluator_run":
            document = _recorded_integrity()
        else:
            raise AssertionError(f"unexpected evaluator module {module}")
        target.write_text(json.dumps(document) + "\n", encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, "", "")

    def runner(self, command, **kwargs):
        """Stands in for ``uv run python -m capability_verifier.evaluators run ...``."""
        arguments = command[command.index("capability_verifier.evaluators") + 1 :]
        shim = type("S", (), {"__getattr__": lambda _s, name: getattr(subprocess, name)})()
        shim.run = self.run
        errors = io.StringIO()
        patched = {"fetch_bytes": self.fetch, "resolve_tag": self.resolve, "subprocess": shim}
        saved = {name: getattr(self.module, name) for name in patched}
        for name, value in patched.items():
            setattr(self.module, name, value)
        try:
            with contextlib.redirect_stderr(errors):
                code = self.module.main(arguments)
        finally:
            for name, value in saved.items():
                setattr(self.module, name, value)
        return subprocess.CompletedProcess(command, code, "", errors.getvalue())

    def prepare(self, text: str):
        saved = (self.module.fetch_bytes, self.module.resolve_tag, self.module.subprocess)
        shim = type("S", (), {"__getattr__": lambda _s, name: getattr(subprocess, name)})()
        shim.run = self.run
        self.module.fetch_bytes, self.module.resolve_tag, self.module.subprocess = (
            self.fetch,
            self.resolve,
            shim,
        )
        try:
            return self.module.prepare(text)
        finally:
            self.module.fetch_bytes, self.module.resolve_tag, self.module.subprocess = saved


def _collect(loader, tmp_path: Path, lines: list[str], *, media_dir: Path | None = None):
    """One configuration through the Action's collect step. Returns the bundle and the page."""
    module, schemas = loader
    harness = Harness(module, schemas)
    bundle = copy.deepcopy(RECORDED["source_bundle"])
    bundle["assessment"].pop("integrity_results")  # what the trial jobs leave for the loader
    bundle_path = tmp_path / "bundle" / "manifest.json"
    bundle_path.parent.mkdir(parents=True)
    bundle_path.write_text(json.dumps(bundle) + "\n", encoding="utf-8")
    report_dir = tmp_path / "report"
    report_dir.mkdir()
    shutil_thresholds(report_dir)
    seen = {}

    def render_hook(image, manifest, directory, links):
        del image, links
        loaded = json.loads(Path(manifest).read_text(encoding="utf-8"))
        document = copy.deepcopy(RECORDED)
        document["source_bundle"] = loaded
        document["source_bundle_sha256"] = digest(loaded)
        seen["html"] = render(document, "html")
        (directory / "report.json").write_text(render(document, "json"), encoding="utf-8")
        (directory / "report.html").write_text(seen["html"], encoding="utf-8")
        (directory / "report.md").write_text(render(document, "markdown"), encoding="utf-8")
        (directory / "report.txt").write_text(render(document, "table"), encoding="utf-8")
        seen["summaries"] = document["summaries"]

    failed = apply_configuration(
        lines=lines,
        evidence=EVIDENCE,
        bundle_path=bundle_path,
        report_dir=report_dir,
        out=tmp_path / "out",
        provenance_records=REPORTER,
        media_dir=media_dir,
        runner=harness.runner,
        render=render_hook,
        select=lambda chosen: executable_lines(chosen, prepare=harness.prepare),
    )
    stored = json.loads(bundle_path.read_text(encoding="utf-8"))
    return {
        "failed": failed,
        "bundle": stored,
        "html": seen["html"],
        "summaries": seen["summaries"],
        "harness": harness,
        "report_dir": report_dir,
    }


def shutil_thresholds(report_dir: Path) -> None:
    (report_dir / "thresholds.json").write_bytes((RUN / "thresholds.json").read_bytes())


def _card(html: str, identifier: str) -> str:
    match = re.search(rf"<[^>]*id='evaluator-{re.escape(identifier)}'[^>]*>", html)
    assert match, f"no card for {identifier}"
    return match.group(0)


# --- 1. a new evaluator by descriptor only -----------------------------------------------


def test_a_test_evaluator_is_added_by_its_list_line_and_runs_through_the_loader(loader, tmp_path):
    lines = _without_health(_evaluator_lines()) + [EXAMPLE_LINE]
    run = _collect(loader, tmp_path, lines)
    assert run["failed"] is False
    harness = run["harness"]
    # Installed and run by the loader like any listed evaluator.
    assert (
        "git+https://github.com/Living-Proof-Labs/example-trial-count@" + COMMIT in harness.installs
    )
    assert "example_trial_count" in harness.executed
    placed = run["bundle"]["assessment"]["advisory_results"][EXAMPLE_ID]
    trials = len(json.loads(EVIDENCE.read_text(encoding="utf-8"))["trials"])
    assert f"{trials} trial(s)" in placed["advisory"]["summary"]
    provenance = run["bundle"]["assessment"]["advisory_provenance"][EXAMPLE_ID]
    assert provenance["repo"] == "Living-Proof-Labs/example-trial-count"
    assert provenance["outcome"] == "result"
    assert provenance["package_name"] == "example-trial-count"
    assert "advisory_not_run" not in run["bundle"]["assessment"]


def test_the_new_card_renders_beside_run_integrity_by_the_same_path_as_health(loader, tmp_path):
    lines = _evaluator_lines() + [EXAMPLE_LINE]
    run = _collect(loader, tmp_path, lines, media_dir=MEDIA)
    html = run["html"]
    example, health = _card(html, EXAMPLE_ID), _card(html, HEALTH_ID)
    # The same peer-card markup: only the identity differs.
    shape = lambda tag, name: re.sub(rf"{re.escape(name)}", "ID", tag)  # noqa: E731
    assert shape(example, EXAMPLE_ID) == shape(health, HEALTH_ID), (
        "the test evaluator card must use the same markup path as the Health card"
    )
    assert "evaluator-livingproof-run-integrity" in html
    assert html.count(">Advisory<") >= 2


def test_nothing_in_the_action_names_the_test_evaluator():
    hits = []
    for root in (ROOT / "src", ROOT / "action.yml", ROOT / ".github/workflows", ROOT / "tools"):
        files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
        for path in files:
            text = path.read_text(encoding="utf-8", errors="replace")
            for name in (EXAMPLE_ID, "example_trial_count"):
                if name in text:
                    hits.append(f"{path.relative_to(ROOT)}: {name}")
    assert hits == []


# --- 2. Health removed -------------------------------------------------------------------


def test_with_health_left_out_it_is_not_installed_run_or_shown(loader, tmp_path):
    lines = _without_health(_evaluator_lines())
    assert len(lines) == len(_evaluator_lines()) - 1
    run = _collect(loader, tmp_path, lines)
    harness, bundle = run["harness"], run["bundle"]
    assert not any("health" in url for url in harness.installs)
    assert "livingproof_evaluator_health" not in harness.executed
    assessment = bundle["assessment"]
    assert HEALTH_ID not in json.dumps(assessment)
    assert "advisory_results" not in assessment and "advisory_not_run" not in assessment
    html = run["html"]
    assert HEALTH_ID not in html and "evaluator-livingproof-health" not in html
    assert "health" not in re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S).lower()
    assert ">Advisory<" not in html
    assert not [p for p in run["report_dir"].iterdir() if "health" in p.name.lower()]


def test_with_health_listed_it_is_installed_run_and_shown_as_an_advisory_peer(loader, tmp_path):
    run = _collect(loader, tmp_path, _evaluator_lines(), media_dir=MEDIA)
    assert any("livingproof-evaluator-health" in url for url in run["harness"].installs), (
        "Health must still be installed when it is listed"
    )
    assert "livingproof_evaluator_health" in run["harness"].executed, (
        "Health must still be invoked when it is listed"
    )
    assert HEALTH_ID in run["bundle"]["assessment"]["advisory_results"], (
        "the Health result must be stored when Health is listed"
    )
    assert "evaluator-livingproof-health" in run["html"], (
        "the Health card must be rendered when Health is listed"
    )


# --- 3. replay unchanged -----------------------------------------------------------------


def _replay_view(run: dict) -> dict:
    bundle = run["bundle"]
    return {
        "grades": [s["grade"] for s in run["summaries"]],
        "runs": bundle["assessment"]["runs"],
        "decisions": bundle["assessment"]["decisions"],
        "integrity": bundle["assessment"]["integrity_results"],
        "results": bundle["results"],  # Scenario evaluator results and the source evidence
    }


def test_the_replayed_trial_is_the_same_with_and_without_health(loader, tmp_path):
    with_health = _collect(loader, tmp_path / "with", _evaluator_lines(), media_dir=MEDIA)
    without = _collect(
        loader, tmp_path / "without", _without_health(_evaluator_lines()), media_dir=MEDIA
    )
    assert _replay_view(with_health) == _replay_view(without)
    assert _replay_view(without)["grades"] == ["FAIL"]
    scenario = _replay_view(without)["results"][0]["evaluator_results"]
    assert [item["evaluator"]["id"] for item in scenario] == ["livingproof-scenario"]


def test_the_replay_matches_the_recorded_run(loader, tmp_path):
    run = _collect(loader, tmp_path, _evaluator_lines() + [EXAMPLE_LINE], media_dir=MEDIA)
    recorded = RECORDED["source_bundle"]
    view = _replay_view(run)
    assert view["grades"] == [s["grade"] for s in RECORDED["summaries"]] == ["FAIL"]
    assert view["results"] == recorded["results"]
    assert view["runs"] == recorded["assessment"]["runs"]
    assert view["decisions"] == recorded["assessment"]["decisions"]
    assert view["integrity"] == recorded["assessment"]["integrity_results"]


def test_health_stays_advisory_and_does_not_grade(loader, tmp_path):
    run = _collect(loader, tmp_path, _evaluator_lines(), media_dir=MEDIA)
    assert [s["grade"] for s in run["summaries"]] == ["FAIL"]
    assert (
        run["bundle"]["assessment"]["decisions"]
        == RECORDED["source_bundle"]["assessment"]["decisions"]
    )
    assert re.search(r"<[^>]*id='evaluator-livingproof-health'[^>]*>", run["html"]), (
        "the Health card must be present and still not change the grade"
    )
    assert evaluators_run.TRIAL_KINDS  # Scenario is a trial kind, never rerun by the loader


def test_the_report_is_rendered_by_the_installed_reporter_package_not_the_lock_image():
    """These tests call the installed livingproof-capability-report wheel, not the image pin."""
    import importlib.metadata
    import tomllib

    installed = importlib.metadata.version("livingproof-capability-report")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    dev = pyproject["dependency-groups"]["dev"]
    pinned = next(item for item in dev if item.startswith("livingproof-capability-report=="))
    assert installed == pinned.split("==", 1)[1]
    assert render.__module__.startswith("livingproof_capability_report")
    # The provenance record names the Action's container pin; render does not use it.
    assert REPORTER[0]["tag"] == "v3.17.0"
    assert installed != REPORTER[0]["tag"].lstrip("v")
