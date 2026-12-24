#!/usr/bin/env python3
"""Test installer rollback without network, real user files, or system install."""
import io
import os
import shutil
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


def verify(installer, host, machine, target, downloader):
    previous = b"prior executable bytes\n"
    profile = b"# unchanged profile\n"
    good = b'#!/bin/sh\ntest "$1" = --version || exit 2\necho "dm 0.0.0-test"\n'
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
if [ "$TEST_DOWNLOAD" = fail ]; then
    printf 'partial response' > "$4"
    echo 'fixture HTTP 404' >&2
    exit 22
fi
cp "$TEST_ARCHIVE" "$4"
""",
        }
        # The PATH contains only local commands and the selected fake
        # downloader. No fallback can reach a real network downloader.
        if downloader == "wget":
            scripts.pop("curl")
            scripts["wget"] = """#!/bin/sh
set -eu
test "$#" = 3 && test "$1" = -qO
test "$3" = "https://github.com/Nopass0/dev_manager/releases/latest/download/dm-$TEST_TARGET.tar.gz"
echo fetched >> "$TEST_LOG"
if [ "$TEST_DOWNLOAD" = fail ]; then
    printf 'partial response' > "$2"
    echo 'fixture HTTP 404' >&2
    exit 8
fi
cp "$TEST_ARCHIVE" "$2"
"""
        for tool in ("mkdir", "mktemp", "tar", "gzip", "chmod", "mv", "grep", "rm", "cp"):
            target_path = shutil.which(tool)
            assert target_path, tool
            (fake / tool).symlink_to(target_path)
        for name, content in scripts.items():
            executable = fake / name
            executable.write_text(content, encoding="ascii")
            executable.chmod(0o755)
        for variant, member, payload, existing in [
            ("download-404-existing", "dm", good, True),
            ("download-404-fresh", "dm", good, False),
            ("bad-over-existing", "dm", bad, True),
            ("bad-fresh", "dm", bad, False),
            ("missing-dm", "wrong-name", good, True),
            ("empty-over-existing", "dm", b"", True),
            ("empty-fresh", "dm", b"", False),
            ("no-version-output", "dm", b"#!/bin/sh\nexit 0\n", True),
            ("wrong-version-output", "dm", b"#!/bin/sh\necho unrelated\n", True),
            ("corrupt-archive", "dm", good, True),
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
            if variant == "corrupt-archive":
                archive.write_bytes(b"truncated non-gzip response")
            log = base / "download.log"
            env = {"PATH": str(fake), "HOME": str(home),
                   "TEST_LOG": str(log), "TEST_ARCHIVE": str(archive),
                   "TEST_HOST": host, "TEST_MACHINE": machine, "TEST_TARGET": target,
                   "TEST_DOWNLOAD": "fail" if variant.startswith("download-404") else "success"}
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
                if variant.startswith("download-404"):
                    assert run.returncode == (22 if downloader == "curl" else 8), run
                    assert b"fixture HTTP 404" in run.stderr, run
                    assert (b"Previous installation" in run.stderr
                            or "Предыдущая установка".encode() in run.stderr), run

                if variant.startswith("empty-"):
                    assert (b"dm is empty" in run.stderr or "файл dm пуст".encode() in run.stderr), run
                if variant in ("no-version-output", "wrong-version-output"):
                    assert (b"did not report a dm version" in run.stderr or "не вернул версию".encode() in run.stderr), run
                if variant in ("corrupt-archive", "missing-dm"):
                    assert (b"Could not extract dm" in run.stderr or "Архив dm не распакован".encode() in run.stderr), run
                if variant != "directory-destination":
                    assert b"Installed:" not in run.stdout and "Установлено:".encode() not in run.stdout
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
            for downloader in ("curl", "wget"):
                verify(installer, host, machine, target, downloader)
                print(f"Installer preflight passed: {input_path} ({host} {machine}, {downloader})")
