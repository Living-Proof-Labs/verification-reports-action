# SPDX-License-Identifier: Apache-2.0
"""Rivet's call on #86: the #74 viewer hooks around `site` publish what main published.

`tools/viewer_parity.py` drives `src/site_action.py` three times into one history from the
real G1 run 46122371783 (its Health advisory and recording) and the Health v1.4.0 viewer
release asset. `before/` holds main d135c2d's lists (its in-process renderer and #74 hooks,
reporter v3.19.0). The third publication is 65 days later, so evidence expiry rewrites the
first two runs' pages and their viewers are composed again.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/viewer-parity"
CASES = ("plain", "viewer", "viewer-history-only")
RUNS = "unitree-g1/stock-mujoco-hallway/runs"


def _names(case: str) -> set[str]:
    text = (FIXTURE / "before" / f"{case}.SHA256SUMS").read_text(encoding="utf-8")
    return {line.split("  ", 1)[1] for line in text.splitlines()}


@pytest.fixture(scope="module")
def built(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("viewer-parity")
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools/viewer_parity.py"),
            str(out),
            "--run",
            str(FIXTURE / "run"),
            "--viewer",
            str(FIXTURE / "livingproof-health-viewer.html"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return out


@pytest.mark.parametrize("case", CASES)
def test_three_publications_are_byte_identical_to_main(built, case):
    expected = (FIXTURE / "before" / f"{case}.SHA256SUMS").read_text(encoding="utf-8")
    assert (built / f"{case}.SHA256SUMS").read_text(encoding="utf-8") == expected


def test_the_cases_cover_fresh_viewers_restored_viewers_and_expiry():
    plain, viewer, history_only = (_names(case) for case in CASES)
    assert not any("trusted-viewer/" in name for name in plain)
    for run in ("1001", "1002", "1003"):
        assert f"{RUNS}/{run}/trusted-viewer/viewer.html" in viewer
    # Fresh selection off for the third run; the approved history keeps its viewers.
    assert f"{RUNS}/1003/trusted-viewer/viewer.html" not in history_only
    assert f"{RUNS}/1001/trusted-viewer/viewer.html" in history_only
    # Evidence of the first two runs expired, so site rewrote their pages.
    for names in (plain, viewer, history_only):
        assert not any(n.startswith(f"{RUNS}/1001/evidence/video/") for n in names)
        assert any(n.startswith(f"{RUNS}/1003/evidence/video/") for n in names)


def test_the_viewer_fixture_is_the_pinned_health_release_asset():
    pin = json.loads((ROOT / "config/viewers/evaluators.json").read_text())[0]
    asset = (FIXTURE / "livingproof-health-viewer.html").read_bytes()
    assert hashlib.sha256(asset).hexdigest() == pin["viewer_sha256"]
    assert pin["viewer_asset"] == "livingproof-health-viewer.html"
