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
                # Traceback repr() on Windows doubles backslashes; regular
                # diagnostics may contain a single path separator.
                normalized = res.stderr.replace("\\", "/").replace("//", "/")
                assert named in normalized, res.stderr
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

        # Source documents may have CRLF on Windows. The generated standalone
        # chapter must use LF and keep Unicode and remapped local links.
        source = root / "docs/mcp.md"
        source_bytes = source.read_bytes()
        source_text = source_bytes.decode("utf-8").replace("\r\n", "\n")
        addition = "\nПроверка 🧪: [fixture](../examples/mcp-read-only/README.md)\n"
        source.write_bytes((source_text + addition).replace("\n", "\r\n").encode("utf-8"))
        run("--check", expected=1, named="references/mcp.md")
        run(expected=0)
        generated = doc.read_bytes()
        assert b"\r" not in generated
        assert "Проверка 🧪: [fixture](starter/README.md)".encode("utf-8") in generated
        run("--check", expected=0)
        source.write_bytes(source_bytes)
        run(expected=0)
        assert snapshot(root) == original

        # Starter sources also drive the standalone copies. Exercise the
        # nested source fixture as data only, preserving every Unicode byte.
        fixture = root / "examples/mcp-read-only/src/fixture.rs"
        fixture_original = fixture.read_bytes()
        fixture_lf = fixture_original.replace(b"\r\n", b"\n")
        updated = fixture_lf + "// Проверка 🧪\n".encode("utf-8")
        fixture.write_bytes(updated.replace(b"\n", b"\r\n"))
        generated_fixture = refs / "starter/src/fixture.rs"
        run("--check", expected=1, named="references/starter/src/fixture.rs")
        run(expected=0)
        assert generated_fixture.read_bytes() == updated
        run("--check", expected=0)
        fixture.write_bytes(fixture_original)
        run(expected=0)
        assert snapshot(root) == original

        # A missing nested starter source must fail before rewriting even the
        # earlier document, not leave the standalone skill partly refreshed.
        fixture.unlink()
        doc.write_bytes(doc.read_bytes() + b"\nlocal stale text")
        before_failure = snapshot(root)
        run(expected=1, named="examples/mcp-read-only/src/fixture.rs")
        assert snapshot(root) == before_failure
        fixture.write_bytes(fixture_original)
        run(expected=0)
        run("--check", expected=0)
        assert snapshot(root) == original

        # A missing canonical source must not leave a half-refreshed skill.
        # Stale generated bytes remain untouched when source collection fails.
        doc.write_bytes(doc.read_bytes() + b"\nlocal stale text")
        canonical = root / "docs/mcp.en.md"
        canonical_bytes = canonical.read_bytes()
        canonical.unlink()
        before_failure = snapshot(root)
        run(expected=1, named="docs/mcp.en.md")
        assert snapshot(root) == before_failure
        canonical.write_bytes(canonical_bytes)
        run(expected=0)
        run("--check", expected=0)
        assert snapshot(root) == original
    print("DM_MCP_SKILL_SYNC_REGRESSION_PASS")


if __name__ == "__main__":
    main()
