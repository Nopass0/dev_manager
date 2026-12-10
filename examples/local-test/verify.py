"""Exercise both dedicated profiles with a compiled Dev Manager binary."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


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
        def dm(*args):
            return subprocess.run(
                [str(binary), *args], cwd=project, env=env,
                capture_output=True, timeout=30,
            )
        good = dm("test", "probe")
        if good.returncode != 0 or b"DM_EXAMPLE_PASS" not in good.stdout:
            raise RuntimeError(f"normal profile failed: {good.stdout!r} {good.stderr!r}")
        bad = dm("--env", "failure", "test", "probe")
        if (bad.returncode == 0
                or b"DM_EXAMPLE_EXPECTED_FAILURE" not in bad.stderr
                or b"DM_EXAMPLE_PASS" in bad.stdout):
            raise RuntimeError(f"failing profile was not preserved: {bad.stdout!r} {bad.stderr!r}")
    print("Verified local-test example: service cwd, failure overlay, stdout/stderr, nonzero status")


if __name__ == "__main__":
    main()
