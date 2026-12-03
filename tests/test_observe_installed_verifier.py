# SPDX-License-Identifier: Apache-2.0

import base64
import hashlib
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import observe_installed_verifier as probe

PURELIB = Path("/opt/livingproof/lib/python3.12/site-packages")
VERSION = "4.5.6"
DIST_INFO = f"capability_verifier-{VERSION}.dist-info"


def record(filename, content):
    entry = metadata.PackagePath(filename)
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
    entry.hash = SimpleNamespace(mode="sha256", value=digest)
    entry.size = len(content)
    return entry


class VerifierObservationTest(TestCase):
    def setUp(self):
        self.plugin = PURELIB / probe.MODULE_FILE
        self.files = {
            self.plugin: b"def verify(): pass\n",
            PURELIB / DIST_INFO / "METADATA": b"synthetic metadata",
            PURELIB / DIST_INFO / "entry_points.txt": b"synthetic entry points",
        }
        self.entry = metadata.EntryPoint(probe.NAME, probe.ENTRY, probe.GROUP)
        self.verifier = SimpleNamespace(
            metadata={"Name": "capability_verifier"},
            version=VERSION,
            files=[
                record(path.relative_to(PURELIB).as_posix(), content)
                for path, content in self.files.items()
            ],
            entry_points=[self.entry],
            locate_file=lambda entry: PURELIB / entry,
        )
        self.distributions = [self.verifier]
        self.enterContext(patch.object(metadata, "distributions", lambda: self.distributions))
        self.enterContext(patch.object(probe, "module_origin", lambda: self.plugin))
        self.enterContext(patch.object(Path, "resolve", lambda path, strict=False: path))
        files = self.files
        self.enterContext(patch.object(Path, "read_bytes", lambda path: files[path]))

    def test_observes_the_named_plugin_and_file_hashes_without_claiming_wheel_provenance(self):
        observed = probe.observe(PURELIB)
        self.assertEqual(observed["name"], "capability-verifier")
        self.assertEqual(observed["version"], "4.5.6")
        self.assertEqual(observed["verifyEntry"]["modulePath"], str(self.plugin))
        digest = hashlib.sha256(self.files[self.plugin]).hexdigest()
        self.assertEqual(observed["installedFiles"][probe.MODULE_FILE], f"sha256:{digest}")
        self.assertNotIn("wheelDigest", observed)
        self.assertNotIn("source", observed)

    def test_refuses_missing_distribution(self):
        self.distributions.clear()
        with self.assertRaisesRegex(ValueError, "found 0"):
            probe.observe(PURELIB)

    def test_refuses_duplicate_distribution(self):
        self.distributions.append(self.verifier)
        with self.assertRaisesRegex(ValueError, "found 2"):
            probe.observe(PURELIB)

    def test_refuses_another_command_provider(self):
        self.distributions.append(
            SimpleNamespace(metadata={"Name": "other"}, entry_points=[self.entry])
        )
        with self.assertRaisesRegex(ValueError, "one capability verify entry"):
            probe.observe(PURELIB)

    def test_refuses_rewritten_plugin_bytes(self):
        self.files[self.plugin] = b"not the installed content"
        with self.assertRaisesRegex(ValueError, "does not match RECORD"):
            probe.observe(PURELIB)

    def test_refuses_duplicate_record_path(self):
        self.verifier.files.append(self.verifier.files[0])
        with self.assertRaisesRegex(ValueError, "expected one Verifier RECORD entry"):
            probe.observe(PURELIB)

    def test_refuses_redirected_record_path(self):
        with (
            patch.object(Path, "resolve", return_value=Path("/tmp/checkout/plugin.py")),
            self.assertRaisesRegex(ValueError, "outside its expected installation"),
        ):
            probe.observe(PURELIB)

    def test_refuses_checkout_shadowing(self):
        self.plugin = Path("/tmp/checkout/src/capability_verifier/plugin.py")
        with self.assertRaisesRegex(ValueError, "shadowed"):
            probe.observe(PURELIB)

    def test_refuses_hashless_entry_point_metadata(self):
        self.verifier.files[2].hash = None
        with self.assertRaisesRegex(ValueError, "lacks SHA-256"):
            probe.observe(PURELIB)
