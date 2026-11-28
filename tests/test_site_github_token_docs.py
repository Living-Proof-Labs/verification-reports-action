# SPDX-License-Identifier: Apache-2.0
"""#92: the site action's github-token input says what the token is used for, once, in both places."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAYS = "api.github.com"


def _input_description():
    text = (ROOT / "site/action.yml").read_text(encoding="utf-8")
    block = re.search(r"^  github-token:\n((?:    .*\n)+)", text, re.M).group(1)
    return " ".join(re.search(r"description:\s*(.*)", block).group(1).split())


def _docs_description():
    text = (ROOT / "docs/workflow.md").read_text(encoding="utf-8")
    row = re.search(r"^\| `github-token` \| No \| `github\.token` \| (.*) \|$", text, re.M)
    return row.group(1)


def test_the_input_and_the_docs_row_describe_the_same_use():
    assert _input_description() == _docs_description()


def test_the_description_names_the_viewer_release_lookups_and_the_one_host():
    description = _input_description()
    assert "viewer release" in description
    assert SAYS in description
    assert "Pages artifact" in description


def test_the_default_is_the_workflows_read_only_token():
    text = (ROOT / "site/action.yml").read_text(encoding="utf-8")
    block = re.search(r"^  github-token:\n((?:    .*\n)+)", text, re.M).group(1)
    assert "default: ${{ github.token }}" in block
