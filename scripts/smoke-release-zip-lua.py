#!/usr/bin/env python3
"""Run Lua from a just-built ZIP in an isolated fixture, never install it."""
import os
from pathlib import Path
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
    probe = workspace / ("probe.cmd" if win else "probe.sh")
    if win:
        probe.write_bytes((
            '@echo off\r\n'
            'if not "%~1"=="words with spaces" exit /b 91\r\n'
            'if not "%DOT_DM_CHECK%"=="ephemeral value" exit /b 92\r\n'
            'if /i not "%CD%"=="%DOT_DM_CWD%" exit /b 93\r\n'
            '<nul set /p "=stdout-marker"\r\n'
            '>&2 <nul set /p "=stderr-marker"\r\n'
            'exit /b 7\r\n'
        ).encode("ascii"))
        command = 'probe.cmd "words with spaces"'
    else:
        probe.write_text(
            '#!/bin/sh\n'
            'test "$#" = 1 && test "$1" = "words with spaces" || exit 91\n'
            'test "$DOT_DM_CHECK" = "ephemeral value" || exit 92\n'
            'test "$(pwd)" = "$DOT_DM_CWD" || exit 93\n'
            "printf stdout-marker; printf stderr-marker >&2; exit 7\n",
            encoding="utf-8",
        )
        command = 'sh ./probe.sh "words with spaces"'
    payload = f'''local child = dm_os.exec([=[{command}]=])
assert(child.code == 7 and child.stdout == "stdout-marker" and child.stderr == "stderr-marker")
local cwd, expected = dm_os.cwd(), dm_os.getenv("DOT_DM_CWD")
assert({"cwd:lower() == expected:lower()" if win else "cwd == expected"})
log.info("PACKAGED_LUA_EXACT_PASS")
'''
    (workspace / "verify.lua").write_text(payload, encoding="utf-8")
    (workspace / "bad.lua").write_text('error("RELEASE_LUA_RUNTIME_MARKER")\n', encoding="utf-8")
    (workspace / "syntax.lua").write_text("not valid Lua !!!\n", encoding="utf-8")
    (workspace / "dry.lua").write_text('fs.write("dry-wrote", "must not run")\n', encoding="utf-8")
    (workspace / "slow.lua").write_text("dm_os.sleep(15000)\n", encoding="utf-8")
    env = dict(os.environ, DOT_DM_CWD=str(workspace), DOT_DM_CHECK="ephemeral value")

    def run(*args: str, timeout: int = 15) -> subprocess.CompletedProcess:
        return subprocess.run([binary, "lua", *args], cwd=workspace, env=env,
                              capture_output=True, timeout=timeout, check=False)

    ok = run("verify.lua")
    assert ok.returncode == 0 and b"PACKAGED_LUA_EXACT_PASS" in ok.stdout, (ok.returncode, ok.stdout, ok.stderr)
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
        workspace = root / "workspace with space"
        workspace.mkdir()
        unpack(archive, binary)
        check(binary, workspace)
    print("DEV_RELEASE_ZIP_LUA_PASS")


if __name__ == "__main__":
    main()
