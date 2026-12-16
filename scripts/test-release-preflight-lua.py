"""Drive offline, unsigned preflight stages through the actual Linux dm Lua CLI."""

import hashlib
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import release_update_plan as planner


def check(dm):
    target, archive = next(iter(planner.TARGETS.items()))
    version = "1.10.0"
    tag = "v" + version
    origin = f"https://github.com/{planner.REPOSITORY}/releases"
    package = b"ordinary data, never executed"
    unsigned = json.dumps({"schema": 1, "version": version, "packages": {
        target: {"name": archive, "size": len(package),
                 "sha256": hashlib.sha256(package).hexdigest()},
    }}).encode()

    def asset(name, data):
        return {"name": name, "size": len(data), "state": "uploaded",
                "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                "browser_download_url": f"{origin}/download/{tag}/{name}"}

    with TemporaryDirectory(prefix="dm lua preflight Кириллица ") as tmp:
        fixture = Path(tmp).resolve()
        home = fixture / "home"
        home.mkdir()
        release_file = fixture / "сохранённый выпуск.json"
        manifest_file = fixture / "сохранённый манифест.json"
        lua_file = fixture / "проверка.lua"
        script = Path(planner.__file__).resolve()
        environment = {k: os.environ[k] for k in ("PATH", "LD_LIBRARY_PATH")
                       if k in os.environ}
        environment.update(HOME=str(home), LC_ALL="C.UTF-8", DM_FIXTURE_CWD=str(fixture))

        def run(assets, saved_manifest, expected_status, *, error=None):
            release = {"tag_name": tag, "html_url": f"{origin}/tag/{tag}",
                       "draft": False, "prerelease": False, "assets": assets}
            release_file.write_text(json.dumps(release), encoding="utf-8")
            saved = release_file.read_bytes()
            manifest_before = manifest_file.read_bytes() if manifest_file.exists() else None
            args = [sys.executable, "-B", str(script), "--release", str(release_file),
                    "--current", "1.9.99", "--target", target]
            if saved_manifest:
                args += ["--manifest", str(manifest_file)]
            # The command is made exclusively from fixture-owned paths/values.
            command = shlex.join(args)
            equals = "="
            while f"]{equals}]" in command:
                equals += "="
            outcome = (
                'assert(out.code == 0, out.stderr)\nassert(out.stderr == "")\n'
                'io.write("DM_LUA_PREFLIGHT_RESULT " .. out.stdout)\n'
                if error is None else
                'assert(out.code == 2, out.stderr)\nassert(out.stdout == "")\n'
                'io.write("DM_LUA_PREFLIGHT_ERROR " .. out.stderr)\n'
            )
            lua_file.write_text(
                'assert(dm_os.cwd() == dm_os.getenv("DM_FIXTURE_CWD"))\n'
                f'local out = dm_os.exec([{equals}[{command}]{equals}])\n'
                + outcome, encoding="utf-8",
            )
            result = subprocess.run([str(dm), "lua", str(lua_file)], cwd=fixture,
                                    env=environment, capture_output=True, text=True,
                                    timeout=8)
            assert result.returncode == 0 and not result.stderr, result
            captured = [line for line in result.stdout.splitlines()
                        if line.startswith(("DM_LUA_PREFLIGHT_RESULT ", "DM_LUA_PREFLIGHT_ERROR "))]
            assert len(captured) == 1, result
            marker, data = captured[0].split(" ", 1)
            if error is None:
                assert marker == "DM_LUA_PREFLIGHT_RESULT"
                assert json.loads(data) == {"status": expected_status,
                                            "install_authorized": False}, result
            else:
                assert marker == "DM_LUA_PREFLIGHT_ERROR"
                assert data == "release preflight rejected: " + error
            assert release_file.read_bytes() == saved
            if manifest_before is None:
                assert not manifest_file.exists()
            else:
                assert manifest_file.read_bytes() == manifest_before

        manifest = asset(planner.MANIFEST, unsigned)
        signature_record = asset(planner.SIGNATURE, b"\0" * 64)
        archive_record = asset(archive, package)
        run([signature_record, archive_record], True, "missing-manifest")
        run([manifest, archive_record], True, "missing-signature-asset")
        run([manifest, signature_record], True, "missing-package-asset")
        all_assets = [manifest, signature_record, archive_record]
        run(all_assets, False, "manifest-not-provided")
        manifest_file.write_bytes(unsigned)
        run(all_assets, True, "metadata-match-signature-unverified")
        # The offered ZIP is not a candidate unless its target is in the manifest.
        absent_target = json.dumps({"schema": 1, "version": version, "packages": {}}).encode()
        manifest_file.write_bytes(absent_target)
        no_target = [asset(planner.MANIFEST, absent_target), signature_record, archive_record]
        run(no_target, True, "missing-manifest-target")
        # Identical manifest JSON with different spacing is not interchangeable.
        assert unsigned.endswith(b"}") and b'": ' in unsigned
        respaced = unsigned.replace(b'": ', b'" :', 1)
        assert len(respaced) == len(unsigned) and json.loads(respaced) == json.loads(unsigned)
        manifest_file.write_bytes(respaced)
        run(all_assets, True, None, error="manifest file does not match release asset metadata")
        assert not list(home.iterdir())
        assert {x.name for x in fixture.iterdir()} == {
            home.name, release_file.name, manifest_file.name, lua_file.name,
        }
    print("DM_LUA_OFFLINE_PREFLIGHT_ASSET_STAGES_PASS")
    print("DM_LUA_OFFLINE_MANIFEST_TARGET_AND_BYTES_PASS")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test-release-preflight-lua.py path/to/dm")
    check(Path(sys.argv[1]).resolve(strict=True))
