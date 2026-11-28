# SPDX-License-Identifier: Apache-2.0
"""The Action places the reporter's Pinned inputs section, and nothing else."""

from __future__ import annotations

from livingproof_capability_report.pinned_inputs import section

from stamp_pinned_inputs_html import stamp

FOUR = [
    {"name": "livingproof-capability-report", "status": "verified"},
    {"name": "livingproof-capability-verifier", "status": "not-published"},
    {"name": "livingproof-worlds", "status": "resolved"},
    {"name": "livingproof-sim-mujoco", "status": "fixture"},
]


def test_a_page_gains_the_reporter_section_before_body_end():
    html = "<!DOCTYPE html>\n<html><body><p>walk: overall PASS.</p></body></html>\n"
    out = stamp(html, FOUR)
    block = section(FOUR)
    assert block in out
    assert out == html.replace("</body>", f"{block}</body>")


def test_an_empty_list_does_not_add_a_section():
    html = "<!DOCTYPE html>\n<html><body><p>walk: overall PASS.</p></body></html>\n"
    assert stamp(html, []) == html
    assert "pinned-inputs" not in stamp(html, None)


def test_an_existing_section_is_replaced_or_removed():
    html = (
        '<body>\n<section id="pinned-inputs">\n<h2>Pinned inputs</h2>\n'
        "<p>old</p>\n</section>\n</body>"
    )
    assert stamp(html, FOUR).count('id="pinned-inputs"') == 1
    assert section(FOUR) in stamp(html, FOUR)
    assert "pinned-inputs" not in stamp(html, [])
    assert "<p>old</p>" not in stamp(html, [])
