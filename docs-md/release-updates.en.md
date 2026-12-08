# Dev Manager release verification

Automatic updates are not enabled. `dm update` still updates the project's
Git repositories, not the Dev Manager executable.

The release policy selects a newer stable tag and the official release's
unique manifest, detached signature and target-specific archive. Offline
verification accepts the original JSON bytes (1 byte to 32 KiB), the raw
64-byte Ed25519 signature, and a trusted 32-byte public key supplied by the
caller. Neither the manifest nor the release can choose its own trust root.
There is no production key wired into the CLI.

Schema 1 requires the repository `Nopass0/dev_manager`, the selected release
tag and an `archives` list. Each entry contains `name`, `size` and
`sha256`. Names must match the built-in target list and are unique. Size must
be positive, at most 128 MiB and match the selected asset's advertised size.
The digest is exactly 64 lowercase hexadecimal characters. Unknown or
duplicate fields are rejected. Any change to the raw JSON after signing,
including whitespace, invalidates the signature.

A successful result describes the expected archive length and SHA-256. It
does not verify, download, extract, run or install the archive.
