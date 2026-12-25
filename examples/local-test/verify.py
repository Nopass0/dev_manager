"""Exercise both dedicated profiles with a compiled Dev Manager binary."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dm", type=Path, help="path to a compiled dm or dm.exe")
    binary = parser.parse_args().dm.resolve(strict=True)
    source = Path(__file__).resolve().parent
    env = dict(os.environ)
    env.pop("DM_ENV", None)
    with tempfile.TemporaryDirectory(prefix="dm-example-") as scratch:
        project = Path(scratch) / "local test проект"
        shutil.copytree(source, project)
        def dm(*args, profile=None):
            child_env = env.copy()
            if profile is not None:
                child_env["DM_ENV"] = profile
            return subprocess.run(
                [str(binary), *args], cwd=project, env=child_env,
                capture_output=True, timeout=30,
            )
        fixture = project / "probe" / "fixture.txt"
        for label, contents in (("LF", b"local probe\n"), ("CRLF", b"local probe\r\n")):
            fixture.write_bytes(contents)
            good = dm("test", "probe")
            if good.returncode != 0 or b"DM_EXAMPLE_PASS" not in good.stdout:
                raise RuntimeError(
                    f"{label}: normal profile failed: {good.stdout!r} {good.stderr!r}"
                )
            bad = dm("--env", "failure", "test", "probe")
            if (bad.returncode == 0
                    or b"DM_EXAMPLE_EXPECTED_FAILURE" not in bad.stderr
                    or b"DM_EXAMPLE_PASS" in bad.stdout):
                raise RuntimeError(
                    f"{label}: failing profile was not preserved: {bad.stdout!r} {bad.stderr!r}"
                )

        ambient = dm("test", "probe", profile="failure")
        if (ambient.returncode == 0
                or b"DM_EXAMPLE_EXPECTED_FAILURE" not in ambient.stderr
                or b"DM_EXAMPLE_PASS" in ambient.stdout):
            raise RuntimeError(f"DM_ENV did not select the overlay: {ambient!r}")

        explicit = dm("--env", "success", "test", "probe", profile="failure")
        if (explicit.returncode != 0
                or b"DM_EXAMPLE_PASS" not in explicit.stdout
                or b"DM_EXAMPLE_EXPECTED_FAILURE" in explicit.stderr):
            raise RuntimeError(f"--env did not override DM_ENV: {explicit!r}")

        fixture.write_bytes(b"wrong fixture\n")
        wrong = dm("test", "probe")
        if (wrong.returncode == 0
                or b"fixture did not load from the service directory" not in wrong.stderr
                or b"DM_EXAMPLE_PASS" in wrong.stdout):
            raise RuntimeError(
                f"incorrect fixture accepted: {wrong.stdout!r} {wrong.stderr!r}"
            )
    print("Verified local-test example: LF/CRLF, service cwd, rejected bad fixture, "
          "failure overlay, DM_ENV and CLI precedence, stdout/stderr, nonzero status")
    subprocess.run([sys.executable, "-B", str(source / "verify_lua.py"), str(binary)],
                   cwd=source, check=True, timeout=90)


if __name__ == "__main__":
    main()
