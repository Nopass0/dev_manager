#!/usr/bin/env python3
"""Run proc_io against a trusted synthetic child using an existing Linux dm binary."""

import argparse
from pathlib import Path
import os
import subprocess
import sys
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


BULK_CHILD = r"""import sys
out = sys.stdout.buffer
err = sys.stderr.buffer
out.write("начало 🧊\r\n".encode())
out.flush()
err.write(b"PROC_IO_MUST_NOT_LEAK:" + b"E" * 135009)
err.flush()
out.write(b"O" * 140015 + "\r\nнепустой хвост🙂".encode())
out.flush()
err.write(b":END_PROC_IO_MUST_NOT_LEAK")
err.flush()
raise SystemExit(37)
"""
LUA_BULK = r"""
local p = proc_io.spawn([[exec /usr/bin/python3 "./large child.py"]])
assert(p.read_line() == "начало 🧊")
assert(p.read_all() == string.rep("O", 140015) .. "\r\nнепустой хвост🙂")
assert(p.read_all() == "")
assert(p.wait() == 37)
log.info("PROC_IO_LARGE_STDOUT_PASS")
"""


INTERACTIVE_CHILD = r"""import sys
src, out, err = sys.stdin.buffer, sys.stdout.buffer, sys.stderr.buffer
assert src.readline() == "первый запрос\n".encode()
out.write("  ответ\t \u00a0\r\n\r\n".encode())
out.flush()
err.write(b"PROC_IO_INTERACTIVE_STDERR_ONLY\n")
err.flush()
assert src.readline() == "второй запрос\n".encode()
out.write("  конец без переноса\t \u00a0".encode())
out.flush()
raise SystemExit(23)
"""
LUA_INTERACTIVE = r"""
local p = proc_io.spawn([[exec /usr/bin/python3 "./interactive child.py"]])
assert(p.write("первый запрос"))
assert(p.read_line() == "  ответ")
assert(p.read_line() == "")
assert(p.write("второй запрос"))
assert(p.read_line() == "  конец без переноса")
assert(p.read_line() == "")
assert(p.wait() == 23)
assert(p.write("after wait") == false)
log.info("PROC_IO_EXACT_LINE_BOUNDARIES_PASS")
"""


CLOSED_STDOUT_CHILD = r"""import os, pathlib, sys
os.write(1, "ответ до закрытия\r\n  ".encode())
os.close(1)
reply = sys.stdin.buffer.readline()
if reply != "подтверждение после EOF\n".encode():
    os._exit(4)
pathlib.Path("after stdout EOF.txt").write_bytes(reply)
os._exit(29)
"""
LUA_CLOSED_STDOUT = r"""
local p = proc_io.spawn([[exec /usr/bin/python3 "./closed stdout child.py"]])
assert(p.read_all() == "ответ до закрытия\r\n  ")
assert(p.read_all() == "")
assert(p.write("подтверждение после EOF"))
assert(p.wait() == 29)
log.info("PROC_IO_STDOUT_EOF_BEFORE_PROCESS_EXIT_PASS")
"""


PAIRED_CHILD = r"""import pathlib, sys
source = sys.stdin.buffer
name = sys.argv[1]
assert name in ("left", "right")
first = source.readline()
assert first == (name + " первый\n").encode()
print("ready:" + name, flush=True)
sys.stderr.write("PAIRED_STDERR_ONLY:" + name + "\n")
if name == "right":
    second = source.readline()
    assert second == "right второй\n".encode()
    print("second:right", flush=True)
else:
    second = b""
assert source.read() == b""
pathlib.Path(name + " result.txt").write_bytes(first + second)
sys.stdout.write("tail:" + name + "\n")
raise SystemExit(31 if name == "left" else 32)
"""
LUA_PAIRED = r"""
local left = proc_io.spawn([[exec /usr/bin/python3 "./paired child.py" left]])
local right = proc_io.spawn([[exec /usr/bin/python3 "./paired child.py" right]])
assert(right.write("right первый"))
assert(left.write("left первый"))
assert(left.read_line() == "ready:left")
assert(right.read_line() == "ready:right")
assert(left.wait() == 31)
assert(left.write("not sent") == false)
assert(right.write("right второй"))
assert(right.read_line() == "second:right")
assert(right.wait() == 32)
assert(right.read_all() == "tail:right\n")
assert(left.read_all() == "tail:left\n")
log.info("PROC_IO_PAIRED_HANDLES_PASS")
"""


CLOSE_INPUT_CHILD = r"""import pathlib, sys
payload = sys.stdin.buffer.read()
assert payload == "сначала\nпотом\n".encode()
pathlib.Path("received before eof.txt").write_bytes(payload)
sys.stderr.write("PROC_IO_CLOSE_INPUT_STDERR_ONLY\n")
sys.stdout.buffer.write("получен EOF\n".encode() + b"x" * 150039 + "хвост🙂".encode())
raise SystemExit(41)
"""
LUA_CLOSE_INPUT = r"""
local p = proc_io.spawn([[exec /usr/bin/python3 "./close input child.py"]])
assert(p.write("сначала"))
assert(p.write("потом"))
assert(p.close_stdin() == true)
assert(p.close_stdin() == false)
assert(p.write("should not be sent") == false)
assert(p.read_line() == "получен EOF")
assert(p.read_all() == string.rep("x", 150039) .. "хвост🙂")
assert(p.read_all() == "")
assert(p.wait() == 41)
assert(p.close_stdin() == false)
log.info("PROC_IO_CLOSE_INPUT_BEFORE_DRAIN_PASS")
"""


KILL_CHILD = r"""import os, pathlib, time
print(os.getpid(), flush=True)
time.sleep(4)
pathlib.Path("child survived.txt").write_text("child not killed", encoding="utf8")
"""
LUA_KILL = r"""
local p = proc_io.spawn([[exec /usr/bin/python3 "./child to terminate.py"]])
local pid = tonumber(p.read_line())
assert(pid and pid > 0)
log.info("PROC_IO_TERMINATED_PID=" .. pid)
p.kill()
assert(p.write("ignored after kill") == false)
assert(p.wait() == -1)
assert(p.read_all() == "")
log.info("PROC_IO_KILL_WAIT_PASS")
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
        (workspace / "large child.py").write_text(BULK_CHILD, encoding="utf8")
        (workspace / "fixture bulk.lua").write_text(LUA_BULK, encoding="utf8")
        (workspace / "interactive child.py").write_text(INTERACTIVE_CHILD, encoding="utf8")
        (workspace / "fixture interactive.lua").write_text(LUA_INTERACTIVE, encoding="utf8")
        (workspace / "closed stdout child.py").write_text(CLOSED_STDOUT_CHILD, encoding="utf8")
        (workspace / "fixture closed stdout.lua").write_text(LUA_CLOSED_STDOUT, encoding="utf8")
        (workspace / "paired child.py").write_text(PAIRED_CHILD, encoding="utf8")
        (workspace / "fixture paired.lua").write_text(LUA_PAIRED, encoding="utf8")
        (workspace / "close input child.py").write_text(CLOSE_INPUT_CHILD, encoding="utf8")
        (workspace / "fixture close input.lua").write_text(LUA_CLOSE_INPUT, encoding="utf8")
        (workspace / "child to terminate.py").write_text(KILL_CHILD, encoding="utf8")
        (workspace / "fixture kill.lua").write_text(LUA_KILL, encoding="utf8")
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

        bulk_fixture = workspace / "large child.py"
        original_bulk = bulk_fixture.read_bytes()
        bulk = run("fixture bulk.lua")
        assert bulk.returncode == 0 and "PROC_IO_LARGE_STDOUT_PASS" in bulk.stdout, bulk
        assert "PROC_IO_MUST_NOT_LEAK" not in bulk.stdout + bulk.stderr, bulk
        assert bulk_fixture.read_bytes() == original_bulk
        print("DM_PACKAGED_LUA_LARGE_STDOUT_PASS", "140015 ASCII stdout bytes plus UTF-8, stderr discarded")

        interactive_fixture = workspace / "interactive child.py"
        original_interactive = interactive_fixture.read_bytes()
        interactive = run("fixture interactive.lua")
        assert interactive.returncode == 0 and "PROC_IO_EXACT_LINE_BOUNDARIES_PASS" in interactive.stdout
        assert "PROC_IO_INTERACTIVE_STDERR_ONLY" not in interactive.stdout + interactive.stderr
        assert interactive_fixture.read_bytes() == original_interactive
        print("DM_PACKAGED_LUA_LINE_BOUNDARIES_PASS", "two replies, trailing whitespace, blank line and EOF")

        closed_stdout = run("fixture closed stdout.lua")
        assert closed_stdout.returncode == 0, closed_stdout
        assert "PROC_IO_STDOUT_EOF_BEFORE_PROCESS_EXIT_PASS" in closed_stdout.stdout
        assert (workspace / "after stdout EOF.txt").read_bytes() == "подтверждение после EOF\n".encode()
        print("DM_PACKAGED_LUA_STDOUT_EOF_BEFORE_EXIT_PASS", "child still accepts input after closing stdout")

        paired = run("fixture paired.lua")
        assert paired.returncode == 0 and "PROC_IO_PAIRED_HANDLES_PASS" in paired.stdout, paired
        assert "PAIRED_STDERR_ONLY" not in paired.stdout + paired.stderr, paired
        assert (workspace / "left result.txt").read_bytes() == "left первый\n".encode()
        assert (workspace / "right result.txt").read_bytes() == "right первый\nright второй\n".encode()
        print("DM_PACKAGED_LUA_PAIRED_HANDLES_PASS", "distinct exit codes and stdout; sibling stayed writable")

        closed_input = run("fixture close input.lua")
        assert closed_input.returncode == 0 and "PROC_IO_CLOSE_INPUT_BEFORE_DRAIN_PASS" in closed_input.stdout, closed_input
        assert "PROC_IO_CLOSE_INPUT_STDERR_ONLY" not in closed_input.stdout + closed_input.stderr
        assert (workspace / "received before eof.txt").read_bytes() == "сначала\nпотом\n".encode()
        print("DM_PACKAGED_LUA_CLOSE_INPUT_BEFORE_DRAIN_PASS", "exact EOF input; 150039 stdout bytes plus UTF-8; child exit 41")

        if sys.platform == "linux" and Path("/proc/self/stat").is_file():
            killed = run("fixture kill.lua")
            assert killed.returncode == 0 and "PROC_IO_KILL_WAIT_PASS" in killed.stdout, killed
            pid = int(killed.stdout.split("PROC_IO_TERMINATED_PID=", 1)[1].split()[0])
            assert not Path(f"/proc/{pid}").exists()
            assert not (workspace / "child survived.txt").exists()
            print("DM_PACKAGED_LUA_KILL_WAIT_PASS", "Linux child reaped; stdin no longer writable")

        explicit = run("fixture escalate.lua")
        assert explicit.returncode == 1 and "INTENTIONAL_LUA_RAISE" in explicit.stderr, explicit
        assert not list(home.iterdir())
        print("DEV0930_PACKAGED_LUA_PROC_IO_EOF_EXIT_PASS", f"{elapsed:.3f}s finite EOF fixture")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path, help="trusted existing Linux dm or CI artifact")
    verify(parser.parse_args().binary.resolve(strict=True))
