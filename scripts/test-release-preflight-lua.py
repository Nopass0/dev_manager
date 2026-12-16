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

        def run(assets, saved_manifest, expected_status):
            release = {"tag_name": tag, "html_url": f"{origin}/tag/{tag}",
                       "draft": False, "prerelease": False, "assets": assets}
            release_file.write_text(json.dumps(release), encoding="utf-8")
            saved = release_file.read_bytes()
            args = [sys.executable, "-B", str(script), "--release", str(release_file),
                    "--current", "1.9.99", "--target", target]
            if saved_manifest:
                args += ["--manifest", str(manifest_file)]
            # The command is made exclusively from fixture-owned paths/values.
            command = shlex.join(args)
            equals = "="
            while f"]{equals}]" in command:
                equals += "="
            lua_file.write_text(
                'assert(dm_os.cwd() == dm_os.getenv("DM_FIXTURE_CWD"))\n'
                f'local out = dm_os.exec([{equals}[{command}]{equals}])\n'
                'assert(out.code == 0, out.stderr)\nassert(out.stderr == "")\n'
                'io.write("DM_LUA_PREFLIGHT_RESULT " .. out.stdout)\n',
                encoding="utf-8",
            )
            result = subprocess.run([str(dm), "lua", str(lua_file)], cwd=fixture,
                                    env=environment, capture_output=True, text=True,
                                    timeout=8)
            assert result.returncode == 0 and not result.stderr, result
            lines = [line.split(" ", 1)[1] for line in result.stdout.splitlines()
                     if line.startswith("DM_LUA_PREFLIGHT_RESULT ")]
            assert len(lines) == 1, result
            assert json.loads(lines[0]) == {"status": expected_status,
                                           "install_authorized": False}, result
            assert release_file.read_bytes() == saved
            if expected_status != "metadata-match-signature-unverified":
                assert not manifest_file.exists()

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
        assert manifest_file.read_bytes() == unsigned
        assert not list(home.iterdir())
        assert {x.name for x in fixture.iterdir()} == {
            home.name, release_file.name, manifest_file.name, lua_file.name,
        }
    print("DM_LUA_OFFLINE_PREFLIGHT_ASSET_STAGES_PASS")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: test-release-preflight-lua.py path/to/dm")
    check(Path(sys.argv[1]).resolve(strict=True))
