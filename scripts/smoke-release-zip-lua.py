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

    ok = run("verify.lua")
    assert ok.returncode == 0 and b"PACKAGED_LUA_EXACT_PASS" in ok.stdout, (ok.returncode, ok.stdout, ok.stderr)
    bulk = run("bulk.lua")
    assert bulk.returncode == 0 and b"PACKAGED_LUA_PIPE_CAPTURE_PASS" in bulk.stdout, bulk
    # Verify the very same probe returns its input outside dm.
    caller_input = b"caller input sentinel"
    direct = subprocess.run([python, "stdin-probe.py"], cwd=workspace, env=env, input=caller_input,
                            capture_output=True, timeout=15, check=False)
    assert (direct.returncode, direct.stdout, direct.stderr) == (0, caller_input, b""), direct
    eof = subprocess.run([binary, "lua", "stdin.lua"], cwd=workspace, env=env, input=caller_input,
                         capture_output=True, timeout=15, check=False)
    assert eof.returncode == 0 and b"PACKAGED_LUA_STDIN_EOF_PASS" in eof.stdout, eof
    # Force the inline preview's byte boundary into the first Cyrillic character.
    prefix = 'fs.write("inline-proof", "'
    value = "x" * (79 - len(prefix.encode("ascii"))) + "ёж🙂"
    inline = run("-e", prefix + value + '")')
    assert inline.returncode == 0, inline
    assert (workspace / "inline-proof").read_bytes() == value.encode("utf-8")
    filename = "пример скрипта.lua"
    (workspace / filename).write_text('fs.write("named-proof", "файл с пробелом")\n', encoding="utf-8")
    named = run(filename)
    assert named.returncode == 0, named
    assert (workspace / "named-proof").read_bytes() == "файл с пробелом".encode("utf-8")
    for script, marker in [
        ("env-update.lua", b"PACKAGED_LUA_ENV_UPDATE_PASS"),
        ("env-original.lua", b"PACKAGED_LUA_ENV_ISOLATION_PASS"),
    ]:
        checked = run(script, DOT_DM_SCOPE="original fixture")
        assert checked.returncode == 0 and marker in checked.stdout, checked
    other = workspace / "other"
    other.mkdir()
    for expected, overrides in [
        ("91", {}),
        ("92", {"DOT_DM_CHECK": "wrong"}),
        ("93", {"DOT_DM_CWD": str(other)}),
    ]:
        rejected = run("negative.lua", DOT_DM_EXPECT=expected, **overrides)
        assert rejected.returncode == 0 and b"PACKAGED_LUA_NEGATIVE_PASS" in rejected.stdout, rejected
    runtime = run("bad.lua")
    assert runtime.returncode != 0 and b"RELEASE_LUA_RUNTIME_MARKER" in runtime.stderr
    for candidate in ("syntax.lua", "does-not-exist.lua"):
        failure = run(candidate)
        assert failure.returncode != 0 and failure.stderr
    assert run("dry.lua", "--dry-run").returncode == 0
    assert not (workspace / "dry-wrote").exists()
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
        binary = root / ("dm.exe" if os.name == "nt" else "dm")
        workspace = root / "workspace with space пример"
        workspace.mkdir()
        unpack(archive, binary)
        check(binary, workspace)
    print("DEV_RELEASE_ZIP_LUA_PASS")


if __name__ == "__main__":
    main()
