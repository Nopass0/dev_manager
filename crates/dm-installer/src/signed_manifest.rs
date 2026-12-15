//! Offline verification of bounded official-release metadata, not installation.

use crate::release_plan::{
    MAX_ARCHIVE_BYTES, MAX_MANIFEST_BYTES, ManifestReview, RAW_SIGNATURE_BYTES, Target,
};
use ring::signature::{ED25519, UnparsedPublicKey};
use serde::Deserialize;
use thiserror::Error;

const REPOSITORY: &str = "Nopass0/dev_manager";
const SCHEMA: u8 = 1;

/// Why a signed manifest did not authorize an archive description.
#[derive(Debug, Error, PartialEq, Eq)]
pub enum ManifestError {
    #[error("release manifest or signature has an invalid length")]
    InvalidLength,
    #[error("release manifest signature did not match the trusted key")]
    InvalidSignature,
    #[error("release manifest is not valid schema-1 JSON")]
    InvalidManifest,
    #[error("signed release or archive does not match the review plan")]
    UnexpectedRelease,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    schema: u8,
    repository: String,
    tag: String,
    archives: Vec<Archive>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Archive {
    name: String,
    size: u64,
    sha256: String,
}

/// A signed SHA-256 and length for one expected archive; the archive bytes
/// have not been verified. This value does not authorize installation.
#[derive(Debug, PartialEq, Eq)]
pub struct VerifiedArchive {
    target: Target,
    size: u64,
    sha256: [u8; 32],
}

impl VerifiedArchive {
    /// Return the exact build target named by the signed archive entry.
    ///
    /// This is metadata, not proof that the executable matches its label.
    pub fn target(&self) -> Target {
        self.target
    }

    /// Return the byte length that a subsequent archive verifier must enforce.
    pub fn size(&self) -> u64 {
        self.size
    }

    /// Return the signed SHA-256 digest in byte order.
    pub fn sha256(&self) -> &[u8; 32] {
        &self.sha256
    }
}

fn hex_digest(input: &str) -> Option<[u8; 32]> {
    fn nibble(b: u8) -> Option<u8> {
        match b {
            b'0'..=b'9' => Some(b - b'0'),
            b'a'..=b'f' => Some(b - b'a' + 10),
            _ => None,
        }
    }
    if input.len() != 64 {
        return None;
    }
    let mut bytes = [0; 32];
    for (out, pair) in bytes.iter_mut().zip(input.as_bytes().chunks_exact(2)) {
        *out = (nibble(pair[0])? << 4) | nibble(pair[1])?;
    }
    Some(bytes)
}

/// Verify a detached Ed25519 signature on the original manifest bytes and
/// bind its archive length and digest to a previously selected release.
///
/// `trusted_key` must come from the caller's trusted key store, never from
/// GitHub release data or the manifest. `signature` is the raw 64-byte detached
/// signature (no text decoding). `review` should come from
/// [`crate::release_plan::plan_manifest_review`]. Returns a checked archive
/// description without opening a connection, touching a path or executing code.
///
/// # Errors
///
/// Rejects unsigned, oversized, malformed or mismatched documents. Digests
/// use exactly 64 lowercase hex characters; unexpected targets and duplicate
/// archive names fail closed.
pub fn verify_manifest(
    review: &ManifestReview,
    trusted_key: &[u8; 32],
    json: &[u8],
    signature: &[u8],
) -> Result<VerifiedArchive, ManifestError> {
    if json.is_empty()
        || json.len() as u64 > MAX_MANIFEST_BYTES
        || signature.len() != RAW_SIGNATURE_BYTES
    {
        return Err(ManifestError::InvalidLength);
    }
    UnparsedPublicKey::new(&ED25519, trusted_key)
        .verify(json, signature)
        .map_err(|_| ManifestError::InvalidSignature)?;
    let manifest: Manifest =
        serde_json::from_slice(json).map_err(|_| ManifestError::InvalidManifest)?;
    if manifest.schema != SCHEMA || manifest.archives.is_empty() || manifest.archives.len() > 3 {
        return Err(ManifestError::InvalidManifest);
    }
    if manifest.repository != REPOSITORY || manifest.tag != review.tag {
        return Err(ManifestError::UnexpectedRelease);
    }

    let mut seen = [false; 3];
    let mut selected = None;
    for archive in manifest.archives {
        let index = Target::ALL
            .iter()
            .position(|target| target.archive() == archive.name)
            .ok_or(ManifestError::InvalidManifest)?;
        if std::mem::replace(&mut seen[index], true)
            || archive.size == 0
            || archive.size > MAX_ARCHIVE_BYTES
        {
            return Err(ManifestError::InvalidManifest);
        }
        let sha256 = hex_digest(&archive.sha256).ok_or(ManifestError::InvalidManifest)?;
        if archive.name == review.expected_archive_name {
            if archive.size != review.expected_archive_size {
                return Err(ManifestError::UnexpectedRelease);
            }
            selected = Some(VerifiedArchive {
                target: Target::ALL[index],
                size: archive.size,
                sha256,
            });
        }
    }
    selected.ok_or(ManifestError::UnexpectedRelease)
}

#[cfg(test)]
mod tests;
