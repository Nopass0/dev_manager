#!/usr/bin/env python3
"""Verify Lua child byte streams with the exact CLI executable, in a scratch project."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

CHILD = r"""import os, pathlib, sys
assert sys.argv[1:] == ['two words', 'after']
assert pathlib.Path.cwd().samefile(os.environ['DM_BYTES_FIXTURE_CWD'])
sys.stdout.buffer.write(b'header\r\nprefix\x00\xff\x80tail\n')
sys.stdout.buffer.flush()
sys.stderr.buffer.write(b'BINARY_CHILD_STDERR_ONLY\n')
raise SystemExit(37)
"""
LUA = r"""
local process = proc_io.spawn([[PROBE_COMMAND]])
local header = process.read_line()
assert(header == "header", string.format("unexpected probe header: %q", header))
local payload = process.read_all()
assert(type(payload) == "string" and #payload == 14)
assert(payload == "prefix" .. string.char(0, 255, 128) .. "tail\n")
assert(process.read_all() == "")
assert(process.wait() == 37)
log.info("DM_LUA_BINARY_STDOUT_PASS")
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    binary = parser.parse_args().binary.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="dm-lua-bytes-") as directory:
        root = Path(directory).resolve()
        project = root / "проект с пробелом"
        project.mkdir()
        home = root / "home"
        home.mkdir()
        child = project / "probe.py"
        child.write_text(CHILD, encoding="utf-8")
        script = project / "проверка.lua"
        python = Path(sys.executable).absolute()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", python.name):
            raise ValueError("unexpected Python executable name")
        # Keep the executable and script tokens unquoted, matching the
        # archive smoke contract used with Windows cmd /C.
        command = f'{python.name} {child.name} "two words" after'
        script.write_text(LUA.replace("PROBE_COMMAND", command, 1), encoding="utf-8")
        inherited = ("PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP",
                     "LANG", "LC_ALL", "LD_LIBRARY_PATH")
        env = {key: os.environ[key] for key in inherited if key in os.environ}
        env.update(HOME=str(home), USERPROFILE=str(home),
                   DM_BYTES_FIXTURE_CWD=str(project), NO_COLOR="1")
        env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")
        control = subprocess.run([str(python), child.name, "two words", "after"], cwd=project,
                                 env=env, capture_output=True, timeout=15, check=False)
        if (control.returncode != 37 or control.stdout != b"header\r\nprefix\x00\xff\x80tail\n"
                or control.stderr != b"BINARY_CHILD_STDERR_ONLY\n"):
            raise RuntimeError(("reference child failed", control.returncode, control.stdout, control.stderr))
        run = subprocess.run([str(binary), "lua", script.name], cwd=project,
                             env=env, capture_output=True, timeout=15, check=False)
        if (run.returncode != 0 or b"DM_LUA_BINARY_STDOUT_PASS" not in run.stdout
                or b"BINARY_CHILD_STDERR_ONLY" in run.stdout + run.stderr):
            raise RuntimeError((run.returncode, run.stdout, run.stderr))
        print("DM_LUA_BINARY_STDOUT_PASS: 14 exact bytes, EOF, exit 37")


if __name__ == "__main__":
    main()
