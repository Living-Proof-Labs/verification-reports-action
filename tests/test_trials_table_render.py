# SPDX-License-Identifier: Apache-2.0
"""The image's Reporter stacks the failed-trials table and names trial videos (va#82)."""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

from livingproof_capability_report.core import render

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "tests/fixtures/integrity-only/report.json"


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.videos: list[dict[str, str]] = []
        self.ids: dict[str, str] = {}
        self.failed_cells: list[dict[str, str]] = []
        self._failed = False
        self._open: list[tuple[str, str | None]] = []

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        attrs = dict(attrs)
        if tag == "table" and "failed" in (attrs.get("class") or "").split():
            self._failed = True
        if tag == "td" and self._failed:
            self.failed_cells.append(attrs)
        if tag == "video":
            self.videos.append(attrs)
        ident = attrs.get("id")
        if ident:
            self.ids.setdefault(ident, "")
        self._open.append((tag, ident))

    def handle_endtag(self, tag):  # noqa: ANN001
        if tag == "table":
            self._failed = False
        if self._open and self._open[-1][0] == tag:
            self._open.pop()

    def handle_data(self, data):  # noqa: ANN001
        for _tag, ident in self._open:
            if ident is not None:
                self.ids[ident] += data


def test_the_rendered_run_page_stacks_the_failed_trials_table_and_names_trial_videos():
    html = render(json.loads(REPORT.read_text(encoding="utf-8")), "html")
    # Narrow screens: each failed-trials cell is labelled so the CSS can stack the row.
    assert re.search(r"@media \(max-width: 700px\)", html)
    assert "table.failed td::before" in html
    assert "content: attr(data-label)" in html
    parsed = _Page()
    parsed.feed(html)
    assert parsed.failed_cells, "the rendered page has no failed-trials table"
    for cell in parsed.failed_cells:
        assert cell.get("data-label"), f"failed-trials cell has no data-label: {cell}"
    assert parsed.videos, "the rendered page has no trial video"
    for video in parsed.videos:
        target = video.get("aria-labelledby")
        assert target, f"trial video {video.get('src')} has no accessible name"
        assert parsed.ids.get(target, "").strip(), f"{target} names an empty caption"
