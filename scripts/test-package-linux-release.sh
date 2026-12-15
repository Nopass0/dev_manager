#!/usr/bin/env bash
# Offline proof for one trusted CI-built Linux executable.
set -euo pipefail
if [[ $# != 1 || ! -f ${1:-} ]]; then
    echo "usage: $0 <built dm binary>" >&2
    exit 2
fi
package=$(realpath -- "$(dirname "$0")/package-linux-release.sh")
input=$(realpath -- "$1")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
name=dm-x86_64-unknown-linux-gnu.tar.gz
mkdir -p "$work/first" "$work/second" "$work/link" "$work/dir" "$work/unpack"
sha256sum "$input" >"$work/source.sha"
install -m 0700 -- "$input" "$work/first-input"
install -m 0755 -- "$input" "$work/second-input"
touch -d @1650000000 "$work/first-input"
touch -d @1750000000 "$work/second-input"
(cd "$work/first"; bash "$package" "$work/first-input")
(cd "$work/second"; bash "$package" "$work/second-input")
cmp "$work/first/$name" "$work/second/$name"
(cd "$work/first"; sha256sum "$name" > archive.sha
 if bash "$package" "$work/first-input" 2>err; then exit 1; fi
 grep -Fq 'could not publish the archive without replacing' err
 sha256sum -c archive.sha)
printf 'sentinel remains exactly here\n' > "$work/sentinel"
sha256sum "$work/sentinel" >> "$work/source.sha"
ln -s "$work/sentinel" "$work/link/$name"
if (cd "$work/link"; bash "$package" "$work/first-input" 2>err); then exit 1; fi
[[ -L "$work/link/$name" ]]
grep -Fq 'could not publish the archive without replacing' "$work/link/err"
mkdir "$work/dir/$name"
if (cd "$work/dir"; bash "$package" "$work/first-input" 2>err); then exit 1; fi
[[ -d "$work/dir/$name" ]]
grep -Fq 'could not publish the archive without replacing' "$work/dir/err"
[[ "$(tar -tzf "$work/first/$name")" == dm ]]
tar -xzf "$work/first/$name" -C "$work/unpack"
cmp "$work/unpack/dm" "$input"
[[ $(stat -c %a "$work/unpack/dm") == 755 ]]
sha256sum -c "$work/source.sha"
echo DEV_LINUX_RELEASE_REPRODUCIBLE_PASS
