"""Verify all built-in template scaffolds using the real dm CLI, offline."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile


# Expected service metadata is independent of the generated dm.yaml.
# Extend this table alongside a new built-in template.
TEMPLATES = {
    "bun-elysia": ("bun", "bun run dev"),
    "bun-express": ("bun", "bun run dev"),
    "bun-htmx": ("bun", "bun run dev"),
    "go-api": ("go", "go run ."),
    "go-grpc": ("go", "go run ."),
    "rust-axum": ("rust", "cargo run"),
    "rust-lib": ("rust", "cargo check"),
    "next-shadcn": ("nextjs", "npm run dev"),
    "react-vite": ("vite", "npm run dev"),
    "vite-svelte": ("vite", "npm run dev"),
    "python-fastapi": ("python", "uvicorn main:app --reload --port 8000"),
    "csharp-api": ("csharp", "dotnet run"),
}


def snapshot(directory):
    return {str(path.relative_to(directory)): path.read_bytes()
            for path in directory.rglob("*") if path.is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dm", type=Path, help="path to a compiled dm or dm.exe")
    binary = parser.parse_args().dm.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="dm-template-") as scratch:
        root = Path(scratch)
        home = root / "isolated-home"
        home.mkdir()
        env = {key: value for key, value in os.environ.items()
               if not key.upper().startswith("DM_")}
        env.update(HOME=str(home), USERPROFILE=str(home), NO_COLOR="1")

        def dm(cwd, *args, expected=0):
            result = subprocess.run([str(binary), "--lang", "ru", *args], cwd=cwd,
                                    env=env, capture_output=True, timeout=30)
            if ((expected == 0 and result.returncode != 0)
                    or (expected != 0 and result.returncode == 0)):
                raise RuntimeError(f"{args}: {result.returncode}: "
                                   f"{result.stdout!r} {result.stderr!r}")
            return result.stdout.decode("utf-8", errors="strict")

        listing = root / "listing"
        listing.mkdir()
        listed = dm(listing, "init", "--list-templates")
        names = {line.split()[0] for line in listed.splitlines() if line.startswith("  ")}
        assert names == TEMPLATES.keys(), names
        assert not snapshot(listing), "listing wrote files"
        dm(listing, "init", "--template=not-a-built-in-template", expected=1)
        assert not snapshot(listing), "unknown template wrote files"

        service = "examplefixture"
        for name, (language, command) in TEMPLATES.items():
            project = root / f"project {name} тест"
            project.mkdir()
            dm(project, "init", f"--template={name}", f"--name={service}")
            initial = snapshot(project)
            assert "dm.yaml" in initial and len(initial) > 1, name
            dm(project, "config", "validate")
            for key, value in (("path", "."), ("language", language), ("run", f'"{command}"')):
                actual = dm(project, "config", "get", f"services.{service}.{key}").strip()
                assert actual == value, (name, key, actual)
            planned = dm(project, "start", "--dry-run", f"--only={service}")
            assert f"{service} [{language}] → {command}" in planned, planned
            assert "(--dry-run)" in planned and "процессы не запускаются" in planned, planned
            assert snapshot(project) == initial, f"read/dry-run changed {name}"
            print(f"DM_TEMPLATE_SCAFFOLD_PASS {name}")
        print(f"DM_TEMPLATE_SCAFFOLDS_PASS count={len(TEMPLATES)}")


if __name__ == "__main__":
    main()
