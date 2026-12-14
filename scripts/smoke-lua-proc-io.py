#!/usr/bin/env python3
"""Run proc_io against a trusted synthetic child using an existing Linux dm binary."""

import argparse
from pathlib import Path
import os
import subprocess
import tempfile
import time

CHILD = """import os, pathlib, sys, time
assert sys.argv[1:] == ['две части']
assert pathlib.Path.cwd() == pathlib.Path(os.environ['DM_FIXTURE_CWD'])
line = sys.stdin.buffer.readline()
assert line == 'ответ по частям\\n'.encode()
print('one line acknowledged', flush=True)
sys.stderr.write('FIXTURE_CHILD_ERROR_STREAM\\n')
assert sys.stdin.buffer.read() == b''
pathlib.Path('child-fixed.txt').write_bytes(line)
raise SystemExit(17)
"""
LUA = """
local p = proc_io.spawn([[exec /usr/bin/python3 "./child file.py" "две части"]])
assert(p.write("ответ по частям"))
assert(p.read_line() == "one line acknowledged")
local code = p.wait()
assert(code == 17)
log.info("PROC_IO_INTERACTIVE_CHILD_17")
log.warn("PROC_IO_SCRIPT_WARNING")
"""
SLOW = """import sys, time
print('first', flush=True)
time.sleep(0.3)
print('last', flush=True)
raise SystemExit(0)
"""
LUA_SLOW = r"""
local p = proc_io.spawn([[exec /usr/bin/python3 "./slow child.py"]])
assert(p.read_all() == "first\nlast\n")
assert(p.wait() == 0)
log.info("PROC_IO_READ_ALL_EOF")
"""


def verify(bin_path: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="dm-lua-proc-io-") as temp:
        base = Path(temp).resolve()
        workspace = base / "проект с пробелом"
        home = base / "home"
        workspace.mkdir()
        home.mkdir()
        env = {
            "PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "NO_COLOR": "1",
            "HOME": str(home), "DM_FIXTURE_CWD": str(workspace),
        }
        # Allows a pre-verified, manually extracted host library; does not install it.
        if "LD_LIBRARY_PATH" in os.environ:
            env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
        (workspace / "child file.py").write_text(CHILD, encoding="utf8")
        (workspace / "slow child.py").write_text(SLOW, encoding="utf8")
        (workspace / "fixture one.lua").write_text(LUA, encoding="utf8")
        (workspace / "fixture slow.lua").write_text(LUA_SLOW, encoding="utf8")
        (workspace / "fixture escalate.lua").write_text(LUA + '\nerror("INTENTIONAL_LUA_RAISE")\n', encoding="utf8")

        def run(*args):
            return subprocess.run([bin_path, "lua", *args], cwd=workspace, env=env,
                                  text=True, capture_output=True, timeout=8, check=False)

        dry = run("--dry-run", "fixture one.lua")
        assert dry.returncode == 0 and not (workspace / "child-fixed.txt").exists(), dry
        assert "PROC_IO_INTERACTIVE_CHILD_17" not in dry.stdout

        echo = run("fixture one.lua")
        assert echo.returncode == 0 and "PROC_IO_INTERACTIVE_CHILD_17" in echo.stdout, echo
        assert "PROC_IO_SCRIPT_WARNING" in echo.stderr, echo
        assert "FIXTURE_CHILD_ERROR_STREAM" not in echo.stdout + echo.stderr
        assert (workspace / "child-fixed.txt").read_bytes() == "ответ по частям\n".encode()

        start = time.monotonic()
        slow = run("fixture slow.lua")
        elapsed = time.monotonic() - start
        assert slow.returncode == 0 and "PROC_IO_READ_ALL_EOF" in slow.stdout, slow
        assert elapsed >= 0.25, elapsed  # The child's finite delay precedes EOF.

        explicit = run("fixture escalate.lua")
        assert explicit.returncode == 1 and "INTENTIONAL_LUA_RAISE" in explicit.stderr, explicit
        assert not list(home.iterdir())
        print("DEV0930_PACKAGED_LUA_PROC_IO_EOF_EXIT_PASS", f"{elapsed:.3f}s finite EOF fixture")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="trusted existing Linux dm or CI artifact")
    verify(parser.parse_args().binary.resolve(strict=True))
