#!/usr/bin/env python3
"""Test installer rollback without network, real user files, or system install."""
import io
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


def make_archive(path, member, data):
    with tarfile.open(path, "w:gz") as archive:
        file = tarfile.TarInfo(member)
        file.mode, file.size = 0o755, len(data)
        archive.addfile(file, io.BytesIO(data))


def verify(installer, host, machine, target):
    previous = b"prior executable bytes\n"
    profile = b"# unchanged profile\n"
    good = b'#!/bin/sh\ntest "$1" = --version || exit 2\necho dm-test-fixture\n'
    bad = b"#!/bin/sh\nprintf 'missing shared library\\n' >&2\nexit 127\n"
    with tempfile.TemporaryDirectory(prefix="dm-install-tests-") as directory:
        root = Path(directory)
        fake = root / "tools"
        fake.mkdir()
        scripts = {
            "uname": '#!/bin/sh\ncase "$1" in -s) printf "%s\\n" "$TEST_HOST";; -m) printf "%s\\n" "$TEST_MACHINE";; *) exit 1;; esac\n',
            "curl": """#!/bin/sh
set -eu
test "$#" = 4 && test "$1" = -fsSL && test "$3" = -o
test "$2" = "https://github.com/Nopass0/dev_manager/releases/latest/download/dm-$TEST_TARGET.tar.gz"
echo fetched >> "$TEST_LOG"
cp "$TEST_ARCHIVE" "$4"
""",
        }
        for name, content in scripts.items():
            executable = fake / name
            executable.write_text(content, encoding="ascii")
            executable.chmod(0o755)
        for variant, member, payload, existing in [
            ("bad-over-existing", "dm", bad, True),
            ("bad-fresh", "dm", bad, False),
            ("missing-dm", "wrong-name", good, True),
            ("directory-destination", "dm", good, False),
            ("successful", "dm", good, True),
        ]:
            base = root / variant
            home = base / "isolated home"
            destination = home / ".local/bin/dm"
            destination.parent.mkdir(parents=True)
            if existing:
                destination.write_bytes(previous)
            marker = destination / "keep.txt"
            if variant == "directory-destination":
                destination.mkdir()
                marker.write_bytes(previous)
            rc = home / ".profile"
            rc.write_bytes(profile)
            archive = base / "fixture.tar.gz"
            make_archive(archive, member, payload)
            log = base / "download.log"
            env = {"PATH": f"{fake}:/usr/bin:/bin", "HOME": str(home),
                   "TEST_LOG": str(log), "TEST_ARCHIVE": str(archive),
                   "TEST_HOST": host, "TEST_MACHINE": machine, "TEST_TARGET": target}
            run = subprocess.run(["/bin/sh", str(installer)], env=env, cwd=base,
                                 capture_output=True, timeout=10)
            assert log.read_bytes() == b"fetched\n", (variant, run)
            assert not list(destination.parent.glob(".dm-install.*")), (variant, run)
            if variant == "successful":
                assert run.returncode == 0 and destination.read_bytes() == good, run
                assert b"export PATH=" in rc.read_bytes(), run
                first_profile = rc.read_bytes()
                repeated = subprocess.run(["/bin/sh", str(installer)], env=env, cwd=base,
                                          capture_output=True, timeout=10)
                assert repeated.returncode == 0 and destination.read_bytes() == good, repeated
                assert rc.read_bytes() == first_profile, repeated
                assert log.read_bytes() == b"fetched\nfetched\n", repeated
                assert not list(destination.parent.glob(".dm-install.*")), repeated
            else:
                assert run.returncode != 0, (variant, run)
                assert rc.read_bytes() == profile, (variant, run)
                if variant == "directory-destination":
                    assert list(destination.iterdir()) == [marker], (variant, run)
                    assert marker.read_bytes() == previous, (variant, run)
                elif existing:
                    assert destination.read_bytes() == previous, (variant, run)
                else:
                    assert not destination.exists(), (variant, run)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Pass the checked-in and optionally generated installer script paths.")
    for input_path in sys.argv[1:]:
        # Simulate host naming on Linux. Payloads are shell fixtures, not Mach-O.
        installer = Path(input_path).resolve(strict=True)
        for host, machine, target in [
            ("Linux", "x86_64", "x86_64-unknown-linux-musl"),
            ("Linux", "aarch64", "aarch64-unknown-linux-musl"),
            ("Darwin", "x86_64", "x86_64-apple-darwin"),
            ("Darwin", "arm64", "aarch64-apple-darwin"),
        ]:
            verify(installer, host, machine, target)
            print(f"Installer preflight passed: {input_path} ({host} {machine})")
