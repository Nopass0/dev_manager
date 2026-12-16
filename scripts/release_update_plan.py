"""Offline release-metadata preflight for maintainers; never authorizes installation."""

import argparse
import hashlib
import hmac
import json
import os
import re
import stat
from pathlib import Path

import release_manifest_signature as signatures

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


def read_bounded(path, limit, expected_asset=None):
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("metadata exceeds size limit")
    if expected_asset is not None:
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        if len(data) != expected_asset["size"] or digest != expected_asset.get("digest"):
            raise ValueError("manifest file does not match release asset metadata")
    return data


def decode_json(data):
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=object_pairs,
                     parse_constant=reject_constant)
    if not isinstance(obj, dict):
        raise ValueError("expected a JSON object")
    return obj


def read_json(path, limit):
    return decode_json(read_bounded(path, limit))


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


def verify_package_bytes(path, expected_size, expected_digest):
    """Check only the bytes of a caller-supplied regular file after authentication."""
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError("package must be a regular file")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        observed = os.fstat(stream.fileno())
        if not stat.S_ISREG(observed.st_mode):
            raise ValueError("package must be a regular file")
        if observed.st_size != expected_size:
            raise ValueError("package size does not match signed manifest")
        digest = hashlib.sha256()
        remaining = expected_size
        while remaining:
            chunk = stream.read(min(remaining, 1024 * 1024))
            if not chunk:
                raise ValueError("package size does not match signed manifest")
            digest.update(chunk)
            remaining -= len(chunk)
        if stream.read(1):
            raise ValueError("package size does not match signed manifest")
        if not hmac.compare_digest(digest.hexdigest(), expected_digest):
            raise ValueError("package SHA-256 does not match signed manifest")


def plan(release, manifest_file, current, target, signature_inputs=None, *, package_file=None):
    if package_file is not None and signature_inputs is None:
        raise ValueError("package verification requires authenticated manifest inputs")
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
    signature_asset = checked_asset(assets, SIGNATURE, tag, 1024)
    if signature_asset is None:
        return "missing-signature-asset"
    asset = checked_asset(assets, package_name, tag, PACKAGE_LIMIT)
    if asset is None:
        return "missing-package-asset"
    if manifest_file is None:
        return "manifest-not-provided"
    raw = read_bounded(manifest_file, MANIFEST_LIMIT, manifest_asset)
    manifest = decode_json(raw)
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
    if signature_inputs is None:
        return "metadata-match-signature-unverified"
    signature_path, key_path, fingerprint = signature_inputs
    signature = signatures.read_exact(signature_path, signatures.SIGNATURE_BYTES)
    signed_asset_digest = "sha256:" + hashlib.sha256(signature).hexdigest()
    if (signature_asset["size"] != len(signature)
            or signature_asset.get("digest") != signed_asset_digest):
        raise ValueError("signature file does not match release asset metadata")
    key = signatures.read_exact(key_path, signatures.KEY_BYTES)
    signatures.verify(raw, signature, key, fingerprint)
    if package_file is not None:
        verify_package_bytes(package_file, entry["size"], digest)
        return "signed-manifest-package-bytes-verified"
    return "metadata-match-signature-verified"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True, help="saved GitHub Releases JSON")
    parser.add_argument("--manifest", type=Path, help="saved manifest JSON (untrusted)")
    parser.add_argument("--current", required=True, help="installed stable version without v")
    parser.add_argument("--target", required=True, help="exact Rust target triple")
    parser.add_argument("--signature", type=Path, help="saved detached 64-byte Ed25519 signature")
    parser.add_argument("--public-key", type=Path, help="out-of-band DER Ed25519 public key")
    parser.add_argument("--public-key-sha256", help="independently trusted SHA-256 of the DER key")
    parser.add_argument("--package", type=Path, help="saved regular file; requires signature verification")
    args = parser.parse_args()
    signature_inputs = (args.signature, args.public_key, args.public_key_sha256)
    if any(value is not None for value in signature_inputs):
        if (not all(signature_inputs) or args.manifest is None
                or not SHA256.fullmatch(args.public_key_sha256)):
            parser.error("signature verification requires the manifest, signature, key and lower-case SHA-256 pin")
    else:
        signature_inputs = None
    if args.package is not None and signature_inputs is None:
        parser.error("--package requires authenticated manifest inputs")
    try:
        release = read_json(args.release, METADATA_LIMIT)
        status = plan(release, args.manifest, args.current, args.target, signature_inputs,
                      package_file=args.package)
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(2, f"release preflight rejected: {error}\n")
    print(json.dumps({"status": status, "install_authorized": False}, separators=(",", ":")))


if __name__ == "__main__":
    main()
