# SPDX-License-Identifier: Apache-2.0
"""Write a caller's declaration lines plus this repository's own descriptors at a commit.

    python tools/declare_own_evaluators.py <caller list> <own list> <repository> <commit> <out>

The caller list is a YAML list of declaration lines (evaluators.yml). The own list
names descriptor paths in this repository, one per line. Each becomes
``<repository>@<commit>/<path>`` after the caller lines. The commit must be a full
40-character commit, and each path must be a descriptor file in this checkout.
Nothing in this tool names an evaluator.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{40}$")
REPOSITORY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+$")
PATH = re.compile(r"^[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*\.json$")


def _items(text: str) -> list[str]:
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def declare(caller: Path, own: Path, repository: str, commit: str, root: Path) -> list[str]:
    if not REPOSITORY.match(repository):
        raise ValueError(f"repository {repository!r} is not owner/name")
    if not SHA.match(commit):
        raise ValueError(f"commit {commit!r} is not a 40-character commit")
    lines = []
    for item in _items(caller.read_text(encoding="utf-8")):
        if not item.startswith("- "):
            raise ValueError(f"{caller}: expected '- <line>', found {item!r}")
        lines.append(item)
    for path in _items(own.read_text(encoding="utf-8")):
        if not PATH.match(path) or ".." in path.split("/"):
            raise ValueError(f"{own}: {path!r} is not a relative descriptor path")
        if not (root / path).is_file():
            raise ValueError(f"{own}: {path} is not a file in this checkout")
        lines.append(f"- {repository}@{commit}/{path}")
    return lines


def main(argv: list[str]) -> int:
    if len(argv) != 5:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    caller, own, repository, commit, out = argv
    try:
        lines = declare(Path(caller), Path(own), repository, commit, Path.cwd())
    except (OSError, ValueError) as error:
        print(f"declare_own_evaluators: {error}", file=sys.stderr)
        return 1
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
