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

`metadata-match-signature-unverified` means metadata agrees, not that it can
be trusted. The command **always** reports `install_authorized: false`. It
does not verify signature bytes, read or extract a package, open a network
connection, or change PATH. Invalid inputs exit 2. A pinned public key, actual
signature and archive verification, and installation/rollback are separate
steps; no release is published by this tool.

Run the synthetic checks with `python -B -m unittest discover -s scripts -p test_release_update_plan.py`.
