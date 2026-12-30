"""Actual OpenSSL round trips with disposable keys; no production credentials."""

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

import release_update_plan as planner
from test_release_update_plan import PACKAGE, ROOT, TAG, TARGET, asset


def openssl(*args):
    return subprocess.run([shutil.which("openssl"), *map(str, args)], check=True,
                          capture_output=True, timeout=5)


class SignedManifest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dm signature Подпись ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.manifest = self.root / "manifest.json"
        self.signature = self.root / "manifest.sig"
        self.public = self.root / "public.der"
        self.package = self.root / "архив test.zip"
        self.payload = bytes(range(100))
        self.package.write_bytes(self.payload)
        private = self.root / "ephemeral-private.pem"
        self.manifest.write_bytes(json.dumps(dict(
            schema=1, version=TAG[1:],
            packages={TARGET: dict(name=PACKAGE, size=100, sha256=hashlib.sha256(self.payload).hexdigest())},
        )).encode())
        openssl("genpkey", "-algorithm", "Ed25519", "-out", private)
        openssl("pkey", "-in", private, "-pubout", "-outform", "DER", "-out", self.public)
        openssl("pkeyutl", "-sign", "-rawin", "-inkey", private, "-in", self.manifest,
                "-out", self.signature)
        private.unlink()
        self.pin = hashlib.sha256(self.public.read_bytes()).hexdigest()
        self.release = dict(tag_name=TAG, draft=False, prerelease=False, html_url=f"{ROOT}/tag/{TAG}",
                            assets=[asset(planner.MANIFEST, 1), asset(planner.SIGNATURE, 1),
                                    asset(PACKAGE, 100)])
        self.bind(0, self.manifest)
        self.bind(1, self.signature)
        self.bind(2, self.package)

    def bind(self, index, path):
        content = path.read_bytes()
        self.release["assets"][index].update(
            size=len(content), digest="sha256:" + hashlib.sha256(content).hexdigest())

    def plan(self, *, key=None, pin=None, release=None, package=None):
        return planner.plan(self.release if release is None else release, self.manifest,
                            "1.9.99", TARGET,
                            (self.signature, key or self.public, pin or self.pin), package_file=package)

    def test_valid_signature_cli_is_not_install_authorization(self):
        release = self.root / "saved release.json"
        release.write_text(json.dumps(self.release), encoding="utf-8")
        executable = [sys.executable, str(planner.__file__), "--release", str(release),
                      "--manifest", str(self.manifest), "--current", "1.9.99", "--target", TARGET]
        flags = ["--signature", str(self.signature), "--public-key", str(self.public),
                 "--public-key-sha256", self.pin]
        ok = subprocess.run(executable + flags, check=True, capture_output=True, text=True, timeout=8)
        self.assertEqual(json.loads(ok.stdout), {
            "status": "metadata-match-signature-verified", "install_authorized": False})
        bad = subprocess.run(executable + flags[:2], capture_output=True, text=True, timeout=8)
        self.assertEqual(bad.returncode, 2)
        self.assertFalse(bad.stdout)

    def test_verifier_uses_owned_cwd_exact_bytes_and_relative_names(self):
        # Force the actual verifier temp directory beneath the Unicode/space
        # fixture. Resolve a relative executable selection before child cwd.
        executable = Path(shutil.which("openssl")).resolve(strict=True)
        try:
            selected = os.path.relpath(executable, Path.cwd())
        except ValueError:  # Windows drive letters may differ.
            selected = str(executable)
        expected = {"key": self.public.read_bytes(), "body": self.manifest.read_bytes(),
                    "sig": self.signature.read_bytes()}
        observed = []
        real_run = subprocess.run

        def inspect(command, **options):
            self.assertEqual(command, [
                str(executable), "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER",
                "-inkey", "key", "-sigfile", "sig", "-in", "body",
            ])
            root = Path(options["cwd"])
            self.assertEqual(root.parent.resolve(), self.root.resolve())
            self.assertTrue(root.name.startswith("dm-release-proof-"))
            self.assertEqual({p.name for p in root.iterdir()}, set(expected))
            for name, content in expected.items():
                self.assertEqual((root / name).read_bytes(), content)
            self.assertEqual(options, dict(cwd=str(root), stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           check=False, timeout=5))
            observed.append(root)
            # This is the actual OpenSSL verification, not mocked success.
            return real_run(command, **options)

        with mock.patch.object(tempfile, "tempdir", str(self.root)), \
                mock.patch.object(shutil, "which", return_value=selected), \
                mock.patch.object(subprocess, "run", side_effect=inspect):
            self.assertEqual(self.plan(), "metadata-match-signature-verified")
        self.assertEqual(len(observed), 1)
        self.assertFalse(observed[0].exists())
        self.assertEqual(self.public.read_bytes(), expected["key"])
        self.assertEqual(self.manifest.read_bytes(), expected["body"])
        self.assertEqual(self.signature.read_bytes(), expected["sig"])

    def test_package_cli_requires_signature_and_never_authorizes_installation(self):
        release = self.root / "saved release.json"
        release.write_text(json.dumps(self.release), encoding="utf-8")
        command = [sys.executable, str(planner.__file__), "--release", str(release),
                   "--manifest", str(self.manifest), "--current", "1.9.99", "--target", TARGET,
                   "--package", str(self.package)]
        missing = subprocess.run(command, capture_output=True, text=True, timeout=8)
        self.assertEqual(missing.returncode, 2)
        self.assertFalse(missing.stdout)
        flags = ["--signature", str(self.signature), "--public-key", str(self.public),
                 "--public-key-sha256", self.pin]
        good = subprocess.run(command + flags, check=True, capture_output=True, text=True, timeout=8)
        self.assertEqual(json.loads(good.stdout), {
            "status": "signed-manifest-package-bytes-verified", "install_authorized": False})
        self.assertEqual(self.package.read_bytes(), self.payload)

    def test_unselected_release_does_not_read_local_package_or_signature(self):
        missing = self.root / "not selected"
        signature_inputs = (missing, missing, self.pin)
        cases = [
            (self.release, TAG[1:], TARGET, "not-newer"),
            (self.release, "1.9.99", "x86_64-unknown-linux-musl", "unsupported-target"),
            ({**self.release, "draft": True}, "1.9.99", TARGET, "not-a-stable-release"),
        ]
        for release, current, target, expected in cases:
            with self.subTest(expected=expected):
                with mock.patch.object(planner, "read_bounded", side_effect=AssertionError("read manifest")):
                    with mock.patch.object(planner, "verify_package_bytes", side_effect=AssertionError("read package")):
                        self.assertEqual(
                            planner.plan(release, missing, current, target, signature_inputs,
                                         package_file=missing),
                            expected,
                        )
        self.assertFalse(missing.exists())

    def test_package_size_hash_and_type_are_checked(self):
        for payload, message in (
            (b"x" * 100, "package SHA-256"),
            (self.payload[:-1], "package size"),
            (self.payload + b"x", "package size"),
        ):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError, message):
                self.package.write_bytes(payload)
                self.plan(package=self.package)
        with self.assertRaisesRegex(ValueError, "regular file"):
            self.plan(package=self.root)

    def test_all_saved_inputs_require_regular_files_before_byte_reads(self):
        inputs = [
            (lambda: planner.read_json(self.root, planner.METADATA_LIMIT), "release metadata"),
            (lambda: planner.read_bounded(self.root, planner.MANIFEST_LIMIT, self.release["assets"][0]), "manifest"),
            (lambda: planner.plan(self.release, self.manifest, "1.9.99", TARGET,
                                    (self.root, self.public, self.pin)), "signature"),
            (lambda: self.plan(key=self.root), "public key"),
            (lambda: self.plan(package=self.root), "package"),
        ]
        for operation, label in inputs:
            with self.subTest(label=label), mock.patch.object(os, "open", wraps=os.open) as calls:
                with self.assertRaisesRegex(ValueError, label + " must be a regular file"):
                    operation()
                self.assertNotIn(self.root, [call.args[0] for call in calls.call_args_list])

    def test_open_descriptor_type_is_rechecked_and_closed_on_rejection(self):
        # Simulate a changed descriptor type without racing or opening any
        # special file. The actual owned regular fd must still be closed.
        observed = self.root.stat()
        with mock.patch.object(os, "fstat", return_value=observed), \
                mock.patch.object(os, "close", wraps=os.close) as closed:
            with self.assertRaisesRegex(ValueError, "manifest must be a regular file"):
                planner.read_bounded(self.manifest, planner.MANIFEST_LIMIT,
                                     self.release["assets"][0])
            closed.assert_called_once()

    def test_digest_covers_later_chunks(self):
        data = b"a" * (1024 * 1024 * 2) + b"z"
        self.package.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        planner.verify_package_bytes(self.package, len(data), digest)
        self.package.write_bytes(data[:-1] + b"y")
        with self.assertRaisesRegex(ValueError, "package SHA-256"):
            planner.verify_package_bytes(self.package, len(data), digest)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFO requires POSIX")
    def test_fifo_is_not_opened(self):
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        with mock.patch.object(os, "open", wraps=os.open) as calls:
            with self.assertRaisesRegex(ValueError, "regular file"):
                self.plan(package=fifo)
        self.assertNotIn(fifo, [call.args[0] for call in calls.call_args_list])

    def test_fails_signature_before_inspecting_package(self):
        self.manifest.write_bytes(self.manifest.read_bytes() + b"\n")
        self.bind(0, self.manifest)
        with self.assertRaisesRegex(ValueError, "signature verification failed"):
            self.plan(package=self.root / "missing.zip")

    def test_changed_exact_manifest_bytes_fail_even_if_metadata_is_rebound(self):
        self.manifest.write_bytes(self.manifest.read_bytes() + b"\n")
        self.bind(0, self.manifest)
        with self.assertRaisesRegex(ValueError, "signature verification failed"):
            self.plan()

    def test_changed_signature_fails_after_release_digest_is_rebound(self):
        data = self.signature.read_bytes()
        self.signature.write_bytes(bytes([data[0] ^ 1]) + data[1:])
        with self.assertRaisesRegex(ValueError, "does not match release asset"):
            self.plan()
        self.bind(1, self.signature)
        with self.assertRaisesRegex(ValueError, "signature verification failed"):
            self.plan()

    def test_wrong_pin_and_wrong_key_fail_independently(self):
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            self.plan(pin="e" * 64)
        other = self.root / "different.der"
        private = self.root / "different.pem"
        openssl("genpkey", "-algorithm", "ED25519", "-out", private)
        openssl("pkey", "-in", private, "-pubout", "-outform", "DER", "-out", other)
        private.unlink()
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            self.plan(key=other)
        with self.assertRaisesRegex(ValueError, "signature verification failed"):
            self.plan(key=other, pin=hashlib.sha256(other.read_bytes()).hexdigest())

    def test_signature_is_bounded_and_no_backend_is_not_success(self):
        with mock.patch.object(shutil, "which", return_value=None):
            with self.assertRaisesRegex(ValueError, "OpenSSL 3.x is required"):
                self.plan()
        self.signature.write_bytes(self.signature.read_bytes() + b"\0")
        self.bind(1, self.signature)
        with self.assertRaisesRegex(ValueError, "exactly 64"):
            self.plan()

    def test_signature_does_not_accept_wrong_release_metadata(self):
        release = copy.deepcopy(self.release)
        release["assets"][-1]["digest"] = "sha256:" + "1" * 64
        with self.assertRaisesRegex(ValueError, "package metadata does not match"):
            self.plan(release=release)


if __name__ == "__main__":
    unittest.main()
