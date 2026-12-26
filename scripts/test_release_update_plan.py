"""Synthetic fixtures for the maintainer preflight; no network or executable payloads."""

import copy
import hashlib
import io
import json
import subprocess
import sys
import tempfile
import zipfile
import unittest
from pathlib import Path

import release_update_plan as planner

TARGET, PACKAGE = next(iter(planner.TARGETS.items()))
TAG = "v1.10.0"
ROOT = f"https://github.com/{planner.REPOSITORY}/releases"
HASH = "d" * 64


def asset(name, size):
    return dict(name=name, state="uploaded", size=size, digest="sha256:" + HASH,
                browser_download_url=f"{ROOT}/download/{TAG}/{name}")


class Preflight(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="dm fixture Док ")
        self.addCleanup(self.tmp.cleanup)
        self.manifest = Path(self.tmp.name) / "test manifest.json"
        self.manifest.write_text(json.dumps(dict(
            schema=1, version=TAG[1:],
            packages={TARGET: dict(name=PACKAGE, size=100, sha256=HASH)},
        )), encoding="utf-8")
        self.release = dict(
            tag_name=TAG, draft=False, prerelease=False,
            html_url=f"{ROOT}/tag/{TAG}",
            assets=[asset(planner.MANIFEST, self.manifest.stat().st_size),
                    asset(planner.SIGNATURE, 64), asset(PACKAGE, 100)],
        )
        self.bind_manifest()

    def bind_manifest(self):
        raw = self.manifest.read_bytes()
        record = self.release["assets"][0]
        record["size"] = len(raw)
        record["digest"] = "sha256:" + hashlib.sha256(raw).hexdigest()

    def plan(self, release=None, current="1.9.99", target=TARGET):
        return planner.plan(self.release if release is None else release,
                            self.manifest, current, target)

    def test_candidate_does_not_authorize_install(self):
        self.assertEqual(self.plan(), "metadata-match-signature-unverified")
        json_path = self.manifest.with_name("release.json")
        json_path.write_text(json.dumps(self.release), encoding="utf-8")
        result = subprocess.run([
            sys.executable, str(Path(planner.__file__).resolve()), "--release", str(json_path),
            "--manifest", str(self.manifest), "--current", "1.9.99", "--target", TARGET,
        ], capture_output=True, check=True, text=True, timeout=5)
        self.assertEqual(json.loads(result.stdout), {
            "status": "metadata-match-signature-unverified", "install_authorized": False,
        })

    def test_ignores_equal_older_prerelease_draft_and_unknown_target(self):
        for current in ["1.10.0", "1.11.0"]:
            self.assertEqual(self.plan(current=current), "not-newer")
        for flag in ["draft", "prerelease"]:
            self.assertEqual(self.plan(dict(self.release, **{flag: True})), "not-a-stable-release")
        self.assertEqual(self.plan(target="x86_64-unknown-linux-musl"), "unsupported-target")

    def test_strict_stable_version(self):
        for tag in ["vv1.10.0", "v1.10", "v1.010.0", "v1.10.0-rc.1", "v1.10.0+a",
                    "v1.10.0\n", "v1.10.18446744073709551616"]:
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                self.plan(dict(self.release, tag_name=tag, html_url=f"{ROOT}/tag/{tag}"))

    def test_version_order_across_component_boundaries(self):
        maximum = str(2**64 - 1)
        ordered = [
            "0.0.0", "0.0.9", "0.0.10", "0.0." + maximum,
            "0.1.0", "0." + maximum + ".0", "1.0.0", "9.0.0", "10.0.0",
            maximum + ".0.0", maximum + "." + maximum + "." + maximum,
        ]
        parsed = [planner.version(item) for item in ordered]
        self.assertEqual(parsed[0], (0, 0, 0))
        self.assertEqual(parsed[-1], (2**64 - 1,) * 3)
        for first_index, first in enumerate(parsed):
            for second_index, second in enumerate(parsed):
                with self.subTest(first=ordered[first_index], second=ordered[second_index]):
                    self.assertEqual(first < second, first_index < second_index)
                    self.assertEqual(first == second, first_index == second_index)

    def test_missing_release_assets_do_not_fall_back(self):
        for name, status in [(planner.MANIFEST, "missing-manifest"),
                             (planner.SIGNATURE, "missing-signature-asset"),
                             (PACKAGE, "missing-package-asset")]:
            with self.subTest(name=name):
                release = dict(self.release, assets=[a for a in self.release["assets"]
                                                    if a["name"] != name])
                self.assertEqual(self.plan(release), status)

    def test_mismatched_release_assets_and_origin_rejected(self):
        for key, bad in [("state", "new"), ("size", True), ("size", 0),
                         ("size", planner.PACKAGE_LIMIT + 1), ("digest", "sha256:" + "e"*64),
                         ("browser_download_url", "https://example.invalid/a")]:
            release = copy.deepcopy(self.release)
            release["assets"][-1][key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(ValueError):
                self.plan(release)
        with self.assertRaises(ValueError):
            self.plan(dict(self.release, assets=self.release["assets"]+[asset(PACKAGE, 100)]))
        with self.assertRaises(ValueError):
            self.plan(dict(self.release, html_url="https://example.invalid/tag/v1.10.0"))

    def test_manifest_rejects_bad_version_schema_size_name_digest_and_duplicates(self):
        good = self.manifest.read_text(encoding="utf-8")
        for broken in [
            good.replace('"schema": 1', '"schema": true'),
            good.replace('"schema": 1', '"schema": 1, "schema": 1'),
            good.replace(TAG[1:], "1.11.0"),
            good.replace('"size": 100', '"size": 101'),
            good.replace(PACKAGE, "../" + PACKAGE),
            good.replace(HASH, HASH.upper()),
            good.replace(TARGET, "x86_64-unknown-linux-musl"),
            good.replace('"size": 100', '"size": Infinity'),
            " " * (planner.MANIFEST_LIMIT + 1) + good,
        ]:
            with self.subTest(example=broken[:100]), self.assertRaises(ValueError):
                self.manifest.write_text(broken, encoding="utf-8")
                self.bind_manifest()
                self.plan()


    def test_authenticated_zip_inspection_accepts_only_expected_layout(self):
        def snapshot(entries, compression=zipfile.ZIP_STORED):
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w", compression=compression) as archive:
                for name, data in entries:
                    archive.writestr(name, data)
            return output

        for method in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            source = snapshot([("dm.exe", b"synthetic data only")], method)
            original = source.getvalue()
            planner.verify_windows_zip_layout(source)
            self.assertEqual(source.getvalue(), original)
        for entries in ([], [("readme.txt", b"data")], [("folder/dm.exe", b"data")],
                        [("dm.exe", b"data"), ("notes.txt", b"data")]):
            with self.subTest(entries=entries), self.assertRaisesRegex(
                    ValueError, "expected exactly one root dm.exe package entry"):
                planner.verify_windows_zip_layout(snapshot(entries))
        with self.assertRaisesRegex(ValueError, "package executable size"):
            planner.verify_windows_zip_layout(snapshot([("dm.exe", b"")]))
        with self.assertRaisesRegex(ValueError, "invalid package ZIP structure"):
            planner.verify_windows_zip_layout(io.BytesIO(b"not an archive"))

    def test_package_layout_uses_the_authenticated_snapshot(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("dm.exe", b"not executed")
        original = buffer.getvalue()
        package = self.manifest.with_name("fixture.zip")
        package.write_bytes(original)
        expected_digest = hashlib.sha256(original).hexdigest()
        planner.verify_package_bytes(package, len(original), expected_digest, inspect_layout=True)
        self.assertEqual(package.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            planner.verify_package_bytes(package, len(original), "0" * 64, inspect_layout=True)
        with self.assertRaisesRegex(ValueError, "requires a local package"):
            planner.plan(self.release, self.manifest, "1.9.99", TARGET, inspect_layout=True)

    def test_manifest_bytes_must_match_saved_release(self):
        self.manifest.write_bytes(self.manifest.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "does not match release asset"):
            self.plan()


if __name__ == "__main__":
    unittest.main()
