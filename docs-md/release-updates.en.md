# Dev Manager release verification

Automatic updates are not enabled. `dm update` still updates the project's
Git repositories, not the Dev Manager executable.

The release policy selects a newer stable tag and the official release's
unique manifest, detached signature and target-specific archive. Offline
verification accepts the original JSON bytes (1 byte to 32 KiB), the raw
64-byte Ed25519 signature, and a trusted 32-byte public key supplied by the
caller. Neither the manifest nor the release can choose its own trust root.
There is no production key wired into the CLI.

The [inspected Linux CI artifact](https://github.com/Nopass0/dev_manager/actions/runs/48226012643)
had `musl` in its name, but its ELF requests the GNU loader and links
against glibc. It is not a musl-compatible artifact. Before publishing a
Linux archive, verify that its ABI, name and signature agree. The updater
does not fall back to a different ABI.

The offline list planner considers up to 64 official release records and
selects the highest newer stable version regardless of their order. If that
version lacks a required asset or appears twice, it returns no review plan
rather than falling back to an intermediate version. The advertised signature
must have exactly 64 bytes; a text-encoded signature is not eligible. This
is only a size check, not signature verification. The planner makes no requests
to GitHub and does not activate the updater.

The offline GitHub REST adapter accepts a complete listing of at most 256 KiB
of uncompressed JSON, 64 releases and 64 assets per release. It reads the
published tag, draft/prerelease flags, and asset name, size and state from the
[official response format](https://docs.github.com/en/rest/releases/releases#list-releases).
Only uploaded assets can satisfy the plan. URL fields from the listing are
ignored. The caller must establish the official source and completeness;
a known partial or unchecked listing is rejected before choosing a version.
There is no network client, pagination fetch, download or installation.

## GNU/Linux archive runtime dependencies

The archive contains `dm`, not its system libraries. The tested x86-64 build
links to `libxdo.so.3`, `libxcb.so.1` and `libdbus-1.so.3` in addition to the GNU
system libraries. Use your distribution’s packages. On Debian 13 they are
`libxdo3`, `libxcb1` and `libdbus-1-3`. A missing library blocks even
`dm --version`, whether or not you use desktop automation.

The [exact CI archive](https://github.com/Nopass0/dev_manager/actions/runs/48789069453)
failed to start on Debian 13 without `libxdo.so.3`. With the Debian libraries,
`dm --version` and the packaged Lua smoke passed without installing Dev
Manager. This did not test graphical input, minimum glibc compatibility or
automatic updates.

The GNU/Linux CI archive checked on December 11, 2026 also requires the
`GLIBC_2.39` symbol version. The Debian 12 loader (glibc 2.36) refuses to start
that archive even with the desktop libraries present. This is a finding for
the checked archive, not a compatibility promise for every later build.

The experimental `Target::current()` API selects a package by the running binary’s build target, including its ABI, not by the host OS name. It returns `None` for unsupported combinations and never falls back from GNU to musl or from MSVC to GNU.

Schema 1 requires the repository `Nopass0/dev_manager`, the selected release
tag and an `archives` list. Each entry contains `name`, `size` and
`sha256`. Names must match the built-in target list and are unique. Size must
be positive, at most 128 MiB and match the selected asset's advertised size.
The digest is exactly 64 lowercase hexadecimal characters. Unknown or
duplicate fields are rejected. Any change to the raw JSON after signing,
including whitespace, invalidates the signature.

A successful result describes the expected archive length and SHA-256. It
does not verify, download, extract, run or install the archive.

The separate offline archive check can read the staging stream and compare
its exact signed byte length and SHA-256. It uses a fixed 16 KiB buffer and
reads at most one byte beyond the signed size to verify EOF. Truncated,
extended, modified and unreadable files are rejected. It does not parse
archives or install anything. A future installer must protect the same
staged file from changes or substitution after this check.

For an already bounded in-memory buffer, `VerifiedPayload::verify` consumes
it, checks the same signed size and digest, and then exposes only the same
immutable bytes. A consumer need not reopen a filesystem path. This does
not bound an earlier download or validate archive members. Download,
extraction, live replacement and installation are still disabled.

A reader with its own deadline can use `VerifiedPayload::from_reader`: it retains at most the signed length from the stream, requires EOF and verifies the SHA-256 before returning anything. It never opens or extracts the archive. A future downloader still has to enforce a deadline and use an approved source. The GNU/Linux CI-archive fixture retries an interrupted final read, but a non-retryable error at the same point returns no verified payload.

Both verification constructors preserve the target from the signed entry alongside the immutable payload. This is a label: it does not prove that the package has the expected structure, executable format or ABI.

A separate read-only header check distinguishes an AMD64 PE32+ console EXE
from another architecture or a DLL and bounds its headers and section table.
It does not extract ZIP entries, verify Authenticode or start an update.
See the [PE format specification](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format).

A separate Linux preflight checks the candidate member's ELF64 x86-64
header and bounded program table. The entry point must be in a file-backed
executable load segment. This neither verifies Linux/glibc compatibility
nor reads a tarball, runs the program or enables an update.
See the [ELF header](https://gabi.xinuos.com/elf/02-eheader.html) and
[program header](https://gabi.xinuos.com/elf/07-pheader.html) specifications.

Linux CI checks the ELF header, the x86-64 GNU interpreter, and the
`libc.so.6` dependency before packaging `dm-x86_64-unknown-linux-gnu.tar.gz`.
It then runs a Lua smoke test from the unpacked binary. This checks the CI
artifact, not compatibility with every glibc version or a published release.

Before uploading the Windows release artifact in CI, an isolated Lua smoke test runs the executable copied from the just-built ZIP: two distinct arguments, a working directory containing spaces, environment, exact UTF-8 bytes, including Cyrillic, in stdout and stderr, failure, dry-run and an external timeout. This exercises a quoted argument with spaces through the Windows script runner. This does not run the updater or install anything.

Windows CI runs this smoke test with `python -O`; optimized Python still runs every probe and enforces each check.


GNU/Linux CI normalizes archive timestamps and ownership and omits the gzip
filename and timestamp. With the same binary bytes and the same GNU
tar/gzip versions, the archive is byte-for-byte reproducible. After checking
the executable, the script publishes the complete archive in the current
directory using a hard link. It rejects any existing destination, including
a symlink or directory. Use an empty output directory on a filesystem that
supports hard links. CI compares two copies of the same binary with
different source timestamps and modes, checks failure without output
replacement, and runs Lua from the freshly unpacked artifact. It does not
publish a release or perform an update.

The two archive checks also capture more than 64 KiB per child stream
and check both exact byte sequences and exit code 19. An external timeout
bounds the test if the fixture stalls.

The Linux smoke also invokes a Lua file by absolute path from a different
working directory containing Cyrillic and spaces. `dm_os.cwd()`, the child
`pwd -P`, and relative output use the caller’s directory, not the script’s
directory. A run from an unexpected directory fails without writing there.

The smoke tests also pass input to `dm lua` and confirm that a command started
by `dm_os.exec` instead receives EOF. The same probe reads the supplied bytes
when run directly.

Both packaged Lua checks include independent negative controls for wrong
arguments, environment and current directory. Each must return its own
nonzero child code without the success markers. The check does not install
or update the application.

Before upload, the ZIP smoke starts the CLI in a disposable working directory with spaces and Cyrillic text. The child checks that `"with spaces"` is one argument and the following argument is still separate.

The Windows ZIP smoke also runs an absolute Cyrillic script path from a
different working directory. It checks the actual directory of the child,
the exact UTF-8 output file in the caller's directory, and rejection without
writing when the expected directory does not match.

The draft updater can inspect a signed Windows ZIP in memory. It accepts only
one unencrypted root member named `dm.exe`, using Stored or Deflate, verifies
its length (up to 64 MiB) and AMD64 PE32+ console header, and returns read-only
bytes. It does not write a file, run Windows code, install, or enable updates.

The Windows pilot can copy an already inspected image into an anonymous temporary file and check its length and SHA-256 through the same handle. It does not expose an installation path, start the image or replace the installed CLI. Automatic updates remain disabled.

For the optional offline CI-fixture test, point `DM_CI_WINDOWS_ARCHIVE` at the original inner ZIP and set `DM_CI_WINDOWS_EXE_SHA256` to the expected digest for its `dm.exe`. Run `cargo test --locked -p dm-installer checks_a_trusted_windows_ci_archive_without_running_it -- --ignored`. The fixture is staged and rechecked but never launched.

The test places an existing file named `dm.exe` in disposable scratch.
On Windows it holds that file open without write or delete sharing.
The temporary copy is verified and removed without changing the existing file.

The pilot also accepts an existing private scratch directory explicitly selected
by the caller. It refuses relative paths, files and a linked final component.
It does not install, replace, roll back, or update PATH. The caller must own
the directory and keep its path stable.

The Windows build runs that staging test before uploading the ZIP. Its expected
SHA-256 comes from the original built executable, not from the archive. The
fixture uses an offline test key; this check does not sign a public release,
change PATH, install or start an update.

The stricter GNU/Linux member check also requires exactly one bounded
`PT_INTERP` containing the exact NUL-terminated
`/lib64/ld-linux-x86-64.so.2` path. It rejects a missing, different or
duplicate interpreter. It does not execute the file, check the installed
glibc version or enable automatic updates.

The offline GNU/Linux archive inspector accepts the signed CI packer's
single gzip stream and one regular root `dm` ustar entry, up to 64 MiB.
It checks the tar checksum and record padding, gzip integrity and the GNU
x86-64 ELF interpreter. It returns read-only member bytes without extracting
files, executing the program or checking host libraries. Automatic updates
remain off.

The CI archive test feeds the exact signed fixture through short reads before
comparing the inspected member with the original executable. The optional
`stage_in` writes checked bytes to an anonymous temporary file in a private
directory and rechecks the length and SHA-256 on the same handle. It returns
no filename or execution handle. Closing the handle discards the file without
touching neighboring files. The GNU/Linux fixture also opens two staging handles
for the same verified archive in one scratch directory and checks
that closing the first handle leaves the other readable. It does not change PATH, install or run `dm`, and
automatic updates remain off.
