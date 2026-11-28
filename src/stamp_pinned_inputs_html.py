# SPDX-License-Identifier: Apache-2.0
"""Place the reporter's Pinned inputs section into an existing report.html.

The phrases and markup come from ``livingproof_capability_report.pinned_inputs.section``,
the same function ``render --format html --pinned-inputs`` uses. This script only
places that block so already-rendered reports and fixtures do not have to be
re-rendered (many have no ``source_bundle``, and a stored digest may not match).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from livingproof_capability_report.pinned_inputs import section

_SECTION = re.compile(r'<section id="pinned-inputs">[\s\S]*?</section>\n?')


def stamp(html: str, inputs) -> str:
    """The page with the reporter's section, or with that section removed when empty."""
    block = section(inputs)
    if _SECTION.search(html):
        return _SECTION.sub(block, html, count=1)
    if not block:
        return html
    if "</body>" in html:
        return html.replace("</body>", f"{block}</body>", 1)
    if html.endswith("\n"):
        return html + block
    return f"{html}\n{block}"


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 2:
        print("usage: stamp_pinned_inputs_html.py REPORT.html PINS.json", file=sys.stderr)
        return 2
    html_path = Path(args[0])
    inputs = json.loads(Path(args[1]).read_text(encoding="utf-8"))
    html_path.write_text(stamp(html_path.read_text(encoding="utf-8"), inputs), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
