"""Verify all built-in template scaffolds using the real dm CLI, offline."""

import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import shutil
import tomllib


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


def verify_rust_library(project, initial, root, env, service):
    """Compile and test only the dependency-free generated Rust library."""
    manifest = tomllib.loads(initial["Cargo.toml"].decode("utf-8"))
    assert manifest["package"]["name"] == service
    assert manifest["package"]["edition"] == "2024"
    assert manifest["lib"] == {"name": service, "path": "src/lib.rs"}
    assert manifest["dependencies"] == {}, "Rust library is no longer dependency-free"
    assert "Cargo.lock" not in initial
    cargo = shutil.which("cargo", path=env.get("PATH"))
    assert cargo, "Rust scaffolding test requires the installed Cargo toolchain"
    cargo_home = root / "isolated-cargo"
    target_dir = root / "Rust artifacts тест"
    cargo_home.mkdir()
    cargo_env = {**env, "CARGO_HOME": str(cargo_home),
                 "CARGO_TARGET_DIR": str(target_dir), "CARGO_NET_OFFLINE": "true"}
    # CI uses rustup's already-installed toolchain. Isolate the Cargo cache
    # without making a fresh Rust installation when HOME points at a fixture.
    rustup_home = os.environ.get("RUSTUP_HOME", str(Path.home() / ".rustup"))
    if Path(rustup_home).is_dir():
        cargo_env["RUSTUP_HOME"] = rustup_home
    for args in (("check", "--offline"), ("test", "--offline", "--locked")):
        result = subprocess.run([cargo, *args], cwd=project, env=cargo_env,
                                capture_output=True, timeout=120)
        if result.returncode != 0:
            raise RuntimeError(f"cargo {args}: {result.returncode}: "
                               f"{result.stdout!r} {result.stderr!r}")
        if args[0] == "test":
            assert b"test tests::test_add ... ok" in result.stdout, result.stdout
    result_files = snapshot(project)
    lock = tomllib.loads(result_files.pop("Cargo.lock").decode("utf-8"))
    assert lock["package"] == [{"name": service, "version": "0.1.0"}], lock
    assert result_files == initial, "Cargo changed generated source or configuration"
    assert target_dir.is_dir(), "Cargo did not create isolated build artifacts"
    print("DM_RUST_LIBRARY_OFFLINE_BUILD_TEST_PASS")



def verify_go_scaffold(name, project, initial, root, env, service):
    """Compile standard-library Go scaffolds offline, without starting them."""
    assert name in {"go-api", "go-grpc"}
    assert initial["go.mod"].decode("utf-8") == f"module {service}\n\ngo 1.22\n"
    assert "go.sum" not in initial
    go = shutil.which("go", path=env.get("PATH"))
    assert go, "Go scaffolding test requires an installed Go 1.22+ toolchain"
    go_root = root / "isolated-go тест"
    cache = go_root / "cache"
    module_cache = go_root / "modules"
    workspace = go_root / "workspace"
    temporary = go_root / "tmp"
    for directory in (cache, module_cache, workspace, temporary):
        directory.mkdir(parents=True, exist_ok=True)
    build = go_root / "artifacts"
    build.mkdir(exist_ok=True)
    output = build / (name + (".exe" if os.name == "nt" else ""))
    go_env = {**env, "GOENV": "off", "GOWORK": "off", "GOTOOLCHAIN": "local",
              "GO111MODULE": "on", "GOFLAGS": "", "GOPROXY": "off",
              "GOSUMDB": "off", "CGO_ENABLED": "0", "GOCACHE": str(cache),
              "GOMODCACHE": str(module_cache), "GOPATH": str(workspace),
              "GOTMPDIR": str(temporary)}
    steps = [("build", "-mod=readonly", "-buildvcs=false", "-trimpath", "-o", str(output), ".")]
    if name == "go-api":
        steps.append(("test", "-mod=readonly", "-buildvcs=false", "-count=1", "-v", "./..."))
    for args in steps:
        result = subprocess.run([go, *args], cwd=project, env=go_env,
                                capture_output=True, timeout=180)
        if result.returncode != 0:
            raise RuntimeError(f"go {args}: {result.returncode}: "
                               f"{result.stdout!r} {result.stderr!r}")
        if args[0] == "test":
            assert b"--- PASS: TestHealthStatus" in result.stdout, result.stdout
    assert output.is_file() and output.stat().st_size > 0, output
    assert snapshot(project) == initial, "Go changed generated source or configuration"
    assert not any(module_cache.rglob("*")), "Unexpected external Go module"
    # The go-grpc template is a TCP skeleton, not a working gRPC service.
    print(f"DM_GO_OFFLINE_BUILD_PASS {name}")
    if name == "go-api":
        print("DM_GO_API_GENERATED_TEST_PASS")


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
            if name == "rust-lib":
                verify_rust_library(project, initial, root, env, service)
            if name in {"go-api", "go-grpc"}:
                verify_go_scaffold(name, project, initial, root, env, service)
            print(f"DM_TEMPLATE_SCAFFOLD_PASS {name}")
        print(f"DM_TEMPLATE_SCAFFOLDS_PASS count={len(TEMPLATES)}")


if __name__ == "__main__":
    main()
