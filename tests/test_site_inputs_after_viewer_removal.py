# SPDX-License-Identifier: Apache-2.0
"""#116: removing the trusted-viewer path leaves no dangling input, path or import.

Every `uses: ./site` step in this repository passes only inputs that site/action.yml still
declares, site/action.yml reads only inputs it declares, and nothing outside tests/ points at
a file or module the removal deleted.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site/action.yml"
REMOVED_PATHS = (
    "docs/trusted-viewers.md",
    "docs/viewer-upgrade-restore-boundary.md",
    "config/viewers",
    "src/trusted_viewer.py",
    "src/viewer_release.py",
    "src/publication_authority.py",
    "tools/viewer_parity.py",
)
REMOVED_REFERENCES = re.compile(
    r"trusted-viewers\.md|viewer-upgrade-restore-boundary|config/viewers"
    r"|\btrusted_viewer\b|\bviewer_release\b|\bpublication_authority\b|\bviewer_parity\b"
)
REMOVED_INPUTS = ("evaluators", "trusted-viewers", "historical-viewers", "publication-approval")


def _declared_inputs() -> set[str]:
    text = SITE.read_text(encoding="utf-8")
    block = text[text.index("\ninputs:\n") : text.index("\noutputs:\n")]
    return set(re.findall(r"^  ([a-z][a-z0-9-]*):\s*$", block, re.M))


def _site_steps():
    for workflow in sorted((ROOT / ".github/workflows").glob("*.y*ml")):
        lines = workflow.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines):
            if not re.match(r"^\s*(?:-\s+)?uses:\s+\./site\s*(?:#.*)?$", line):
                continue
            step_indent = len(line) - len(line.lstrip(" -"))
            keys: list[str] = []
            within = False
            for following in lines[number + 1 :]:
                if not following.strip() or following.lstrip().startswith("#"):
                    continue
                indent = len(following) - len(following.lstrip())
                if following.lstrip().startswith("- ") and indent <= step_indent:
                    break
                if indent < step_indent:
                    break
                if indent == step_indent:
                    within = following.strip() == "with:"
                    continue
                if within and indent > step_indent:
                    match = re.match(r"^\s*([a-z][a-z0-9-]*):", following)
                    if match and indent == step_indent + 2:
                        keys.append(match.group(1))
            yield f"{workflow.relative_to(ROOT)}:{number + 1}", keys


def test_the_removed_inputs_are_not_declared():
    assert not set(REMOVED_INPUTS) & _declared_inputs()


def test_every_site_step_passes_only_declared_inputs():
    declared = _declared_inputs()
    steps = list(_site_steps())
    assert steps, "expected this repository to call ./site"
    undeclared = [f"{where}: {key}" for where, keys in steps for key in keys if key not in declared]
    assert not undeclared, "\n".join(undeclared)


def test_the_site_action_reads_only_inputs_it_declares():
    used = set(re.findall(r"\binputs\.([a-z][a-z0-9-]*)", SITE.read_text(encoding="utf-8")))
    assert used <= _declared_inputs(), sorted(used - _declared_inputs())


def test_the_removed_files_are_gone_and_nothing_outside_tests_points_at_them():
    assert not [p for p in REMOVED_PATHS if (ROOT / p).exists()]
    tracked = subprocess.run(
        ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.splitlines()
    offenders = []
    for name in tracked:
        if name.startswith("tests/"):
            continue
        path = ROOT / name
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), 1):
            if REMOVED_REFERENCES.search(line):
                offenders.append(f"{name}:{number}: {line.strip()}")
    assert not offenders, "\n".join(offenders)
