"""Drive offline preflight stages through native dm Lua; FIFOs on Linux only."""

import argparse
import hashlib
import io
import json
import os
import shlex
import shutil
import subprocess
import stat
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

import release_update_plan as planner


def check(dm, metadata_only=False, windows_signed=False):
    assert not (metadata_only and windows_signed)
    assert not windows_signed or os.name == "nt", "Windows signed fixture requires Windows"
    relative_mode = metadata_only or windows_signed
    target, archive = next(iter(planner.TARGETS.items()))
    version = "1.10.0"
    tag = "v" + version
    origin = f"https://github.com/{planner.REPOSITORY}/releases"
    payload = io.BytesIO()
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive_file:
        archive_file.writestr("dm.exe", b"ordinary fixture data, never executed")
    package = payload.getvalue()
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
        environment.update(HOME=str(home), LC_ALL="C.UTF-8", DM_FIXTURE_CWD=str(fixture),
                           DM_FIXTURE_CHILD_VALUE="значение окружения",
                           PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        if relative_mode:
            # Use only fixture-owned relative arguments in the platform shell.
            # The exact executable is selected by an explicit first PATH entry.
            local_scripts = fixture / "preflight"
            local_scripts.mkdir()
            for name in ("release_update_plan.py", "release_manifest_signature.py",
                         "release_preflight_io.py"):
                shutil.copyfile(script.parent / name, local_scripts / name)
            script = local_scripts / script.name
        if os.name == "nt":
            assert relative_mode, "select the explicit Windows metadata or signed fixture"
            for key in ("SystemRoot", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE"):
                if key in os.environ:
                    environment[key] = os.environ[key]
            environment.update(USERPROFILE=str(home), APPDATA=str(home),
                               LOCALAPPDATA=str(home), TEMP=str(fixture), TMP=str(fixture))
            environment["PATH"] = str(Path(sys.executable).parent) + os.pathsep + environment.get("PATH", "")
            # No quoted executable prefix for cmd.exe. The tool path is pinned
            # by PATH and checked before any child command is made.
            python = Path(sys.executable).name
            assert python.lower() == "python.exe"
            assert Path(shutil.which(python, path=environment["PATH"])).resolve() == Path(sys.executable).resolve()
        else:
            python = sys.executable

        def argument(path):
            return str(path.relative_to(fixture)) if relative_mode else str(path)

        def run(assets, saved_manifest, expected_status, *, error=None, extra=(),
                manifest_path=None, release_path=None, current="1.9.99",
                selected_target=target, draft=False, prerelease=False):
            release = {"tag_name": tag, "html_url": f"{origin}/tag/{tag}",
                       "draft": draft, "prerelease": prerelease, "assets": assets}
            release_file.write_text(json.dumps(release), encoding="utf-8")
            saved = release_file.read_bytes()
            manifest_before = manifest_file.read_bytes() if manifest_file.exists() else None
            args = [python, "-B", argument(script), "--release", argument(release_path or release_file),
                    "--current", current, "--target", selected_target]
            if saved_manifest:
                args += ["--manifest", argument(manifest_path or manifest_file)]
            args += [argument(value) if isinstance(value, Path) else str(value) for value in extra]
            # The command is made exclusively from fixture-owned paths/values.
            # Metadata-only args are fixed fixture-relative names (no shell
            # metacharacters); cmd.exe needs Windows quoting, not POSIX quoting.
            command = subprocess.list2cmdline(args) if os.name == "nt" else shlex.join(args)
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
                                    env=environment, capture_output=True, text=True, encoding="utf-8",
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
        # Numeric stable-version boundaries through the native Lua caller.
        # Every rejected or skipped comparison must leave the unused fixture
        # input absent and cannot authorize an installation.
        skipped_version_manifest = fixture / "unused version manifest.json"
        for installed in ("0.0.0", "1.9.18446744073709551615"):
            run(all_assets, True, "metadata-match-signature-unverified", current=installed)
        for installed in ("1.10.0", "1.10.1", "18446744073709551615.0.0"):
            run(all_assets, True, "not-newer", current=installed,
                manifest_path=skipped_version_manifest)
            assert not skipped_version_manifest.exists()
        for installed in ("01.9.99", "1.09.99", "1.9.099", "1.9.99-rc.1"):
            run(all_assets, True, None, current=installed,
                error="expected a canonical stable MAJOR.MINOR.PATCH",
                manifest_path=skipped_version_manifest)
            assert not skipped_version_manifest.exists()
        for installed in ("18446744073709551616.0.0", "1.18446744073709551616.0",
                          "1.9.18446744073709551616"):
            run(all_assets, True, None, current=installed,
                error="version component exceeds u64", manifest_path=skipped_version_manifest)
            assert not skipped_version_manifest.exists()
        print("DM_LUA_PREFLIGHT_VERSION_BOUNDARIES_PASS")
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
        # Both exact local byte ceilings are accepted. The one-byte-over
        # controls and 65th asset are rejected before any install authorization.
        manifest_file.write_bytes(unsigned)
        unrelated = [asset(f"ignored-{index}.txt", b"x") for index in range(61)]
        run([*all_assets, *unrelated], True, "metadata-match-signature-unverified")
        run([*all_assets, *unrelated, asset("ignored-last.txt", b"x")], True, None,
            error="expected a bounded release asset list",
            manifest_path=fixture / "не читаемый манифест.json")
        padded_manifest = unsigned + b" " * (planner.MANIFEST_LIMIT - len(unsigned))
        assert len(padded_manifest) == planner.MANIFEST_LIMIT
        bounded_assets = [asset(planner.MANIFEST, padded_manifest), signature_record, archive_record]
        manifest_file.write_bytes(padded_manifest)
        run(bounded_assets, True, "metadata-match-signature-unverified")
        manifest_file.write_bytes(padded_manifest + b" ")
        run(bounded_assets, True, None, error="metadata exceeds size limit")
        run([asset(planner.MANIFEST, padded_manifest + b" "), signature_record, archive_record],
            True, None, error="release asset metadata is inconsistent")
        manifest_file.write_bytes(unsigned)

        release_limit_file = fixture / "граница метаданных.json"
        release_exact = json.dumps({
            "tag_name": tag, "html_url": f"{origin}/tag/{tag}",
            "draft": False, "prerelease": False, "assets": all_assets,
        }).encode()
        release_exact += b" " * (planner.METADATA_LIMIT - len(release_exact))
        assert len(release_exact) == planner.METADATA_LIMIT
        try:
            release_limit_file.write_bytes(release_exact)
            run(all_assets, True, "metadata-match-signature-unverified",
                release_path=release_limit_file)
            assert release_limit_file.read_bytes() == release_exact
            release_limit_file.write_bytes(release_exact + b" ")
            run(all_assets, True, None, error="metadata exceeds size limit",
                release_path=release_limit_file)
            assert release_limit_file.read_bytes() == release_exact + b" "
        finally:
            release_limit_file.unlink()
        assert manifest_file.read_bytes() == unsigned
        print("DM_LUA_PREFLIGHT_EXACT_METADATA_LIMITS_PASS")
        # Direct native Lua shell contract: a quoted executable, Unicode
        # path + argument with spaces, exact separated streams and exit code.
        def check_shell_command(command, stdout, stderr, *, repeat=1, exit_code=7):
            def lua_bytes(value):
                # Decimal byte escapes are valid Lua and preserve UTF-8 exactly.
                return '"' + "".join(f"\\{byte:03d}" for byte in value.encode("utf-8")) + '"'
            equals = "="
            while f"]{equals}]" in command:
                equals += "="
            lua_file.write_text(
                f'local out = dm_os.exec([{equals}[{command}]{equals}])\n'
                f'assert(out.code == {exit_code}, out.code)\n'
                f'assert(out.stdout == string.rep({lua_bytes(stdout)}, {repeat}), #out.stdout)\n'
                f'assert(out.stderr == string.rep({lua_bytes(stderr)}, {repeat}), #out.stderr)\n'
                'print("DM_LUA_EXEC_QUOTING_RESULT")\n', encoding="utf-8")
            result = subprocess.run([str(dm), "lua", str(lua_file)], cwd=fixture,
                                    env=environment, capture_output=True, text=True,
                                    encoding="utf-8", timeout=8)
            assert result.returncode == 0 and not result.stderr, result
            assert result.stdout.splitlines().count("DM_LUA_EXEC_QUOTING_RESULT") == 1, result

        arg_script = fixture / "тест аргументов.py"
        arg_script.write_text(
            'import os, sys\n'
            'from pathlib import Path\n'
            'assert Path.cwd().resolve() == Path(os.environ["DM_FIXTURE_CWD"]).resolve()\n'
            'assert os.environ["DM_FIXTURE_CHILD_VALUE"] == "значение окружения"\n'
            'assert sys.argv[1:] == ["значение с пробелами", "plain"]\n'
            'sys.stdout.buffer.write(b"dm-exec-stdout")\n'
            'sys.stderr.buffer.write(b"dm-exec-stderr")\n'
            'raise SystemExit(7)\n', encoding="utf-8")
        arg_before = arg_script.read_bytes()
        try:
            args = ["-B", argument(arg_script), "значение с пробелами", "plain"]
            if os.name == "nt":
                # Intentionally exercise the quoted leading executable too.
                assert '"' not in sys.executable
                command = '"' + sys.executable + '" ' + subprocess.list2cmdline(args)
            else:
                command = shlex.join([sys.executable, *args])
            check_shell_command(command, "dm-exec-stdout", "dm-exec-stderr")
            assert arg_script.read_bytes() == arg_before
        finally:
            arg_script.unlink()

        # Keep intentional shell syntax, redirection and exit status; the
        # runtime must not treat the command string as an argv list.
        if os.name == "nt":
            check_shell_command("echo dm-shell-stdout&echo dm-shell-stderr>&2&exit /b 7",
                                "dm-shell-stdout\r\n", "dm-shell-stderr\r\n")
        else:
            check_shell_command("printf dm-shell-stdout; printf dm-shell-stderr >&2; exit 7",
                                "dm-shell-stdout", "dm-shell-stderr")
        print("DM_LUA_EXEC_QUOTING_AND_SHELL_SEMANTICS_PASS")

        # The child writes alternating blocks larger than an ordinary pipe.
        # Neither stream may be truncated/merged, or block the other stream.
        # The parent test's timeout bounds the run; this is not a dm timeout.
        stream_script = fixture / "large streams.py"
        stream_script.write_text(
            'import sys\n'
            'for _ in range(32):\n'
            '    sys.stdout.buffer.write(b"A" * 4096)\n'
            '    sys.stdout.buffer.flush()\n'
            '    sys.stderr.buffer.write(b"B" * 4096)\n'
            '    sys.stderr.buffer.flush()\n'
            'raise SystemExit(7)\n', encoding="utf-8")
        stream_before = stream_script.read_bytes()
        try:
            args = ["-B", argument(stream_script)]
            if os.name == "nt":
                command = '"' + sys.executable + '" ' + subprocess.list2cmdline(args)
            else:
                command = shlex.join([sys.executable, *args])
            check_shell_command(command, "A", "B", repeat=32 * 4096)
            assert stream_script.read_bytes() == stream_before
        finally:
            stream_script.unlink()
        print("DM_LUA_EXEC_LARGE_SEPARATE_STREAMS_PASS")

        # Successful empty output and exact Unicode on each separate stream.
        output_script = fixture / "проверка вывода.py"
        cases = [
            ("", "", 0),
            ("Привет 🧊\r\n", "Ошибка é\n", 0),
            ("", "только stderr\n", 7),
            ("только stdout\r\n", "", 7),
        ]
        try:
            for stdout, stderr, exit_code in cases:
                output_script.write_text(
                    'import sys\n'
                    f'sys.stdout.buffer.write({stdout.encode("utf-8")!r})\n'
                    f'sys.stderr.buffer.write({stderr.encode("utf-8")!r})\n'
                    f'raise SystemExit({exit_code})\n', encoding="utf-8")
                before = output_script.read_bytes()
                args = ["-B", argument(output_script)]
                if os.name == "nt":
                    command = '"' + sys.executable + '" ' + subprocess.list2cmdline(args)
                else:
                    command = shlex.join([sys.executable, *args])
                check_shell_command(command, stdout, stderr, exit_code=exit_code)
                assert output_script.read_bytes() == before
        finally:
            output_script.unlink(missing_ok=True)
        print("DM_LUA_EXEC_UNICODE_EMPTY_STREAMS_PASS")

        # A syntax-only run must not execute a valid script, even when its
        # first statement has an observable effect inside this fixture.
        dry_script = fixture / "syntax-only.lua"
        marker = fixture / "syntax-only-marker.txt"
        valid = ('local f = assert(io.open("syntax-only-marker.txt", "wb"))\n'
                 'assert(f:write("fixture-only"))\n'
                 'assert(f:close())\n')
        def check_lua_cli(path, *, dry_run, succeeds):
            args = [str(dm), "lua"]
            if dry_run:
                args.append("--dry-run")
            args.append(str(path))
            result = subprocess.run(args, cwd=fixture, env=environment,
                                    capture_output=True, text=True, encoding="utf-8",
                                    timeout=8)
            assert (result.returncode == 0) == succeeds, result
            return result
        try:
            dry_script.write_text(valid, encoding="utf-8")
            before = dry_script.read_bytes()
            check_lua_cli(dry_script, dry_run=True, succeeds=True)
            assert not marker.exists() and dry_script.read_bytes() == before
            check_lua_cli(dry_script, dry_run=False, succeeds=True)
            assert marker.read_bytes() == b"fixture-only"
            assert dry_script.read_bytes() == before
            marker.unlink()
            dry_script.write_text(valid + "local =\n", encoding="utf-8")
            before = dry_script.read_bytes()
            for dry_run in (True, False):
                check_lua_cli(dry_script, dry_run=dry_run, succeeds=False)
                assert not marker.exists() and dry_script.read_bytes() == before
            dry_script.unlink()
            for dry_run in (True, False):
                check_lua_cli(dry_script, dry_run=dry_run, succeeds=False)
                assert not dry_script.exists() and not marker.exists()
        finally:
            dry_script.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)
        print("DM_LUA_SYNTAX_ONLY_NO_EXECUTION_PASS")

        if relative_mode:
            # The documented example must run through the real CLI, including
            # from an owned directory with spaces and Cyrillic. Its literal
            # filenames allow the same invocation on both platform shells.
            example_root = fixture / "example"
            example_root.mkdir()
            scripts = example_root / "scripts"
            scripts.mkdir()
            for source in local_scripts.iterdir():
                shutil.copyfile(source, scripts / source.name)
            example = example_root / "release_preflight_metadata.lua"
            source = Path(__file__).resolve().parent.parent / "examples/lua-scripts/release_preflight_metadata.lua"
            shutil.copyfile(source, example)
            example_release = example_root / "release.json"
            example_manifest = example_root / "manifest.json"
            example_release.write_text(json.dumps({"tag_name": tag, "html_url": f"{origin}/tag/{tag}",
                "draft": False, "prerelease": False, "assets": all_assets}), encoding="utf-8")
            example_manifest.write_bytes(unsigned)
            example_env = dict(environment)
            example_env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + environment.get("PATH", "")
            assert Path(shutil.which("python", path=example_env["PATH"])).resolve() == Path(sys.executable).resolve()
            saved_release, saved_manifest = example_release.read_bytes(), example_manifest.read_bytes()
            result = subprocess.run([str(dm), "lua", str(example)], cwd=example_root,
                env=example_env, capture_output=True, text=True, encoding="utf-8", timeout=8)
            assert result.returncode == 0 and not result.stderr, result
            reports = [line.removeprefix("RELEASE_PREFLIGHT_RESULT ") for line in result.stdout.splitlines()
                       if line.startswith("RELEASE_PREFLIGHT_RESULT ")]
            assert len(reports) == 1 and json.loads(reports[0]) == {"status": "metadata-match-signature-unverified", "install_authorized": False}, result
            assert example_release.read_bytes() == saved_release and example_manifest.read_bytes() == saved_manifest
            # A missing local input must not yield successful Lua output.
            example_manifest.unlink()
            failed = subprocess.run([str(dm), "lua", str(example)], cwd=example_root,
                env=example_env, capture_output=True, text=True, encoding="utf-8", timeout=8)
            assert failed.returncode != 0 and "Offline release preflight failed (exit 2)" in failed.stderr, failed
            assert example_release.read_bytes() == saved_release and not example_manifest.exists()
            assert not any(line.startswith("RELEASE_PREFLIGHT_RESULT ") for line in failed.stdout.splitlines())
            # An ordinary skipped release is a successful report, not a failed
            # preflight and never authorization to install. The example must
            # not require a local manifest for these unselected releases.
            for skip_tag, is_draft, is_prerelease, expected in [
                ("v1.0.0", False, False, "not-newer"),
                ("v0.99.0", False, False, "not-newer"),
                (tag, True, False, "not-a-stable-release"),
                (tag, False, True, "not-a-stable-release"),
            ]:
                skip_bytes = json.dumps({
                    "tag_name": skip_tag, "html_url": f"{origin}/tag/{skip_tag}",
                    "draft": is_draft, "prerelease": is_prerelease, "assets": [],
                }).encode("utf-8")
                example_release.write_bytes(skip_bytes)
                skipped = subprocess.run([str(dm), "lua", str(example)], cwd=example_root,
                    env=example_env, capture_output=True, text=True, encoding="utf-8", timeout=8)
                assert skipped.returncode == 0 and not skipped.stderr, skipped
                reports = [line.removeprefix("RELEASE_PREFLIGHT_RESULT ") for line in skipped.stdout.splitlines()
                           if line.startswith("RELEASE_PREFLIGHT_RESULT ")]
                assert len(reports) == 1 and json.loads(reports[0]) == {
                    "status": expected, "install_authorized": False,
                }, skipped
                assert example_release.read_bytes() == skip_bytes and not example_manifest.exists()
            example_release.write_bytes(saved_release)
            assert example_release.read_bytes() == saved_release
            assert {p.name for p in example_root.iterdir()} == {"scripts", example.name, example_release.name}
            shutil.rmtree(example_root)
            print("DM_LUA_DOCUMENTED_METADATA_EXAMPLE_PASS")
            print("DM_LUA_DOCUMENTED_METADATA_SKIP_PASS")
            manifest_file.write_bytes(unsigned)
            run(all_assets, True, None, error="release metadata must be a regular file",
                release_path=home)
            run(all_assets, True, None, error="manifest must be a regular file",
                manifest_path=home)
            run(all_assets, True, "metadata-match-signature-unverified")
            assert manifest_file.read_bytes() == unsigned
            assert not list(home.iterdir())
            assert {p.name for p in fixture.iterdir()} == {
                home.name, release_file.name, manifest_file.name, lua_file.name, local_scripts.name,
            }
            assert {p.name for p in local_scripts.iterdir()} == {
                "release_update_plan.py", "release_manifest_signature.py", "release_preflight_io.py",
            }
            for p in local_scripts.iterdir():
                assert p.read_bytes() == (Path(planner.__file__).parent / p.name).read_bytes()
            print("DM_LUA_NATIVE_METADATA_PREFLIGHT_PASS")
            if metadata_only:
                return
        # A genuine one-use Ed25519 signature, exposed to Lua only through
        # the same offline CLI. The payload is data, never executed or extracted.
        manifest_file.write_bytes(unsigned)
        private = fixture / "одноразовый.pem"
        public = fixture / "открытый.der"
        signature = fixture / "подпись.sig"
        package_file = fixture / "тестовый пакет.zip"
        package_file.write_bytes(package)
        if windows_signed:
            # GitHub's Windows image installs its checksum-verified OpenSSL
            # package in ProgramFiles/OpenSSL; use that exact existing native
            # binary, not a downloaded tool, shim or alternative PATH hit.
            assert os.environ.get("GITHUB_ACTIONS") == "true"
            assert os.environ.get("RUNNER_OS") == "Windows"
            assert os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            program_files = os.environ.get("ProgramFiles")
            assert program_files, "the hosted Windows ProgramFiles directory is unavailable"
            expected = Path(program_files) / "OpenSSL" / "bin" / "openssl.exe"
            assert expected.is_file(), "the hosted Windows image OpenSSL 3 executable is missing"
            openssl = expected.resolve(strict=True)
            assert openssl == expected and not (
                expected.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            ), "expected the installed OpenSSL executable, not a redirected path"
            environment["PATH"] = str(openssl.parent) + os.pathsep + environment["PATH"]
            located = shutil.which("openssl", path=environment["PATH"])
            assert located is not None and Path(located).resolve() == openssl
            located_python = shutil.which(python, path=environment["PATH"])
            assert located_python is not None and Path(located_python).resolve() == Path(sys.executable).resolve()
            reported = subprocess.run([str(openssl), "version"], check=True,
                                      capture_output=True, timeout=5, cwd=fixture, env=environment)
            assert reported.stdout.startswith(b"OpenSSL 3."), "the signed smoke requires OpenSSL 3"
            print("DM_LUA_WINDOWS_IMAGE_OPENSSL3_SHA256 " + hashlib.sha256(openssl.read_bytes()).hexdigest())
            # Use ASCII relative filenames for only the external key-generation
            # commands; some Windows OpenSSL builds have filename encoding
            # limitations. The manifest, public key, signature and package
            # passed through the real Lua planner are still Cyrillic names in
            # the same Unicode/space fixture, including its verification TEMP.
            with TemporaryDirectory(prefix="signing-", dir=fixture) as staging:
                signing = Path(staging)
                (signing / "manifest.json").write_bytes(manifest_file.read_bytes())
                for command in (
                    ("genpkey", "-algorithm", "Ed25519", "-out", "private.pem"),
                    ("pkey", "-in", "private.pem", "-pubout", "-outform", "DER", "-out", "public.der"),
                    ("pkeyutl", "-sign", "-rawin", "-inkey", "private.pem", "-in", "manifest.json", "-out", "signature.bin"),
                ):
                    subprocess.run([str(openssl), *command], check=True, capture_output=True,
                                   timeout=5, cwd=signing, env=environment)
                (signing / "private.pem").unlink()
                assert (signing / "manifest.json").read_bytes() == unsigned
                # Same public verification bytes, same pinned executable and
                # cwd, differing only in relative vs absolute input names.
                # This diagnostic cannot replace the actual Lua planner.
                snapshots = {name: (signing / name).read_bytes()
                             for name in ("public.der", "manifest.json", "signature.bin")}

                def direct_verify(relative):
                    def name(value):
                        return value if relative else str(signing / value)

                    return subprocess.run([
                        str(openssl), "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER",
                        "-inkey", name("public.der"), "-sigfile", name("signature.bin"),
                        "-in", name("manifest.json"),
                    ], check=False, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, timeout=5, cwd=signing, env=environment).returncode

                relative_status = direct_verify(True)
                absolute_status = direct_verify(False)
                print(f"DM_LUA_WINDOWS_OPENSSL_PATH_CONTROL relative={relative_status} absolute={absolute_status}")
                assert relative_status == 0, "direct relative verification did not accept the signed fixture"
                for name, content in snapshots.items():
                    assert (signing / name).read_bytes() == content
                public.write_bytes(snapshots["public.der"])
                signature.write_bytes(snapshots["signature.bin"])
        else:
            openssl = shutil.which("openssl")
            assert openssl is not None, "the signed test requires OpenSSL"
            for command in (
                ("genpkey", "-algorithm", "Ed25519", "-out", private),
                ("pkey", "-in", private, "-pubout", "-outform", "DER", "-out", public),
                ("pkeyutl", "-sign", "-rawin", "-inkey", private, "-in", manifest_file, "-out", signature),
            ):
                subprocess.run([openssl, *map(str, command)], check=True, capture_output=True,
                               timeout=5, cwd=fixture, env=environment)
            private.unlink()
        signed_bytes, public_bytes = signature.read_bytes(), public.read_bytes()
        pin = hashlib.sha256(public_bytes).hexdigest()
        authenticated_assets = [manifest, asset(planner.SIGNATURE, signed_bytes), archive_record]
        flags = ("--signature", signature, "--public-key", public, "--public-key-sha256", pin)
        # The offline preflight must not select a downgrade, reinstall,
        # select a nonstable release, or fall back to another target.
        # All authentication flags are syntactically complete, but these
        # fixture-owned paths do not exist. A skip must precede every read,
        # including the signed manifest and local package.
        skipped_manifest = fixture / "не выбранный манифест.json"
        skipped_signature = fixture / "не выбранная подпись.sig"
        skipped_public = fixture / "не выбранный ключ.der"
        skipped_package = fixture / "не выбранный пакет.zip"
        skipped_paths = (skipped_manifest, skipped_signature, skipped_public, skipped_package)
        skipped_flags = ("--signature", skipped_signature, "--public-key", skipped_public,
                         "--public-key-sha256", pin, "--package", skipped_package)
        for expected, changed in (
            ("not-newer", {"current": version}),
            ("not-newer", {"current": "1.10.1"}),
            ("not-a-stable-release", {"draft": True}),
            ("not-a-stable-release", {"prerelease": True}),
            ("unsupported-target", {"selected_target": "x86_64-unknown-linux-gnu"}),
        ):
            assert not any(path.exists() for path in skipped_paths)
            run(authenticated_assets, True, expected, manifest_path=skipped_manifest,
                extra=skipped_flags, **changed)
            assert not any(path.exists() for path in skipped_paths)
            assert manifest_file.read_bytes() == unsigned
            assert signature.read_bytes() == signed_bytes and public.read_bytes() == public_bytes
            assert package_file.read_bytes() == package
        # A duplicated or invalid record must be rejected before the planner
        # tries to read any of the missing local authentication inputs. Both
        # copies of each duplicate are intentionally identical.
        for index, record in enumerate(authenticated_assets):
            assert not any(path.exists() for path in skipped_paths)
            run([*authenticated_assets, dict(record)], True, None,
                error="ambiguous release asset", manifest_path=skipped_manifest,
                extra=skipped_flags)
            inconsistent = list(authenticated_assets)
            inconsistent[index] = dict(record, state="new")
            run(inconsistent, True, None, error="release asset metadata is inconsistent",
                manifest_path=skipped_manifest, extra=skipped_flags)
            assert not any(path.exists() for path in skipped_paths)
            assert manifest_file.read_bytes() == unsigned
            assert signature.read_bytes() == signed_bytes and public.read_bytes() == public_bytes
            assert package_file.read_bytes() == package
        # The archive description is also bound to the saved manifest before
        # either the missing signature or the missing package can be consumed.
        incorrect_archive = dict(archive_record, digest="sha256:" + "0" * 64)
        run([manifest, authenticated_assets[1], incorrect_archive], True, None,
            error="manifest package metadata does not match release asset",
            extra=skipped_flags)
        assert not any(path.exists() for path in skipped_paths)
        print("DM_LUA_SIGNED_ASSET_SELECTION_FAIL_CLOSED_PASS")
        # Existing authenticated positive stages still run on the original
        # signed bytes immediately after the skipped release checks.
        run(authenticated_assets, True, "metadata-match-signature-verified", extra=flags)
        run(authenticated_assets, True, "signed-manifest-package-bytes-verified",
            extra=(*flags, "--package", package_file))
        assert package_file.read_bytes() == package
        run(authenticated_assets, True, "signed-manifest-package-layout-verified",
            extra=(*flags, "--package", package_file, "--inspect-package-layout"))
        assert package_file.read_bytes() == package
        print("DM_LUA_SIGNED_PACKAGE_LAYOUT_PASS")
        # Ordinary independently signed archives distinguish verified bytes
        # from the optional Windows packaging contract. Use only harmless
        # fixture content and a separate disposable key, never extract it.
        with TemporaryDirectory(prefix="layout-contract-", dir=fixture) as staging:
            directory = Path(staging)
            local_manifest = directory / "manifest.json"
            local_key = directory / "public.der"
            local_signature = directory / "signature.bin"
            local_package = directory / "package.zip"
            for command in (
                ("genpkey", "-algorithm", "Ed25519", "-out", "private.pem"),
                ("pkey", "-in", "private.pem", "-pubout", "-outform", "DER", "-out", "public.der"),
            ):
                subprocess.run([str(openssl), *command], check=True, capture_output=True,
                               timeout=5, cwd=directory, env=environment)
            local_pin = hashlib.sha256(local_key.read_bytes()).hexdigest()
            local_flags = ("--signature", local_signature, "--public-key", local_key,
                           "--public-key-sha256", local_pin, "--package", local_package)
            for name, content, expected_error in (
                ("dm.exe", b"ordinary fixture data", None),
                ("notes.txt", b"ordinary fixture data", "expected exactly one root dm.exe package entry"),
                ("dm.exe", b"", "package executable size exceeds layout limit"),
            ):
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_STORED) as signed_zip:
                    signed_zip.writestr(name, content)
                archive_bytes = buffer.getvalue()
                manifest_bytes = json.dumps({"schema": 1, "version": version, "packages": {
                    target: {"name": archive, "size": len(archive_bytes),
                             "sha256": hashlib.sha256(archive_bytes).hexdigest()},
                }}).encode()
                local_package.write_bytes(archive_bytes)
                local_manifest.write_bytes(manifest_bytes)
                subprocess.run([str(openssl), "pkeyutl", "-sign", "-rawin", "-inkey",
                                "private.pem", "-in", "manifest.json", "-out", "signature.bin"],
                               check=True, capture_output=True, timeout=5,
                               cwd=directory, env=environment)
                local_assets = [asset(planner.MANIFEST, manifest_bytes),
                                asset(planner.SIGNATURE, local_signature.read_bytes()),
                                asset(archive, archive_bytes)]
                before = {p.name: p.read_bytes() for p in directory.iterdir()}
                run(local_assets, True, "signed-manifest-package-bytes-verified",
                    manifest_path=local_manifest, extra=local_flags)
                run(local_assets, True,
                    "signed-manifest-package-layout-verified" if expected_error is None else None,
                    error=expected_error, manifest_path=local_manifest,
                    extra=(*local_flags, "--inspect-package-layout"))
                assert {p.name: p.read_bytes() for p in directory.iterdir()} == before
            (directory / "private.pem").unlink()
        run(authenticated_assets, True, "signed-manifest-package-layout-verified",
            extra=(*flags, "--package", package_file, "--inspect-package-layout"))
        print("DM_LUA_SIGNED_ORDINARY_LAYOUT_CONTRACT_PASS")
        # A release asset digest checks storage integrity, not authenticity.
        # Bind the altered manifest/signature to otherwise matching synthetic
        # metadata and ensure the pinned key still rejects them before any
        # package read. The JSON is semantically equal and the length is exact.
        absent_package = fixture / "не читаемый пакет.zip"
        assert len(respaced) == len(unsigned) and json.loads(respaced) == json.loads(unsigned)
        changed_signature = bytes([signed_bytes[0] ^ 1]) + signed_bytes[1:]
        for path, original, changed, assets in (
            (manifest_file, unsigned, respaced,
             [asset(planner.MANIFEST, respaced), authenticated_assets[1], archive_record]),
            (signature, signed_bytes, changed_signature,
             [manifest, asset(planner.SIGNATURE, changed_signature), archive_record]),
        ):
            assert len(changed) == len(original) and changed != original
            assert not absent_package.exists()
            try:
                path.write_bytes(changed)
                run(assets, True, None, error="Ed25519 signature verification failed",
                    extra=(*flags, "--package", absent_package))
                assert path.read_bytes() == changed and not absent_package.exists()
                assert public.read_bytes() == public_bytes and package_file.read_bytes() == package
            finally:
                path.write_bytes(original)
            assert manifest_file.read_bytes() == unsigned and signature.read_bytes() == signed_bytes
            run(authenticated_assets, True, "signed-manifest-package-bytes-verified",
                extra=(*flags, "--package", package_file))
        print("DM_LUA_SIGNED_EXACT_BYTES_AUTHENTICITY_PASS")
        damaged = package[:-1] + bytes([package[-1] ^ 1])
        assert len(damaged) == len(package)
        package_file.write_bytes(damaged)
        run(authenticated_assets, True, None,
            error="package SHA-256 does not match signed manifest",
            extra=(*flags, "--package", package_file))
        assert package_file.read_bytes() == damaged
        run(authenticated_assets, True, None,
            error="package SHA-256 does not match signed manifest",
            extra=(*flags, "--package", package_file, "--inspect-package-layout"))
        assert package_file.read_bytes() == damaged
        # Size mismatch is distinct from a same-length digest mismatch.
        # Neither an interrupted (short) save nor a trailing newline may
        # satisfy the signed package length. The authenticated manifest and
        # bytes of each ordinary local fixture must remain unchanged.
        for resized in (package[:-1], package + b"\n"):
            package_file.write_bytes(resized)
            run(authenticated_assets, True, None,
                error="package size does not match signed manifest",
                extra=(*flags, "--package", package_file))
            assert package_file.read_bytes() == resized
            assert signature.read_bytes() == signed_bytes and public.read_bytes() == public_bytes
        # The existing later negative scenarios expect the same-length
        # damaged fixture, and already verify recovery with the original.
        package_file.write_bytes(damaged)
        # A different independently expected key digest must fail before a
        # nonexistent package is read. No installation action is possible.
        missing = fixture / "missing.zip"
        run(authenticated_assets, True, None, error="public-key fingerprint mismatch",
            extra=(*flags[:-1], ("0" if pin[0] != "0" else "1") + pin[1:],
                   "--package", missing))
        assert not missing.exists()
        # A directory is never accepted as saved metadata, signature, key or
        # archive. Run the same real Lua entry point against fixture-owned paths.
        run(authenticated_assets, True, None, error="release metadata must be a regular file",
            release_path=home, extra=flags)
        run(authenticated_assets, True, None, error="manifest must be a regular file",
            manifest_path=home, extra=flags)
        run(authenticated_assets, True, None, error="signature must be a regular file",
            extra=("--signature", home, *flags[2:]))
        run(authenticated_assets, True, None, error="public key must be a regular file",
            extra=(*flags[:2], "--public-key", home, *flags[4:]))
        run(authenticated_assets, True, None, error="package must be a regular file",
            extra=(*flags, "--package", home))
        if not windows_signed:
            # A named pipe is an ordinary non-regular filesystem input. No
            # writer or reader is started; every actual Lua call must terminate
            # under its existing eight-second bound instead of waiting for data.
            pipe = fixture / "именованный канал"
            os.mkfifo(pipe, 0o600)
            try:
                run(authenticated_assets, True, None, error="release metadata must be a regular file",
                    release_path=pipe, extra=flags)
                run(authenticated_assets, True, None, error="manifest must be a regular file",
                    manifest_path=pipe, extra=flags)
                run(authenticated_assets, True, None, error="signature must be a regular file",
                    extra=("--signature", pipe, *flags[2:]))
                run(authenticated_assets, True, None, error="public key must be a regular file",
                    extra=(*flags[:2], "--public-key", pipe, *flags[4:]))
                run(authenticated_assets, True, None, error="package must be a regular file",
                    extra=(*flags, "--package", pipe))
                assert stat.S_ISFIFO(pipe.stat().st_mode)
            finally:
                pipe.unlink()
        # A subsequent valid invocation must still work, and must still
        # carry no install authorization.
        assert package_file.read_bytes() == damaged
        package_file.write_bytes(package)
        run(authenticated_assets, True, "signed-manifest-package-bytes-verified",
            extra=(*flags, "--package", package_file))
        assert package_file.read_bytes() == package
        assert signature.read_bytes() == signed_bytes and public.read_bytes() == public_bytes
        assert not private.exists() and not list(home.iterdir())
        expected_names = {
            home.name, release_file.name, manifest_file.name, lua_file.name,
            public.name, signature.name, package_file.name,
        }
        if relative_mode:
            expected_names.add(local_scripts.name)
            assert {p.name for p in local_scripts.iterdir()} == {
                "release_update_plan.py", "release_manifest_signature.py", "release_preflight_io.py",
            }
            for p in local_scripts.iterdir():
                assert p.read_bytes() == (Path(planner.__file__).parent / p.name).read_bytes()
        assert {x.name for x in fixture.iterdir()} == expected_names
    print("DM_LUA_OFFLINE_PREFLIGHT_ASSET_STAGES_PASS")
    print("DM_LUA_OFFLINE_MANIFEST_TARGET_AND_BYTES_PASS")
    print("DM_LUA_SIGNED_PACKAGE_PRECHECK_PASS")
    print("DM_LUA_SIGNED_NON_DOWNGRADE_SKIP_PASS")
    print("DM_LUA_REGULAR_PREFLIGHT_INPUTS_PASS")
    if not windows_signed:
        print("DM_LUA_PREFLIGHT_FIFO_REJECT_PASS")
    else:
        print("DM_LUA_NATIVE_WINDOWS_SIGNED_PACKAGE_PREFLIGHT_PASS")
    print("DM_LUA_SIGNED_PACKAGE_LENGTH_REJECT_PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dm", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--metadata-only", action="store_true")
    mode.add_argument("--windows-signed", action="store_true")
    args = parser.parse_args()
    check(args.dm.resolve(strict=True), args.metadata_only, args.windows_signed)
