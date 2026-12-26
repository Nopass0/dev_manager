#!/usr/bin/env python3
"""Regression checks for the generated standalone skill, in a disposable checkout."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


def snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


def main() -> None:
    repo = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(prefix="dm skill sync ") as tmp:
        root = Path(tmp) / "disposable checkout"
        (root / "scripts").mkdir(parents=True)
        shutil.copy2(repo / "scripts/sync-mcp-skill.py", root / "scripts")
        for directory in ("docs", "examples/mcp-read-only", "skills/dev-manager"):
            # Copy only the canonical documentation, starter and generated skill.
            shutil.copytree(repo / directory, root / directory)
        script = root / "scripts/sync-mcp-skill.py"
        refs = root / "skills/dev-manager/references"

        def run(*args: str, expected: int, named: str = "") -> None:
            before = snapshot(root)
            res = subprocess.run([sys.executable, "-B", str(script), *args],
                                 capture_output=True, text=True, timeout=15)
            assert res.returncode == expected, (args, res.returncode, res.stderr)
            if named:
                assert named in res.stderr.replace("\\", "/"), res.stderr
            if "--check" in args:
                assert snapshot(root) == before, "--check changed fixture files"

        original = snapshot(root)
        run("--check", expected=0)
        doc = refs / "mcp.md"
        doc.write_bytes(doc.read_bytes() + b"\nlocal stale text")
        run("--check", expected=1, named="references/mcp.md")
        run(expected=0)
        assert snapshot(root) == original
        starter = refs / "starter/client.example.json"
        starter.unlink()
        run("--check", expected=1, named="references/starter/client.example.json")
        run(expected=0)
        assert snapshot(root) == original
        unrelated = refs / "local-extra.txt"
        unrelated.write_bytes(b"must not be deleted")
        run("--check", expected=1, named="references/local-extra.txt")
        run(expected=0)
        assert unrelated.read_bytes() == b"must not be deleted"
        run("--check", expected=1, named="references/local-extra.txt")
        unrelated.unlink()
        run("--check", expected=0)
        assert snapshot(root) == original
    print("DM_MCP_SKILL_SYNC_REGRESSION_PASS")


if __name__ == "__main__":
    main()
