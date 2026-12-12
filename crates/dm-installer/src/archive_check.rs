//! Bounded offline verification of an archive against a signed description.

use std::collections::TryReserveError;
use std::io::{self, Read};

use ring::digest::{Context, SHA256};
use thiserror::Error;

use crate::release_plan::Target;
use crate::signed_manifest::VerifiedArchive;

const BLOCK: usize = 16 * 1024;

/// Why the archive cannot be accepted as the byte stream described by the manifest.
#[derive(Debug, Error)]
pub enum ArchiveError {
    #[error("release archive is shorter than the signed size")]
    ShortArchive,
    #[error("release archive has data after the signed size")]
    TrailingData,
    #[error("release archive SHA-256 does not match the signed digest")]
    DigestMismatch,
    #[error("could not read the release archive")]
    Read(#[source] io::Error),
    #[error("could not reserve memory for the signed archive")]
    Reserve(#[source] TryReserveError),
}

/// Compare a reader at byte zero with the signed archive size and SHA-256.
///
/// Reads at most the signed length (at most 128 MiB) plus one byte. It uses
/// a fixed buffer, requires EOF, and does not seek, decompress or write.
/// `Ok(())` describes only the stream just read. A future installer must
/// protect the same staged file from modification or substitution before use.
///
/// # Errors
///
/// Returns a distinct error for premature EOF, extra data, a wrong digest
/// or a read failure. Interrupted reads are retried.
pub fn verify_archive_bytes(
    description: &VerifiedArchive,
    reader: &mut impl Read,
) -> Result<(), ArchiveError> {
    verify_blocks(description, reader, |_| Ok(()))
}

fn verify_blocks(
    description: &VerifiedArchive,
    reader: &mut impl Read,
    mut retain: impl FnMut(&[u8]) -> Result<(), ArchiveError>,
) -> Result<(), ArchiveError> {
    let mut context = Context::new(&SHA256);
    let mut buffer = [0; BLOCK];
    let mut remaining = description.size();
    while remaining != 0 {
        let block_size = remaining.min(BLOCK as u64) as usize;
        let block = &mut buffer[..block_size];
        reader.read_exact(block).map_err(|error| {
            if error.kind() == io::ErrorKind::UnexpectedEof {
                ArchiveError::ShortArchive
            } else {
                ArchiveError::Read(error)
            }
        })?;
        context.update(block);
        retain(block)?;
        remaining -= block_size as u64;
    }

    loop {
        match reader.read(&mut buffer[..1]) {
            Ok(0) => break,
            Ok(_) => return Err(ArchiveError::TrailingData),
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(error) => return Err(ArchiveError::Read(error)),
        }
    }

    if context.finish().as_ref() != description.sha256() {
        return Err(ArchiveError::DigestMismatch);
    }
    Ok(())
}

/// Archive data owned by the verifier and exposed only through a shared slice.
/// It cannot be constructed without matching the signed size and digest.
/// It does not imply that the archive format or its contents are valid.
pub struct VerifiedPayload {
    target: Target,
    bytes: Vec<u8>,
}

impl VerifiedPayload {
    /// Consume a caller-owned in-memory buffer after verifying it in place.
    ///
    /// Returns the same allocation behind an immutable API. No path is reopened
    /// after verification, so a later consumer cannot accidentally read
    /// a substituted download. The owned buffer is dropped on failure.
    ///
    /// This does not bound how the caller obtained its buffer. A downloader
    /// still needs a signed-length limit before collecting data.
    ///
    /// # Errors
    /// Returns ShortArchive, TrailingData or DigestMismatch. The source is
    /// a slice, so this method does not perform I/O.
    pub fn verify(description: &VerifiedArchive, bytes: Vec<u8>) -> Result<Self, ArchiveError> {
        verify_archive_bytes(description, &mut bytes.as_slice())?;
        Ok(Self {
            target: description.target(),
            bytes,
        })
    }

    /// Read a signed archive directly into an owned immutable payload.
    ///
    /// Starts at the reader's current position, which must be byte zero of
    /// the archive. At most the signed size plus one byte is consumed. The
    /// extra read checks EOF and is never retained. Data is copied from one
    /// fixed 16 KiB buffer; the owned allocation is reserved at the signed
    /// size only after a first full block (or the entire shorter file) arrives.
    ///
    /// The reader must impose its own deadline. This method neither downloads,
    /// opens or extracts a file, nor starts an installer.
    ///
    /// # Errors
    /// Propagates read, truncation, trailing data or digest failures, and can
    /// fail to reserve memory. No partial buffer is returned on failure.
    ///
    /// # Example
    /// ```no_run
    /// use dm_installer::{archive_check::VerifiedPayload, signed_manifest::VerifiedArchive};
    /// fn check(manifest: &VerifiedArchive, input: &mut impl std::io::Read) -> bool {
    ///     VerifiedPayload::from_reader(manifest, input).is_ok()
    /// }
    /// ```
    pub fn from_reader(
        description: &VerifiedArchive,
        reader: &mut impl Read,
    ) -> Result<Self, ArchiveError> {
        let mut bytes = Vec::new();
        // VerifiedArchive bounds size to 128 MiB, representable on supported hosts.
        let expected = description.size() as usize;
        verify_blocks(description, reader, |block| {
            if bytes.capacity() == 0 {
                bytes
                    .try_reserve_exact(expected)
                    .map_err(ArchiveError::Reserve)?;
            }
            bytes.extend_from_slice(block);
            Ok(())
        })?;
        Ok(Self {
            target: description.target(),
            bytes,
        })
    }

    /// Return the signed build-target label that traveled with these bytes.
    ///
    /// Package inspection can use this label to choose the expected format
    /// without accepting a separate target argument. It still has to inspect
    /// the archive and confirm the executable's format and architecture.
    pub fn target(&self) -> Target {
        self.target
    }

    /// Borrow the exact verified archive bytes. The caller cannot mutate them.
    pub fn bytes(&self) -> &[u8] {
        &self.bytes
    }
}
