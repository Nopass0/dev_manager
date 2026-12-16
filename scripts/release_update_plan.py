"""Offline release-metadata preflight for maintainers; never authorizes installation."""

import argparse
import hashlib
import json
import re
from pathlib import Path

REPOSITORY = "Nopass0/dev_manager"
TARGETS = {"x86_64-pc-windows-msvc": "dm-x86_64-pc-windows-msvc.zip"}
MANIFEST = "dm-update-manifest-v1.json"
SIGNATURE = MANIFEST + ".sig"
METADATA_LIMIT = 256 * 1024
MANIFEST_LIMIT = 16 * 1024
PACKAGE_LIMIT = 128 * 1024 * 1024
VERSION = re.compile(r"(0|[1-9][0-9]{0,19})\.(0|[1-9][0-9]{0,19})\.(0|[1-9][0-9]{0,19})")
SHA256 = re.compile(r"[0-9a-f]{64}")


def version(text):
    match = VERSION.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise ValueError("expected a canonical stable MAJOR.MINOR.PATCH")
    parts = tuple(map(int, match.groups()))
    if max(parts) >= 2**64:
        raise ValueError("version component exceeds u64")
    return parts


def object_pairs(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def reject_constant(_):
    raise ValueError("non-standard JSON constant")


def read_json(path, limit, expected_asset=None):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("metadata exceeds size limit")
    if expected_asset is not None:
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        if len(data) != expected_asset["size"] or digest != expected_asset.get("digest"):
            raise ValueError("manifest file does not match release asset metadata")
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=object_pairs,
                     parse_constant=reject_constant)
    if not isinstance(obj, dict):
        raise ValueError("expected a JSON object")
    return obj


def checked_asset(assets, name, tag, max_size):
    matches = [asset for asset in assets if isinstance(asset, dict) and asset.get("name") == name]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("ambiguous release asset")
    asset = matches[0]
    expected = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{name}"
    size = asset.get("size")
    if (asset.get("browser_download_url") != expected or asset.get("state") != "uploaded"
            or type(size) is not int or not 0 < size <= max_size):
        raise ValueError("release asset metadata is inconsistent")
    return asset


def plan(release, manifest_file, current, target):
    installed = version(current)
    package_name = TARGETS.get(target)
    if release.get("draft") is not False or release.get("prerelease") is not False:
        return "not-a-stable-release"
    if release.get("html_url") != f"https://github.com/{REPOSITORY}/releases/tag/{release.get('tag_name')}":
        raise ValueError("not the expected GitHub repository release")
    tag = release.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v"):
        raise ValueError("expected release tag vMAJOR.MINOR.PATCH")
    if version(tag[1:]) <= installed:
        return "not-newer"
    if package_name is None:
        return "unsupported-target"
    assets = release.get("assets")
    if not isinstance(assets, list) or len(assets) > 64:
        raise ValueError("expected a bounded release asset list")
    manifest_asset = checked_asset(assets, MANIFEST, tag, MANIFEST_LIMIT)
    if manifest_asset is None:
        return "missing-manifest"
    if not checked_asset(assets, SIGNATURE, tag, 1024):
        return "missing-signature-asset"
    asset = checked_asset(assets, package_name, tag, PACKAGE_LIMIT)
    if asset is None:
        return "missing-package-asset"
    if manifest_file is None:
        return "manifest-not-provided"
    manifest = read_json(manifest_file, MANIFEST_LIMIT, manifest_asset)
    schema = manifest.get("schema")
    if (set(manifest) != {"schema", "version", "packages"}
            or type(schema) is not int or schema != 1 or manifest.get("version") != tag[1:]):
        raise ValueError("manifest version or schema mismatch")
    packages = manifest.get("packages")
    if not isinstance(packages, dict) or not set(packages) <= TARGETS.keys():
        raise ValueError("manifest contains an unsupported target")
    entry = packages.get(target)
    if target not in packages:
        return "missing-manifest-target"
    if not isinstance(entry, dict) or set(entry) != {"name", "size", "sha256"}:
        raise ValueError("manifest package has unexpected fields")
    digest = entry["sha256"]
    if (entry["name"] != package_name or type(entry["size"]) is not int
            or entry["size"] != asset["size"] or not isinstance(digest, str)
            or not SHA256.fullmatch(digest) or asset.get("digest") != f"sha256:{digest}"):
        raise ValueError("manifest package metadata does not match release asset")
    return "metadata-match-signature-unverified"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True, help="saved GitHub Releases JSON")
    parser.add_argument("--manifest", type=Path, help="saved manifest JSON (untrusted)")
    parser.add_argument("--current", required=True, help="installed stable version without v")
    parser.add_argument("--target", required=True, help="exact Rust target triple")
    args = parser.parse_args()
    try:
        release = read_json(args.release, METADATA_LIMIT)
        status = plan(release, args.manifest, args.current, args.target)
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(2, f"release preflight rejected: {error}\n")
    print(json.dumps({"status": status, "install_authorized": False}, separators=(",", ":")))


if __name__ == "__main__":
    main()
