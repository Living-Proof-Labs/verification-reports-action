# SPDX-License-Identifier: Apache-2.0
"""Run Integrity facts rows through the Action's collect step (va#110).

Evaluator contract v1.12 adds ``descriptor.facts``: rows of state, label and detail. The
pinned capability-verifier loader must accept a result that carries them and store it
unchanged, and the pinned reporter must show those rows as the card's checklist. A
malformed row must be refused by the loader, not placed in the bundle.

These tests reuse the descriptor-only harness: the real pinned loader runs, and the
Run Integrity stand-in returns the recorded G1 result with facts added. They fail when
the verifier pin moves back to a release that rejects facts (v3.3.1), or when the
reporter pin moves back to one that ignores them (v3.24.0).
"""

from __future__ import annotations

import copy
import html as htmllib
import re

import test_descriptor_only_evaluators as harness
from test_descriptor_only_evaluators import _collect, _evaluator_lines, _without_health, loader
from test_evaluators_run import integrity_documents

__all__ = ["loader"]  # the module fixture, re-exported for pytest

RUN_INTEGRITY = "livingproof-run-integrity"

FACTS = [
    {
        "state": "failed",
        "label": "Pins match the lock",
        "detail": "The specs pin hash differs from the lock.",
    },
    {
        "state": "passed",
        "label": "Trial evidence is complete",
        "detail": "Every planned trial has its evidence.",
    },
    {
        "state": "not_checked",
        "label": "Spec files",
        "detail": "The run did not record its spec files.",
    },
    {
        "state": "setting",
        "label": "Longest gap allowed",
        "detail": "0.05 s",
        "default": True,
    },
]


_RECORDED_INTEGRITY = harness._recorded_integrity


def _integrity_with(facts):
    document = copy.deepcopy(_RECORDED_INTEGRITY())
    document["descriptor"]["facts"] = facts
    return document


def _run(loader, monkeypatch, tmp_path, facts):
    monkeypatch.setattr(harness, "_recorded_integrity", lambda: _integrity_with(facts))
    return _collect(loader, tmp_path, _without_health(_evaluator_lines()))


def _checklist(page: str) -> str:
    match = re.search(r"<div class='eval-checklist'>.*?</ul></div>", page, re.S)
    assert match, "the Run Integrity card has no checklist"
    return match.group(0)


def test_a_result_with_facts_is_accepted_and_stored_unchanged(loader, monkeypatch, tmp_path):
    run = _run(loader, monkeypatch, tmp_path, FACTS)
    assert run["failed"] is False
    assessment = run["bundle"]["assessment"]
    (stored,) = integrity_documents(run["bundle"])
    assert stored["evaluator"]["id"] == RUN_INTEGRITY
    assert stored["descriptor"]["facts"] == FACTS
    assert "integrity_not_run" not in assessment


def test_the_facts_rows_render_as_the_checklist_in_the_order_sent(loader, monkeypatch, tmp_path):
    run = _run(loader, monkeypatch, tmp_path, FACTS)
    checklist = _checklist(run["html"])
    states = re.findall(r"<li class='eval-check is-([a-z_-]+)'", checklist)
    assert states == ["failed", "passed", "not-checked", "setting"], states
    text = htmllib.unescape(re.sub(r"<[^>]+>", " ", checklist))
    positions = [text.find(row["label"]) for row in FACTS]
    assert all(p >= 0 for p in positions), (positions, text)
    assert positions == sorted(positions)
    for row in FACTS:
        assert row["detail"] in text


def test_a_malformed_facts_row_is_refused_and_not_placed(loader, monkeypatch, tmp_path):
    bad = [{"state": "pass", "label": "Pins", "detail": "Checked."}]
    run = _run(loader, monkeypatch, tmp_path, bad)
    assessment = run["bundle"]["assessment"]
    assert integrity_documents(run["bundle"]) == []
    not_run = assessment["integrity_not_run"]
    assert not_run["evaluator"] == RUN_INTEGRITY
    assert not_run["job_result"] == "failure"
    assert "evaluator-result schema" in not_run["reason"]
