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
if sys.argv[1:]: raise SystemExit(91)
if not pathlib.Path.cwd().samefile(os.environ['DM_BYTES_FIXTURE_CWD']): raise SystemExit(93)
sys.stdout.buffer.write(b'header\r\nprefix\x00\xff\x80tail\n')
sys.stdout.buffer.flush()
sys.stderr.buffer.write(b'BINARY_CHILD_STDERR_ONLY\n')
raise SystemExit(37)
"""
LUA = r"""
local process = proc_io.spawn([[PROBE_COMMAND]])
local header = process.read_line()
if header ~= "header" then
  error(string.format("probe header=%q; exit=%d", header, process.wait()))
end
local payload = process.read_all()
assert(type(payload) == "string" and #payload == 14)
assert(payload == "prefix" .. string.char(0, 255, 128) .. "tail\n")
assert(process.read_all() == "")
assert(process.wait() == 37)
log.info("DM_LUA_BINARY_STDOUT_PASS")
"""

EARLY_EOF_CHILD = r"""import os, pathlib, sys, time
assert pathlib.Path.cwd().samefile(os.environ['DM_BYTES_FIXTURE_CWD'])
os.write(1, b'header\r\n\x00\xff\x80\n')
os.close(1)

# Exit only after Lua proves that read_all returned, or fail after a deadline.
deadline = time.monotonic() + 6
while not pathlib.Path('after-eof.signal').is_file():
    if time.monotonic() >= deadline:
        raise SystemExit(96)
    time.sleep(0.025)
os.write(2, b'EARLY_EOF_CHILD_STDERR_ONLY\n')
raise SystemExit(42)
"""
EARLY_EOF_LUA = r"""
local p = proc_io.spawn([[exec PROBE_COMMAND]])
assert(p.read_line() == "header")
assert(p.read_all() == string.char(0, 255, 128, 10))
assert(p.read_all() == "")
local gate = assert(io.open("after-eof.signal", "wb"))
assert(gate:write("ready\n"))
assert(gate:close())
assert(p.wait() == 42)
log.info("DM_LUA_EOF_BEFORE_EXIT_PASS")
"""

PAIR_CHILD = r"""import sys
if sys.argv[1:] == ["empty"]:
    sys.stderr.buffer.write(b'EMPTY_CHILD_STDERR_ONLY\n')
    raise SystemExit(41)
assert sys.argv[1:] == ["binary"]
sys.stdout.buffer.write(bytes([0, 255, 128, 13, 10]))
raise SystemExit(43)
"""
PAIR_LUA = r"""
local empty = proc_io.spawn([[PROBE_COMMAND empty]])
local binary = proc_io.spawn([[PROBE_COMMAND binary]])
assert(empty.read_all() == "" and empty.read_all() == "")
assert(binary.read_all() == string.char(0, 255, 128, 13, 10))
assert(binary.read_all() == "")
assert(binary.wait() == 43)
assert(empty.wait() == 41)
log.info("DM_LUA_TWO_INDEPENDENT_PIPES_PASS")
"""


WAIT_CHILD = r"""import sys
assert sys.stdin.buffer.read() == b'probe\n'
sys.stdout.buffer.write(bytes([0, 255, 128, 13, 10, 65]))
sys.stdout.buffer.flush()
sys.stderr.buffer.write(b'WAIT_CHILD_STDERR_ONLY\n')
raise SystemExit(44)
"""
WAIT_LUA = r"""
local p = proc_io.spawn([[PROBE_COMMAND]])
assert(p.write("probe"))
-- wait closes stdin to let the child finish. This fixture emits only six
-- bytes, so it cannot fill the stdout pipe before the child exits.
assert(p.wait() == 44)
assert(p.read_all() == string.char(0, 255, 128, 13, 10, 65))
assert(p.read_all() == "")
log.info("DM_LUA_WAIT_THEN_READ_BYTES_PASS")
"""

# Exercise more than an ordinary OS pipe buffer; drain before wait.
LARGE_CHILD = r"""import sys
block = bytes(range(256)) * 1024
sys.stdout.buffer.write(b'header\r\n')
sys.stdout.buffer.write(block)
sys.stdout.buffer.flush()
sys.stderr.buffer.write(b'LARGE_CHILD_STDERR_ONLY\n')
raise SystemExit(45)
"""
LARGE_LUA = r"""
local p = proc_io.spawn([[PROBE_COMMAND]])
assert(p.read_line() == "header")
local bytes = {}
for i=0,255 do bytes[#bytes+1] = string.char(i) end
local expected = string.rep(table.concat(bytes), 1024)
local actual = p.read_all()
assert(#actual == 262144 and actual == expected)
assert(p.read_all() == "")
assert(p.wait() == 45)
log.info("DM_LUA_LARGE_BINARY_STDOUT_PASS")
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
        command = f"{python.name} {child.name}"
        script.write_text(LUA.replace("PROBE_COMMAND", command, 1), encoding="utf-8")
        inherited = ("PATH", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC",
                     "PATHEXT", "TEMP", "TMP", "LANG", "LC_ALL", "LD_LIBRARY_PATH")
        env = {key: os.environ[key] for key in inherited if key in os.environ}
        env.update(HOME=str(home), USERPROFILE=str(home),
                   DM_BYTES_FIXTURE_CWD=str(project), NO_COLOR="1")
        env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")
        control = subprocess.run([str(python), child.name], cwd=project,
                                 env=env, capture_output=True, timeout=15, check=False)
        if (control.returncode != 37 or control.stdout != b"header\r\nprefix\x00\xff\x80tail\n"
                or control.stderr != b"BINARY_CHILD_STDERR_ONLY\n"):
            raise RuntimeError(("reference child failed", control.returncode, control.stdout, control.stderr))
        shell_command = (["cmd", "/C", command] if os.name == "nt"
                         else ["sh", "-c", command])
        via_shell = subprocess.run(shell_command, cwd=project, env=env,
                                   capture_output=True, timeout=15, check=False)
        if ((via_shell.returncode, via_shell.stdout, via_shell.stderr)
                != (control.returncode, control.stdout, control.stderr)):
            raise RuntimeError(("shell child failed", via_shell.returncode,
                                via_shell.stdout, via_shell.stderr))
        run = subprocess.run([str(binary), "lua", script.name], cwd=project,
                             env=env, capture_output=True, timeout=15, check=False)
        if (run.returncode != 0 or b"DM_LUA_BINARY_STDOUT_PASS" not in run.stdout
                or b"BINARY_CHILD_STDERR_ONLY" in run.stdout + run.stderr):
            raise RuntimeError((run.returncode, run.stdout, run.stderr))
        print("DM_LUA_BINARY_STDOUT_PASS: 14 exact bytes, EOF, exit 37")
        child.write_text(PAIR_CHILD, encoding="utf-8")
        script.write_text(PAIR_LUA.replace("PROBE_COMMAND", command), encoding="utf-8")
        run = subprocess.run([str(binary), "lua", script.name], cwd=project,
                             env=env, capture_output=True, timeout=15, check=False)
        if (run.returncode != 0 or b"DM_LUA_TWO_INDEPENDENT_PIPES_PASS" not in run.stdout
                or b"EMPTY_CHILD_STDERR_ONLY" in run.stdout + run.stderr):
            raise RuntimeError((run.returncode, run.stdout, run.stderr))
        print("DM_LUA_TWO_INDEPENDENT_PIPES_PASS: empty and binary pipes, EOF, exits 41 and 43")
        child.write_text(WAIT_CHILD, encoding="utf-8")
        script.write_text(WAIT_LUA.replace("PROBE_COMMAND", command, 1), encoding="utf-8")
        run = subprocess.run([str(binary), "lua", script.name], cwd=project,
                             env=env, capture_output=True, timeout=15, check=False)
        if (run.returncode != 0 or b"DM_LUA_WAIT_THEN_READ_BYTES_PASS" not in run.stdout
                or b"WAIT_CHILD_STDERR_ONLY" in run.stdout + run.stderr):
            raise RuntimeError((run.returncode, run.stdout, run.stderr))
        print("DM_LUA_WAIT_THEN_READ_BYTES_PASS: stdin EOF, exit 44, six exact buffered bytes")
        child.write_text(LARGE_CHILD, encoding="utf-8")
        script.write_text(LARGE_LUA.replace("PROBE_COMMAND", command, 1), encoding="utf-8")
        run = subprocess.run([str(binary), "lua", script.name], cwd=project,
                             env=env, capture_output=True, timeout=15, check=False)
        if (run.returncode != 0 or b"DM_LUA_LARGE_BINARY_STDOUT_PASS" not in run.stdout
                or b"LARGE_CHILD_STDERR_ONLY" in run.stdout + run.stderr):
            raise RuntimeError((run.returncode, run.stdout, run.stderr))
        print("DM_LUA_LARGE_BINARY_STDOUT_PASS: 262144 exact bytes, EOF, exit 45")
        if os.name == "posix":
            # Replace the test shell so it cannot keep a second stdout writer.
            child.write_text(EARLY_EOF_CHILD, encoding="utf-8")
            script.write_text(EARLY_EOF_LUA.replace("PROBE_COMMAND", command, 1), encoding="utf-8")
            run = subprocess.run([str(binary), "lua", script.name], cwd=project,
                                 env=env, capture_output=True, timeout=15, check=False)
            if (run.returncode != 0 or b"DM_LUA_EOF_BEFORE_EXIT_PASS" not in run.stdout
                    or b"EARLY_EOF_CHILD_STDERR_ONLY" in run.stdout + run.stderr
                    or (project / "after-eof.signal").read_bytes() != b"ready\n"):
                raise RuntimeError((run.returncode, run.stdout, run.stderr))
            print("DM_LUA_EOF_BEFORE_EXIT_PASS: child only exits after Lua sees stdout EOF")


if __name__ == "__main__":
    main()
