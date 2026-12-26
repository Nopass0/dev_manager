# Release update preflight

Automatic updates are **off**. `dm update` still updates projects, not the
Dev Manager binary. [Issue #2](https://github.com/Nopass0/dev_manager/issues/2)
tracks the updater.

Maintainers can check saved JSON without downloading a binary or modifying an
installation. Save the public [GitHub release response](https://docs.github.com/en/rest/releases/releases#get-the-latest-release)
for `Nopass0/dev_manager` and, if present, the manifest from that same tag:

```sh
python scripts/release_update_plan.py --release release.json --manifest manifest.json --current 1.0.0 --target x86_64-pc-windows-msvc
```

Use the installed version without `v`. This checks the one supplied release; it
does not search old tags. It skips drafts, prereleases, and equal or older versions.
Omit `--manifest` to check version and asset presence alone. Only the Windows
x86-64 MSVC package is in the pilot allowlist. Linux/macOS builds and CI artifacts
are not eligible. An absent asset never falls back to source archives.

The proposed manifest is UTF-8 JSON with schema `1`, a three-field stable
`version` without `v`, and a `packages` object keyed by the exact Rust target.
A package entry contains `name`, positive byte `size`, and lowercase hex
`sha256`. The expected manifest and detached signature asset names are
`dm-update-manifest-v1.json` and `dm-update-manifest-v1.json.sig`. The preflight
checks the downloaded manifest's bytes against saved metadata and compares
the package record with the release's SHA-256 and size.

## Lua example (metadata only)

From the repository root, check `python --version`, save `release.json`
and `manifest.json`, replace `1.0.0` with your actual installed stable
version in the [Lua example](../../examples/lua-scripts/release_preflight_metadata.lua), and run:

```sh
dm lua examples/lua-scripts/release_preflight_metadata.lua
```

The `RELEASE_PREFLIGHT_RESULT` line contains the JSON status with `install_authorized: false`.
A rejected preflight makes the Lua command fail; it never turns rejection
into a successful installation. Its command is literal, with no fields
from the saved JSON interpolated into the shell. Nothing is downloaded or installed.

## Optional signature verification

`metadata-match-signature-unverified` means only that metadata agrees. For
signature verification, add the following options to the command above:

```text
--signature manifest.sig --public-key trusted.der --public-key-sha256 <trusted-lowercase-sha256>
```

Use OpenSSL 3.x from a trusted installation. The signature is a raw 64-byte
Ed25519 signature over the **exact** manifest file, including line endings.
Obtain the Ed25519 DER SubjectPublicKeyInfo public key and its SHA-256 pin
through an independent trusted channel, not from the release being checked.
The release's own signature hash only checks that the saved file matches its
asset record. The pinned key performs the separate authenticity check.

On success, the status is `metadata-match-signature-verified` and
**`install_authorized` remains `false`**. A bad pin, altered bytes, missing
verifier, or bad signature exits 2. There is no bundled production key.

## Optional check of saved package bytes

After providing the signature and trusted key above, add
`--package ./dm-x86_64-pc-windows-msvc.zip` to verify a local regular file.
Only after the manifest is authenticated, the script streams the file and
checks its exact size and SHA-256 against the signed record. A mismatch exits 2.
When both checks pass the status is `signed-manifest-package-bytes-verified`;
`install_authorized` remains `false`. By default the check does not inspect ZIP
entries. It never unpacks, downloads, executes, installs, rolls back, changes
PATH, or publishes.
The updater remains off. With complete verification flags, an equal or older version, an unsupported target, or a draft release returns its skip status before reading the saved manifest, key, signature, or local package.

For the optional Windows package layout check, add
`--inspect-package-layout` alongside `--package`. It is only available after
manifest authentication and the package size/hash check. It inspects the
same verified in-memory byte snapshot (bounded to 128 MiB), not a reopened
path. The archive must contain exactly one nonempty regular root entry named
`dm.exe`, using stored or deflate compression; its uncompressed size is
bounded to 128 MiB and its complete stream is read to confirm the declared
length and ZIP CRC. No entry is extracted or executed. Success returns
`signed-manifest-package-layout-verified` with `install_authorized: false`.
This confirms archive layout, not PE validity, publisher identity beyond
the supplied pin, install permissions, rollback, or an updater release.


To check both stages with disposable test keys:
`python -B -m unittest discover -s scripts -p 'test_release_*.py'`.

The Linux CLI smoke also exercises the offline stages through `dm lua`, with
synthetic metadata and no package, signature or key files. A missing asset is
reported before reading the local manifest. Omitting the saved manifest gives
`manifest-not-provided`; matching metadata remains unverified and never
authorizes installation. Run it with
`python -B scripts/test-release-preflight-lua.py target/debug/dm`.

The same check distinguishes a missing target in a saved manifest from byte mismatch: the former returns `missing-manifest-target`; the latter exits 2 even if the JSON content and file size are unchanged.

The Linux `dm lua` test also uses a disposable Ed25519 signature to verify a synthetic package and reject same-size changed bytes. It separately rejects a one-byte truncation and an appended newline by the signed length, distinguishes this from digest mismatch, then verifies the original bytes again. A wrong trusted key fingerprint is rejected before reading a missing package. No package or key is installed; `install_authorized` remains `false`.

All saved inputs (release metadata, manifest, signature, public key, and package) must be regular files. The verifier checks the file type before opening and rechecks the opened descriptor. The Linux Lua smoke rejects directories and named pipes in all five input positions within the existing child-process timeout. No pipe writer is started. A subsequent valid local package still verifies with no installation authorization.

The separate metadata-only native Lua smoke is configured for both Windows and Linux CI. It uses a disposable Unicode path, tests seven metadata stages, rejects directory inputs for the saved release and manifest, and checks recovery and unchanged fixture bytes. Run `python -B scripts/test-release-preflight-lua.py target/debug/dm.exe --metadata-only` on Windows (use `dm` on Linux). This subset does not check signatures or named pipes; the full signed Linux scenario remains separate. Every status keeps `install_authorized: false`.

The Windows hosted-runner signed subset can also be requested with `python -B scripts/test-release-preflight-lua.py target/debug/dm.exe --windows-signed`. It requires the existing runner-image OpenSSL 3 executable; no tool is downloaded by the test. It adds one-use signature and package-byte verification and negative cases to the metadata fixture while keeping actual Unicode/space arguments. It does not exercise FIFO or authorize installation; check the current CI for the Windows result.

The verifier copies the already checked key, manifest and signature bytes into its private temporary directory. It selects the existing OpenSSL executable before setting that directory as the child working directory, then passes fixed relative input names. This preserves the pinned fingerprint, exact bytes and timeout while avoiding absolute non-ASCII input filenames in the OpenSSL command.

The signed native Lua scenario also checks the independent authenticity boundary: an equal-length, semantically identical respaced manifest and an equal-length changed signature are rejected even when the saved release metadata matches the altered bytes. The missing local package is not read, the original inputs are restored, and valid verification succeeds again. This remains an offline fixture, not installation authorization.

The signed native Lua fixture also rejects identical duplicate release assets and non-uploaded records for each of the manifest, signature and archive, before reading the absent local authentication inputs. An inconsistent archive digest is rejected against the saved manifest before reading the absent signature or package. The original signed package is then verified again; no install authorization is granted.

The native Lua metadata fixture also confirms the exact limits: 64 release assets, a 16 KiB manifest, and 256 KiB of saved release JSON are accepted when otherwise valid. A 65th asset and one byte beyond each file limit are rejected without reading an unselected manifest or granting installation authority. The positive cases still return `install_authorized: false`; input bytes remain unchanged.

The native Lua fixture additionally checks twelve stable-version boundary decisions: numeric ordering with a maximum u64 patch component, equal or newer installed versions, noncanonical spelling, and overflow in each version component. Skipped or rejected comparisons leave the unused local manifest absent. Successful preflight decisions are still offline and never authorize installation.

The native signed Lua fixture checks the optional layout using synthetic
data under the expected ZIP entry, then verifies that changed package bytes
are rejected before layout inspection. It never creates or runs a binary.

The signed native Lua fixture also checks ordinary stored ZIPs signed with a
separate disposable key. Verified bytes alone accept the synthetic archives;
optional layout inspection accepts a nonempty root `dm.exe` and rejects an
unrelated text entry or empty executable entry. It checks all saved inputs
remain unchanged and repeats the original valid package check. Installation
remains unauthorized and no executable is extracted.

The documented Lua example returns a successful, non-installing JSON report for an equal or older release (not-newer) and for a draft or prerelease (not-a-stable-release), without requiring a saved manifest. The native fixture checks all four skip cases and confirms the inputs remain unchanged.

The native Lua smoke checks that the child inherits the working directory
and a Unicode environment value, and captures 128 KiB each of alternating
stdout and stderr without merging or truncation, preserving exit code 7.
Four additional cases check successful empty output, exact UTF-8 (Cyrillic,
emoji, CRLF), and an empty stdout or stderr with exit code 7.
The native CLI also checks that syntax-only Lua does not write a fixture marker,
that normal execution does write it, and that malformed or missing scripts
fail without executing or creating the marker in either mode.
The eight-second watchdog belongs to the test harness; it does not add a
timeout to `dm_os.exec`. Check current CI for the platform results.
