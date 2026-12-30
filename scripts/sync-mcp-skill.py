#!/usr/bin/env python3
"""Sync the standalone skill references from the canonical MCP documentation."""

import argparse
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/dev-manager"
DOCS = ("agent-local-workflow.md", "mcp.md", "mcp.en.md")
EXAMPLE = ("README.md", "client.example.json", "excerpt.example.json", "src/fixture.rs")
NOTICE = "<!-- Generated from the canonical repository documentation; edit the source, not this copy. -->\n\n"


def expected_files():
    """Return the generated chapters and starter with normalized LF newlines."""
    files = {}
    for name in DOCS:
        text = (ROOT / "docs" / name).read_text(encoding="utf-8")
        text = text.replace("../examples/mcp-read-only/README.md", "starter/README.md")
        text = text.replace("../skills/dev-manager/SKILL.md", "../SKILL.md")
        files[Path("references") / name] = (NOTICE + text).encode("utf-8")
    for name in EXAMPLE:
        source = ROOT / "examples/mcp-read-only" / name
        data = source.read_text(encoding="utf-8").encode("utf-8")
        if name.endswith(".md"):
            text = source.read_text(encoding="utf-8")
            # The repository-only test command refers to its original checkout.
            text = text.replace("Run / Проверка: `python scripts/test-mcp-client.py path/to/dm`.",
                                "Repository test / Тест в checkout Dev Manager: "
                                "`python scripts/test-mcp-client.py path/to/dm`.")
            data = (NOTICE + text).encode("utf-8")
        files[Path("references/starter") / name] = data
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="check without writing")
    args = parser.parse_args()
    expected = expected_files()
    if args.check:
        existing = {p.relative_to(SKILL) for p in (SKILL / "references").rglob("*")
                    if p.is_file()}
        differences = sorted(existing ^ set(expected))
        differences += [p for p, data in expected.items()
                        if p in existing and (SKILL / p).read_text(encoding="utf-8").encode("utf-8") != data]
        if differences:
            print("Outdated standalone MCP skill references:", *differences, sep="\n", file=sys.stderr)
            return 1
        print("DM_MCP_SKILL_REFERENCES_SYNC_PASS")
        return 0
    for relative, data in expected.items():
        destination = SKILL / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
