#!/usr/bin/env python3
"""Verify Lua child byte streams with the exact CLI executable, in a scratch project."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

CHILD = r"""import os, pathlib, sys
assert sys.argv[1:] == ['two words']
assert pathlib.Path.cwd() == pathlib.Path(os.environ['DM_BYTES_FIXTURE_CWD'])
sys.stdout.buffer.write(b'header\r\nprefix\x00\xff\x80tail\n')
sys.stdout.buffer.flush()
sys.stderr.buffer.write(b'BINARY_CHILD_STDERR_ONLY\n')
raise SystemExit(37)
"""
LUA = r"""
local process = proc_io.spawn([[PYTHON "child bytes.py" "two words"]])
assert(process.read_line() == "header")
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
        child = project / "child bytes.py"
        child.write_text(CHILD, encoding="utf-8")
        script = project / "проверка.lua"
        python_command = "python" if os.name == "nt" else "python3"
        script.write_text(LUA.replace("PYTHON", python_command, 1), encoding="utf-8")
        inherited = ("PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP",
                     "LANG", "LC_ALL", "LD_LIBRARY_PATH")
        env = {key: os.environ[key] for key in inherited if key in os.environ}
        env.update(HOME=str(home), USERPROFILE=str(home),
                   DM_BYTES_FIXTURE_CWD=str(project), NO_COLOR="1")
        executable_folder = str(Path(sys.executable).resolve().parent)
        env["PATH"] = executable_folder + os.pathsep + env.get("PATH", "")
        run = subprocess.run([str(binary), "lua", script.name], cwd=project,
                             env=env, capture_output=True, timeout=15, check=False)
        if (run.returncode != 0 or b"DM_LUA_BINARY_STDOUT_PASS" not in run.stdout
                or b"BINARY_CHILD_STDERR_ONLY" in run.stdout + run.stderr):
            raise RuntimeError((run.returncode, run.stdout, run.stderr))
        print("DM_LUA_BINARY_STDOUT_PASS: 14 exact bytes, EOF, exit 37")


if __name__ == "__main__":
    main()
