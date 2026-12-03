# SPDX-License-Identifier: Apache-2.0
"""Read installed Verifier files in an independently authenticated runtime image.

Run /opt/livingproof/bin/python -I -S there, with no site startup. This development
probe reads known files, does not import Verifier or resolve imports, and does not
authenticate the image or the wheel. Correlate its output with the verified wheel
and an independent native execution receipt from the same pinned image.
"""

from __future__ import annotations

import base64
import csv
import hashlib
import json
import re
import stat
import sys
from email.parser import BytesParser
from pathlib import Path

DIST = "capability-verifier"
DISTINFO = "capability_verifier"
PLUGIN = "capability_verifier/plugin.py"
RUNTIME_PREFIX = Path("/opt/livingproof")
RUNTIME_PYTHON = RUNTIME_PREFIX / "bin/python"
STABLE_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")


def _read_file(root: Path, relative: str) -> bytes:
    path = root / relative
    if not path.is_relative_to(root) or path.resolve(strict=True) != path:
        raise ValueError(f"refusing redirected installed path: {relative}")
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"installed path is not a regular file: {relative}")
    return path.read_bytes()


def observe(purelib: Path) -> dict:
    """Return installation-origin byte hashes, not wheel or execution evidence."""
    candidates = sorted(purelib.glob(f"{DISTINFO}-*.dist-info"))
    if len(candidates) != 1:
        raise ValueError(f"expected one {DIST} metadata directory; found {len(candidates)}")
    dist_info = candidates[0].name
    version = dist_info.removeprefix(f"{DISTINFO}-").removesuffix(".dist-info")
    if not STABLE_VERSION.fullmatch(version):
        raise ValueError("installed Verifier does not have a stable package version")
    metadata_file = f"{dist_info}/METADATA"
    metadata = _read_file(purelib, metadata_file)
    headers = BytesParser().parsebytes(metadata, headersonly=True)
    names = headers.get_all("Name") or []
    versions = headers.get_all("Version") or []
    if [re.sub(r"[-_.]+", "-", name.lower()) for name in names] != [DIST] or versions != [version]:
        raise ValueError("installed Verifier metadata disagrees with the distribution directory")

    record = _read_file(purelib, f"{dist_info}/RECORD").decode("utf-8")
    files = (PLUGIN, metadata_file, f"{dist_info}/entry_points.txt")
    by_path: dict[str, list[list[str]]] = {file: [] for file in files}
    for row in csv.reader(record.splitlines(), strict=True):
        if row and row[0] in by_path:
            by_path[row[0]].append(row)

    receipts = {}
    for filename, rows in by_path.items():
        if len(rows) != 1 or len(rows[0]) != 3:
            raise ValueError(f"expected one Verifier RECORD row for {filename}")
        data = metadata if filename == metadata_file else _read_file(purelib, filename)
        digest = hashlib.sha256(data)
        encoded = base64.urlsafe_b64encode(digest.digest()).decode("ascii").rstrip("=")
        if rows[0][1:] != [f"sha256={encoded}", str(len(data))]:
            raise ValueError(f"installed Verifier file differs from RECORD: {filename}")
        receipts[filename] = f"sha256:{digest.hexdigest()}"

    return {"name": DIST, "version": version, "installedFiles": receipts}


def main() -> int:
    if not (sys.flags.isolated and sys.flags.no_site and Path(sys.executable) == RUNTIME_PYTHON):
        print("Use /opt/livingproof/bin/python -I -S in the authenticated image", file=sys.stderr)
        return 2
    major, minor = sys.version_info[:2]
    purelib = RUNTIME_PREFIX / f"lib/python{major}.{minor}/site-packages"
    try:
        observation = observe(purelib)
    except (OSError, ValueError, csv.Error) as error:
        print(f"Installed Verifier observation refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(observation, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
