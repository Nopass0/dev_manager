#!/usr/bin/env python3
"""Run Lua from a just-built ZIP in an isolated fixture, never install it."""
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

MAX_EXE = 128 * 1024 * 1024


def unpack(archive: Path, binary: Path) -> None:
    """Copy exactly the expected regular member into an empty test workspace."""
    if archive.stat().st_size > MAX_EXE:
        raise ValueError("unexpectedly large release ZIP")
    with ZipFile(archive) as package:
        entries = package.infolist()
        if len(entries) != 1 or entries[0].filename != binary.name:
            raise ValueError("expected exactly one release executable")
        member = entries[0]
        mode = stat.S_IFMT(member.external_attr >> 16)
        if member.is_dir() or mode not in (0, stat.S_IFREG) or not 0 < member.file_size <= MAX_EXE:
            raise ValueError("expected a bounded regular file")
        with package.open(member) as source, binary.open("xb") as destination:
            shutil.copyfileobj(source, destination, length=64 * 1024)
        if binary.stat().st_size != member.file_size:
            raise ValueError("incomplete archive entry")
        if os.name != "nt":
            binary.chmod(0o700)


def check(binary: Path, workspace: Path) -> None:
    """Check cwd, environment, streams, exit codes, dry run and timeout."""
    win = os.name == "nt"
    probe = workspace / "probe.py"
    probe.write_text(
        """# -*- coding: utf-8 -*-
import os, sys
from pathlib import Path

if sys.argv[1:] != ["with spaces", "after"]:
    raise SystemExit(91)
if os.environ.get("DOT_DM_CHECK") != "ephemeral value":
    raise SystemExit(92)
if not Path(os.environ["DOT_DM_CWD"]).samefile(Path.cwd()):
    raise SystemExit(93)
sys.stdout.buffer.write("stdout-marker: привет".encode("utf-8"))
sys.stderr.buffer.write("stderr-marker: проверка".encode("utf-8"))
raise SystemExit(7)
""",
        encoding="utf-8",
    )

    # CPython was already used to start this smoke test. Inherit a private
    # PATH prefix so the exact same interpreter is used by the test child.
    # Leave the executable token unquoted and quote just the argument with
    # spaces. The Python probe verifies argument boundaries and writes bytes.
    python = Path(sys.executable).absolute()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", python.name):
        raise ValueError("unexpected Python executable name for release test")
    command = f'{python.name} probe.py "with spaces" after'
    payload = f'''local child = dm_os.exec([=[{command}]=])
assert(child.code == 7, string.format("child exit=%d; stdout=%q; stderr=%q",
  child.code, child.stdout, child.stderr))
assert(child.stdout == "stdout-marker: привет", string.format("stdout=%q", child.stdout))
assert(child.stderr == "stderr-marker: проверка", string.format("stderr=%q", child.stderr))
local cwd, expected = dm_os.cwd(), dm_os.getenv("DOT_DM_CWD")
assert({"cwd:lower() == expected:lower()" if win else "cwd == expected"})
log.info("PACKAGED_LUA_EXACT_PASS")
'''
    (workspace / "verify.lua").write_text(payload, encoding="utf-8")
    (workspace / "bulk-probe.py").write_text(
        "import sys\n"
        "sys.stdout.buffer.write(b'o' * 70001 + ':stdout: ёж\\n'.encode('utf-8'))\n"
        "sys.stdout.buffer.flush()\n"
        "sys.stderr.buffer.write(b'e' * 70003 + ':stderr: проверка\\n'.encode('utf-8'))\n"
        "raise SystemExit(19)\n", encoding="utf-8",
    )
    (workspace / "bulk.lua").write_text(f'''local child = dm_os.exec("{python.name} bulk-probe.py")
assert(child.code == 19)
assert(child.stdout == string.rep("o", 70001) .. ":stdout: ёж\\n")
assert(child.stderr == string.rep("e", 70003) .. ":stderr: проверка\\n")
log.info("PACKAGED_LUA_PIPE_CAPTURE_PASS")
''', encoding="utf-8")
    (workspace / "interactive-eof.py").write_text(
        "import sys\nfrom pathlib import Path\n"
        "data = sys.stdin.buffer.read()\n"
        "if data != b'first\\nsecond\\n': raise SystemExit(43)\n"
        "Path('interactive-input-proof').write_bytes(data)\n"
        "sys.stderr.buffer.write(b'INTERACTIVE_STDERR_NOT_FOR_LUA')\n"
        "sys.stdout.buffer.write(b'EOF\\n' + b'x' * 150039 + b'last')\n"
        "raise SystemExit(41)\n", encoding="utf-8",
    )
    (workspace / "interactive-eof.lua").write_text(f'''local p = proc_io.spawn("{python.name} interactive-eof.py")
assert(p.write("first") and p.write("second"))
assert(p.close_stdin() == true and p.close_stdin() == false)
assert(p.write("should not arrive") == false)
assert(p.read_line() == "EOF")
assert(p.read_all() == string.rep("x", 150039) .. "last")
assert(p.wait() == 41)
log.info("PACKAGED_LUA_CLOSE_STDIN_PASS")
''', encoding="utf-8")
    env_command = f'{python.name} env-probe.py'
    (workspace / "stdin-probe.py").write_text(
        "import sys\nsys.stdout.buffer.write(sys.stdin.buffer.read())\n",
        encoding="utf-8",
    )
    (workspace / "stdin.lua").write_text(f'''local child = dm_os.exec("{python.name} stdin-probe.py")
assert(child.code == 0 and child.stdout == "" and child.stderr == "")
log.info("PACKAGED_LUA_STDIN_EOF_PASS")
''', encoding="utf-8")
    (workspace / "env-probe.py").write_text(
        "import os, sys\nsys.stdout.write(os.environ['DOT_DM_SCOPE'])\n", encoding="utf-8"
    )
    (workspace / "env-update.lua").write_text(f'''local name = "DOT_DM_SCOPE"
assert(dm_os.getenv(name) == "original fixture")
dm_os.setenv(name, "changed in Lua")
assert(dm_os.getenv(name) == "changed in Lua")
local subprocess = dm_os.exec([=[{env_command}]=])
assert(subprocess.code == 0 and subprocess.stdout == "changed in Lua" and subprocess.stderr == "")
log.info("PACKAGED_LUA_ENV_UPDATE_PASS")
''', encoding="utf-8")
    (workspace / "env-original.lua").write_text(
        'assert(dm_os.getenv("DOT_DM_SCOPE") == "original fixture")\n'
        'log.info("PACKAGED_LUA_ENV_ISOLATION_PASS")\n', encoding="utf-8"
    )
    negative = f'''local command = [=[{command}]=]
local expected = tonumber(dm_os.getenv("DOT_DM_EXPECT"))
if expected == 91 then command = [=[{python.name} probe.py wrong]=] end
local child = dm_os.exec(command)
assert(child.code == expected, string.format("exit=%d expected=%d", child.code, expected))
assert(child.stdout == "" and child.stderr == "")
log.info("PACKAGED_LUA_NEGATIVE_PASS")
'''
    (workspace / "negative.lua").write_text(negative, encoding="utf-8")
    (workspace / "bad.lua").write_text('error("RELEASE_LUA_RUNTIME_MARKER")\n', encoding="utf-8")
    (workspace / "syntax.lua").write_text("not valid Lua !!!\n", encoding="utf-8")
    (workspace / "dry.lua").write_text('fs.write("dry-wrote", "must not run")\n', encoding="utf-8")
    (workspace / "slow.lua").write_text("dm_os.sleep(15000)\n", encoding="utf-8")
    env = dict(os.environ, DOT_DM_CWD=str(workspace), DOT_DM_CHECK="ephemeral value")
    env["PATH"] = str(python.parent) + os.pathsep + env.get("PATH", "")

    def run(*args: str, timeout: int = 15, **overrides: str) -> subprocess.CompletedProcess:
        return subprocess.run([binary, "lua", *args], cwd=workspace, env={**env, **overrides},
                              capture_output=True, timeout=timeout, check=False)

    def require(ok: bool, phase: str, result: subprocess.CompletedProcess | None = None) -> None:
        # Python -O must not discard any checks or skip running a command.
        if not ok:
            if result is None:
                raise RuntimeError(phase)
            raise RuntimeError(
                f"{phase}: exit={result.returncode}; "
                f"stdout={result.stdout[:256]!r}; stderr={result.stderr[:256]!r}"
            )

    ok = run("verify.lua")
    require(ok.returncode == 0 and b"PACKAGED_LUA_EXACT_PASS" in ok.stdout, "exact CLI output", ok)
    bulk = run("bulk.lua")
    require(bulk.returncode == 0 and b"PACKAGED_LUA_PIPE_CAPTURE_PASS" in bulk.stdout, "bulk pipes", bulk)
    eof_stream = run("interactive-eof.lua")
    require(eof_stream.returncode == 0 and b"PACKAGED_LUA_CLOSE_STDIN_PASS" in eof_stream.stdout,
            "interactive EOF before large stdout", eof_stream)
    require(b"INTERACTIVE_STDERR_NOT_FOR_LUA" not in eof_stream.stdout + eof_stream.stderr,
            "interactive stderr remains discarded", eof_stream)
    require((workspace / "interactive-input-proof").read_bytes() == b"first\nsecond\n",
            "interactive stdin bytes")
    # Verify the very same probe returns its input outside dm.
    caller_input = b"caller input sentinel"
    direct = subprocess.run([python, "stdin-probe.py"], cwd=workspace, env=env, input=caller_input,
                            capture_output=True, timeout=15, check=False)
    require((direct.returncode, direct.stdout, direct.stderr) == (0, caller_input, b""), "direct stdin", direct)
    eof = subprocess.run([binary, "lua", "stdin.lua"], cwd=workspace, env=env, input=caller_input,
                         capture_output=True, timeout=15, check=False)
    require(eof.returncode == 0 and b"PACKAGED_LUA_STDIN_EOF_PASS" in eof.stdout, "child stdin EOF", eof)
    # Force the inline preview's byte boundary into the first Cyrillic character.
    prefix = 'fs.write("inline-proof", "'
    value = "x" * (79 - len(prefix.encode("ascii"))) + "ёж🙂"
    inline = run("-e", prefix + value + '")')
    require(inline.returncode == 0, "inline UTF-8 script", inline)
    require((workspace / "inline-proof").read_bytes() == value.encode("utf-8"), "inline UTF-8 output bytes")
    filename = "пример скрипта.lua"
    (workspace / filename).write_text('fs.write("named-proof", "файл с пробелом")\n', encoding="utf-8")
    named = run(filename)
    require(named.returncode == 0, "UTF-8 script filename", named)
    require((workspace / "named-proof").read_bytes() == "файл с пробелом".encode("utf-8"), "named UTF-8 output bytes")
    # An absolute script path must not set cwd to the script's directory.
    run_dir, script_dir, wrong_dir = (
        workspace / name for name in ("рабочая папка", "папка скриптов", "другая папка")
    )
    probe_text = """import os, sys
from pathlib import Path
if not Path(os.environ["DOT_DM_EXPECTED_RUNDIR"]).samefile(Path.cwd()):
    raise SystemExit(93)
sys.stdout.buffer.write("точные байты".encode("utf-8"))
"""
    for folder in (run_dir, script_dir, wrong_dir):
        folder.mkdir()
        (folder / "cwd-probe.py").write_text(probe_text, encoding="utf-8")
    absolute_script = script_dir / "проверка пути.lua"
    absolute_script.write_text(f'''local child = dm_os.exec("{python.name} cwd-probe.py")
assert(child.code == 0, "cwd mismatch")
assert(child.stdout == "точные байты" and child.stderr == "")
local cwd, expected = dm_os.cwd(), dm_os.getenv("DOT_DM_EXPECTED_RUNDIR")
assert({"cwd:lower() == expected:lower()" if win else "cwd == expected"}, "cwd mismatch")
fs.write("результат Lua.txt", "из папки запуска")
log.info("PACKAGED_LUA_CYRILLIC_CWD_PASS")
''', encoding="utf-8")
    absolute_env = {**env, "DOT_DM_EXPECTED_RUNDIR": str(run_dir)}
    marker = b"PACKAGED_LUA_CYRILLIC_CWD_PASS"
    result_name = "результат Lua.txt"
    for directory, expected in ((run_dir, True), (wrong_dir, False)):
        executed = subprocess.run([binary, "lua", str(absolute_script)], cwd=directory, env=absolute_env,
                                  capture_output=True, timeout=15, check=False)
        if expected:
            require(executed.returncode == 0 and marker in executed.stdout, "absolute script", executed)
            require((directory / result_name).read_bytes() == "из папки запуска".encode("utf-8"),
                    "absolute script output bytes")
        else:
            require(executed.returncode != 0 and marker not in executed.stdout
                    and b"cwd mismatch" in executed.stderr, "absolute script negative cwd", executed)
            require(not (directory / result_name).exists(), "wrong cwd wrote a file")
    require(not (script_dir / result_name).exists(), "script directory was modified")

    for script, marker in [
        ("env-update.lua", b"PACKAGED_LUA_ENV_UPDATE_PASS"),
        ("env-original.lua", b"PACKAGED_LUA_ENV_ISOLATION_PASS"),
    ]:
        checked = run(script, DOT_DM_SCOPE="original fixture")
        require(checked.returncode == 0 and marker in checked.stdout, script, checked)
    other = workspace / "other"
    other.mkdir()
    for expected, overrides in [
        ("91", {}),
        ("92", {"DOT_DM_CHECK": "wrong"}),
        ("93", {"DOT_DM_CWD": str(other)}),
    ]:
        rejected = run("negative.lua", DOT_DM_EXPECT=expected, **overrides)
        require(rejected.returncode == 0 and b"PACKAGED_LUA_NEGATIVE_PASS" in rejected.stdout,
                f"expected child exit {expected}", rejected)
    runtime = run("bad.lua")
    require(runtime.returncode != 0 and b"RELEASE_LUA_RUNTIME_MARKER" in runtime.stderr,
            "runtime error", runtime)
    for candidate in ("syntax.lua", "does-not-exist.lua"):
        failure = run(candidate)
        require(failure.returncode != 0 and bool(failure.stderr), candidate, failure)
    dry_run = run("dry.lua", "--dry-run")
    require(dry_run.returncode == 0, "dry-run", dry_run)
    require(not (workspace / "dry-wrote").exists(), "dry-run wrote a file")
    try:
        run("slow.lua", timeout=2)
    except subprocess.TimeoutExpired:
        pass
    else:
        raise AssertionError("expected the external timeout")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: smoke-release-zip-lua.py ARCHIVE")
    archive = Path(sys.argv[1]).resolve(strict=True)
    with TemporaryDirectory(prefix="dm-release-proof-") as temp:
        root = Path(temp)
        # Keep the executable separate from the caller's project. Exercise
        # spaces and Cyrillic in the executable path, not only in cwd.
        bin_dir = root / "папка программы with space"
        bin_dir.mkdir()
        binary = bin_dir / ("dm.exe" if os.name == "nt" else "dm")
        workspace = root / "workspace with space пример"
        workspace.mkdir()
        unpack(archive, binary)
        check(binary, workspace)
        if list(bin_dir.iterdir()) != [binary]:
            raise AssertionError("Lua left files beside the staged executable")
    print("DEV_RELEASE_ZIP_LUA_PASS")


if __name__ == "__main__":
    main()
