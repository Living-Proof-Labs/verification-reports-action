# SPDX-License-Identifier: Apache-2.0
"""With the real loader and the pinned reporter, the Action adds nothing to the page (#135).

``test_no_integrity_lines`` proves this with a stand-in renderer. This runs the Action's own
``evaluators.yml`` list through the collect step with the pinned reporter, which renders a
Run Integrity result, and checks that every page on disk is byte-identical to the
reporter's own output and that no ``integrity-lines.txt`` is left.
"""

from __future__ import annotations

import copy

from livingproof_capability_report.core import digest, render

import test_descriptor_only_evaluators as base
from test_descriptor_only_evaluators import MEDIA, RECORDED, _collect, _evaluator_lines
from test_evaluators_run import integrity_documents

loader = base.loader  # the module-scoped pytest fixture, reused here

FORMATS = {
    "report.json": "json",
    "report.html": "html",
    "report.md": "markdown",
    "report.txt": "table",
}


def test_real_reporter_pages_are_exactly_what_the_reporter_rendered(loader, tmp_path):
    run = _collect(loader, tmp_path, _evaluator_lines(), media_dir=MEDIA)
    assert run["failed"] is False
    assert integrity_documents(run["bundle"]), "no Run Integrity result to place"

    report_dir = run["report_dir"]
    assert not (report_dir / "integrity-lines.txt").exists()

    # The reporter draws the Run Integrity card from the ordinary evaluator results.
    assert "id='evaluator-livingproof-run-integrity'" in (report_dir / "report.html").read_text(
        encoding="utf-8"
    )

    document = copy.deepcopy(RECORDED)
    document["source_bundle"] = run["bundle"]
    document["source_bundle_sha256"] = digest(run["bundle"])
    for name, fmt in FORMATS.items():
        on_disk = (report_dir / name).read_text(encoding="utf-8")
        assert on_disk == render(document, fmt), f"{name} differs from the reporter's output"
