# SPDX-License-Identifier: Apache-2.0

import base64
import hashlib
import stat
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import observe_installed_verifier as probe

PURELIB = Path("/opt/livingproof/lib/python3.12/site-packages")
DIST_INFO = "capability_verifier-4.5.6.dist-info"


def record_row(filename, content):
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
    return f"{filename},sha256={digest},{len(content)}\n"


class VerifierObservationTest(TestCase):
    def setUp(self):
        self.files = {
            probe.PLUGIN: b"def verify(): pass\n",
            f"{DIST_INFO}/METADATA": b"Name: capability-verifier\nVersion: 4.5.6\n",
            f"{DIST_INFO}/entry_points.txt": b"synthetic entry points",
        }
        self.record = f"{DIST_INFO}/RECORD"
        self.files[self.record] = "".join(
            record_row(filename, content) for filename, content in self.files.items()
        ).encode()
        self.candidates = [PURELIB / DIST_INFO]
        self.enterContext(patch.object(Path, "glob", lambda *_: self.candidates))
        self.enterContext(patch.object(Path, "resolve", lambda path, strict=False: path))
        self.enterContext(
            patch.object(Path, "stat", return_value=SimpleNamespace(st_mode=stat.S_IFREG))
        )
        self.enterContext(
            patch.object(
                Path, "read_bytes", lambda path: self.files[str(path.relative_to(PURELIB))]
            )
        )

    def test_reports_only_installed_file_hashes(self):
        observed = probe.observe(PURELIB)
        self.assertEqual(observed["name"], "capability-verifier")
        self.assertEqual(observed["version"], "4.5.6")
        digest = hashlib.sha256(self.files[probe.PLUGIN]).hexdigest()
        self.assertEqual(observed["installedFiles"][probe.PLUGIN], f"sha256:{digest}")
        self.assertEqual(set(observed), {"name", "version", "installedFiles"})

    def test_refuses_missing_distribution(self):
        self.candidates.clear()
        with self.assertRaisesRegex(ValueError, "found 0"):
            probe.observe(PURELIB)

    def test_refuses_duplicate_distribution(self):
        self.candidates.append(PURELIB / "capability_verifier-4.5.7.dist-info")
        with self.assertRaisesRegex(ValueError, "found 2"):
            probe.observe(PURELIB)

    def test_refuses_mismatching_metadata(self):
        self.files[f"{DIST_INFO}/METADATA"] = b"Name: capability-verifier\nVersion: 4.5.7\n"
        with self.assertRaisesRegex(ValueError, "metadata disagrees"):
            probe.observe(PURELIB)

    def test_refuses_rewritten_plugin_bytes(self):
        self.files[probe.PLUGIN] = b"not the installed content"
        with self.assertRaisesRegex(ValueError, "differs from RECORD"):
            probe.observe(PURELIB)

    def test_refuses_duplicate_record_path(self):
        self.files[self.record] += record_row(probe.PLUGIN, self.files[probe.PLUGIN]).encode()
        with self.assertRaisesRegex(ValueError, "expected one Verifier RECORD row"):
            probe.observe(PURELIB)

    def test_refuses_redirected_record_path(self):
        with (
            patch.object(Path, "resolve", return_value=Path("/tmp/checkout/plugin.py")),
            self.assertRaisesRegex(ValueError, "refusing redirected installed path"),
        ):
            probe.observe(PURELIB)

    def test_refuses_special_file(self):
        with (
            patch.object(Path, "stat", return_value=SimpleNamespace(st_mode=stat.S_IFIFO)),
            self.assertRaisesRegex(ValueError, "not a regular file"),
        ):
            probe.observe(PURELIB)

    def test_requires_no_site_even_in_isolated_mode(self):
        with (
            patch.object(probe.sys, "flags", SimpleNamespace(isolated=True, no_site=False)),
            patch.object(probe.sys, "executable", str(probe.RUNTIME_PYTHON)),
            patch.object(probe.sys, "stderr", StringIO()),
            patch.object(probe.sys, "stdout", StringIO()) as out,
        ):
            self.assertEqual(probe.main(), 2)
            self.assertEqual(out.getvalue(), "")
