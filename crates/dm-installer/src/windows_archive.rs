//! In-memory inspection of the signed Windows release payload.

use std::collections::TryReserveError;
use std::io::{self, Cursor, Read};

use thiserror::Error;
use zip::{CompressionMethod, ZipArchive};

use crate::archive_check::VerifiedPayload;
use crate::release_plan::Target;
use crate::windows_image::{WindowsImageError, inspect_windows_x64_cli};

const MAX_IMAGE_BYTES: u64 = 64 * 1024 * 1024;

/// Why the signed payload did not produce the expected Windows CLI image.
#[derive(Debug, Error)]
pub enum WindowsArchiveError {
    #[error("expected a signed Windows x64 ZIP")]
    Target,
    #[error("could not read the Windows ZIP")]
    Zip(#[from] zip::result::ZipError),
    #[error("expected exactly one regular root member named dm.exe")]
    Member,
    #[error("unexpected compression for dm.exe")]
    Compression,
    #[error("dm.exe size is outside the allowed range or does not match the ZIP")]
    Size,
    #[error("could not reserve memory for dm.exe")]
    Reserve(#[source] TryReserveError),
    #[error("could not read the complete dm.exe from the ZIP")]
    Read(#[from] io::Error),
    #[error("dm.exe is not the expected Windows x64 console image")]
    Image(#[from] WindowsImageError),
}

/// Owned read-only bytes from the expected member of one signed Windows payload.
///
/// This inspection is not a Windows load test or authorization to install.
pub struct InspectedWindowsCli(Vec<u8>);

impl InspectedWindowsCli {
    /// Inspect the immutable signed ZIP and copy only the single expected member.
    ///
    /// Accepts an unencrypted Stored or Deflate member named exactly `dm.exe`.
    /// Checks its length (at most 64 MiB), ZIP read integrity and AMD64 PE32+
    /// console header. Never writes files or starts an executable.
    ///
    /// # Errors
    /// Rejects a different target, ZIP, member, length or executable identity.
    ///
    /// # Example
    /// ```no_run
    /// use dm_installer::{archive_check::VerifiedPayload, windows_archive::InspectedWindowsCli};
    /// fn inspected_size(payload: &VerifiedPayload) -> Option<usize> {
    ///     Some(InspectedWindowsCli::from_payload(payload).ok()?.bytes().len())
    /// }
    /// ```
    pub fn from_payload(payload: &VerifiedPayload) -> Result<Self, WindowsArchiveError> {
        use WindowsArchiveError as Error;
        if payload.target() != Target::WindowsX64 {
            return Err(Error::Target);
        }
        let mut archive = ZipArchive::new(Cursor::new(payload.bytes()))?;
        if archive.len() != 1 || archive.has_duplicate_names() || archive.offset() != 0 {
            return Err(Error::Member);
        }
        let mut member = archive.by_index(0)?;
        if member.name_raw() != b"dm.exe"
            || !member.is_file()
            || member.encrypted()
            || !matches!(
                member.unix_mode().map(|mode| mode & 0o170000),
                None | Some(0 | 0o100000)
            )
        {
            return Err(Error::Member);
        }
        if !matches!(
            member.compression(),
            CompressionMethod::Stored | CompressionMethod::Deflated
        ) {
            return Err(Error::Compression);
        }
        let size = member.size();
        if !(1..=MAX_IMAGE_BYTES).contains(&size) {
            return Err(Error::Size);
        }
        let size = size as usize;
        let mut image = Vec::new();
        image.try_reserve_exact(size).map_err(Error::Reserve)?;
        image.resize(size, 0);
        member.read_exact(&mut image)?;
        loop {
            match member.read(&mut [0]) {
                Ok(0) => break,
                Ok(_) => return Err(Error::Size),
                Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                Err(error) => return Err(Error::Read(error)),
            }
        }
        inspect_windows_x64_cli(&image)?;
        Ok(Self(image))
    }

    /// The original PE image bytes, without an install path or executable handle.
    pub fn bytes(&self) -> &[u8] {
        &self.0
    }
}

#[cfg(test)]
mod tests;
