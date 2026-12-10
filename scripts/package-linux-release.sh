#!/usr/bin/env bash
# Package one trusted CI-built, dynamically linked GNU/Linux x86-64 CLI.
set -euo pipefail
if [[ $# -ne 1 || ! -f ${1:-} ]]; then
    echo "usage: $0 <built dm binary>" >&2
    exit 2
fi
export LC_ALL=C
unset TAR_OPTIONS GZIP
input=$(realpath -- "$1")
archive="$PWD/dm-x86_64-unknown-linux-gnu.tar.gz"
work=$(mktemp -d -- "$PWD/.dm-linux-package.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
install -m 0755 -- "$input" "$work/dm"

# Inspect the exact staged bytes, not Cargo's host triple or a filename.
header=$(readelf -hW -- "$work/dm")
segments=$(readelf -lW -- "$work/dm")
dynamic=$(readelf -dW -- "$work/dm")
if ! grep -Eq '^[[:blank:]]*Class:[[:blank:]]+ELF64$' <<< "$header" ||
   ! grep -Eq '^[[:blank:]]*Machine:[[:blank:]]+Advanced Micro Devices X86-64$' <<< "$header" ||
   ! grep -Fq '[Requesting program interpreter: /lib64/ld-linux-x86-64.so.2]' <<< "$segments" ||
   ! grep -Eq '\(NEEDED\)[[:blank:]]+Shared library: \[libc\.so\.6\]$' <<< "$dynamic"; then
    echo "refusing to package a non-GNU Linux x86-64 executable" >&2
    exit 1
fi
# Hold the exact verified bytes unchanged. Pin tar metadata and omit the
# gzip name/timestamp so identical inputs give identical archives.
tar --format=ustar --mtime=@0 --owner=0 --group=0 --numeric-owner \
    -cf - -C "$work" dm | gzip -n -6 > "$work/payload.tar.gz"

# The temporary directory is a sibling on the same filesystem. A hard
# link publishes the finished archive atomically without replacing a file,
# directory, or symlink that already occupies the release name.
if ! ln -T -- "$work/payload.tar.gz" "$archive"; then
    echo "could not publish the archive without replacing an existing path" >&2
    exit 1
fi
