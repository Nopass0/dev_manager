"""Offline, pinned Ed25519 verification of exact release manifest bytes."""

import hashlib
import hmac
import shutil
import subprocess
import tempfile
from pathlib import Path

from release_preflight_io import open_regular

# RFC 8410 Ed25519 SubjectPublicKeyInfo: 12 DER prefix bytes, then a 32-byte key.
ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")
KEY_BYTES = len(ED25519_SPKI_PREFIX) + 32
SIGNATURE_BYTES = 64


def read_exact(path, size, label):
    with open_regular(path, label) as stream:
        raw = stream.read(size + 1)
    if len(raw) != size:
        raise ValueError(f"expected exactly {size} binary bytes")
    return raw


def verify(manifest, signature, public_key, fingerprint):
    """Verify bytes with a separately pinned SHA-256 of the DER public key."""
    if len(public_key) != KEY_BYTES or not public_key.startswith(ED25519_SPKI_PREFIX):
        raise ValueError("expected a canonical Ed25519 public key in DER SPKI format")
    if not hmac.compare_digest(hashlib.sha256(public_key).hexdigest(), fingerprint):
        raise ValueError("public-key fingerprint mismatch")
    if len(signature) != SIGNATURE_BYTES:
        raise ValueError("expected a raw 64-byte Ed25519 signature")
    openssl = shutil.which("openssl")
    if openssl is None:
        raise ValueError("OpenSSL 3.x is required for offline signature verification")
    # Resolve the selected existing executable before setting a different
    # child working directory. Fixed relative input filenames avoid passing
    # the potentially non-ASCII temporary-directory path through OpenSSL's
    # command-line filename encoding.
    openssl = str(Path(openssl).resolve(strict=True))
    with tempfile.TemporaryDirectory(prefix="dm-release-proof-") as root:
        files = {name: Path(root) / name for name in ("key", "body", "sig")}
        for name, data in (("key", public_key), ("body", manifest), ("sig", signature)):
            files[name].write_bytes(data)
        try:
            result = subprocess.run([
                openssl, "pkeyutl", "-verify", "-rawin", "-pubin", "-keyform", "DER",
                "-inkey", "key", "-sigfile", "sig", "-in", "body",
            ], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                check=False, timeout=5, cwd=root)
        except subprocess.TimeoutExpired as error:
            raise ValueError("signature verification timed out") from error
        if result.returncode != 0:
            raise ValueError("Ed25519 signature verification failed")
