# SPDX-License-Identifier: Apache-2.0
"""Observe the installed Verifier entry point in a candidate Living Proof runtime.

Run with /opt/livingproof/bin/python -I. This development probe does not import
Verifier, execute its command, or authenticate the wheel, image, or source.
RECORD is local data, not a trust root. A caller must independently authenticate
those inputs and compare these observed file hashes with the verified wheel.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import sys
import sysconfig
from importlib import metadata
from importlib.machinery import PathFinder
from pathlib import Path

DIST = "capability-verifier"
GROUP = "livingproof.capability.commands"
NAME = "verify"
ENTRY = "capability_verifier.plugin:verify"
MODULE_FILE = "capability_verifier/plugin.py"
RUNTIME_PREFIX = Path("/opt/livingproof")
STABLE_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")


def module_origin() -> Path:
    """Resolve the standard path-based import without executing package code."""
    package = PathFinder.find_spec("capability_verifier")
    if package is None or package.submodule_search_locations is None:
        raise ValueError("Verifier package cannot be resolved")
    plugin = PathFinder.find_spec("capability_verifier.plugin", package.submodule_search_locations)
    if plugin is None or plugin.origin is None:
        raise ValueError("Verifier plugin module cannot be resolved")
    return Path(plugin.origin)


def _file_receipt(
    distribution: metadata.Distribution, reflected_path: metadata.PackagePath, purelib: Path
) -> tuple[Path, str]:
    record_hash = reflected_path.hash
    if record_hash is None or record_hash.mode != "sha256" or reflected_path.size is None:
        raise ValueError(f"Verifier RECORD lacks SHA-256 or size for {reflected_path}")
    path = distribution.locate_file(reflected_path)
    if path != purelib / reflected_path or path.resolve(strict=True) != path:
        raise ValueError(f"Verifier RECORD path is outside its expected installation: {path}")
    content = path.read_bytes()
    digest = hashlib.sha256(content)
    encoded = base64.urlsafe_b64encode(digest.digest()).decode("ascii").rstrip("=")
    if encoded != record_hash.value or len(content) != reflected_path.size:
        raise ValueError(f"Verifier installed file does not match RECORD: {reflected_path}")
    return path, f"sha256:{digest.hexdigest()}"


def observe(purelib: Path) -> dict:
    """Report metadata and byte identity; verify no ownership by mere filename."""
    distributions = list(metadata.distributions())
    verifiers = [
        dist
        for dist in distributions
        if re.sub(r"[-_.]+", "-", dist.metadata.get("Name", "").lower()) == DIST
    ]
    if len(verifiers) != 1:
        raise ValueError(f"expected one {DIST} distribution; found {len(verifiers)}")
    verifier = verifiers[0]
    if not STABLE_VERSION.fullmatch(verifier.version or ""):
        raise ValueError("installed Verifier does not have a stable package version")
    selectors = [
        (dist, entry)
        for dist in distributions
        for entry in dist.entry_points
        if (entry.group, entry.name) == (GROUP, NAME)
    ]
    if len(selectors) != 1 or selectors[0][0] is not verifier or selectors[0][1].value != ENTRY:
        raise ValueError("expected one capability verify entry point owned by installed Verifier")

    dist_info = f"capability_verifier-{verifier.version}.dist-info"
    receipts = {}
    for filename in (MODULE_FILE, f"{dist_info}/METADATA", f"{dist_info}/entry_points.txt"):
        matches = [record for record in verifier.files or () if record.as_posix() == filename]
        if len(matches) != 1:
            raise ValueError(f"expected one Verifier RECORD entry for {filename}")
        receipts[filename] = _file_receipt(verifier, matches[0], purelib)
    module_path = receipts[MODULE_FILE][0]
    if module_origin() != module_path:
        raise ValueError("Verifier module resolution is shadowed or outside its distribution")

    return {
        "name": DIST,
        "version": verifier.version,
        "verifyEntry": {
            "group": GROUP,
            "name": NAME,
            "value": ENTRY,
            "owner": DIST,
            "modulePath": str(module_path),
        },
        "installedFiles": {name: sha256 for name, (_, sha256) in receipts.items()},
    }


def main() -> int:
    if not sys.flags.isolated or Path(sys.prefix) != RUNTIME_PREFIX:
        print("Run with /opt/livingproof/bin/python -I", file=sys.stderr)
        return 2
    purelib = Path(sysconfig.get_path("purelib"))
    if not purelib.is_relative_to(RUNTIME_PREFIX):
        print("Runtime package directory is outside /opt/livingproof", file=sys.stderr)
        return 2
    try:
        observation = observe(purelib)
    except (OSError, ValueError) as error:
        print(f"Installed Verifier observation refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(observation, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
