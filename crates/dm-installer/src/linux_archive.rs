//! Bounded, in-memory inspection of the canonical signed GNU/Linux release.
use std::collections::TryReserveError;
use std::io::{self, Read};
use std::path::Path;

use flate2::bufread::GzDecoder;
use thiserror::Error;

use crate::archive_check::VerifiedPayload;
use crate::linux_image::{LinuxImageError, inspect_linux_gnu_release_member};
use crate::offline_stage::{StageError, StagedCli, private_tempfile};
use crate::release_plan::Target;

const BLOCK: usize = 512;
const RECORD: usize = 20 * BLOCK;
const MAX_IMAGE_BYTES: usize = 64 * 1024 * 1024;

/// Why a signed payload is not the expected GNU/Linux CLI archive.
#[derive(Debug, Error)]
pub enum LinuxArchiveError {
    #[error("expected a signed GNU/Linux x86-64 archive")]
    Target,
    #[error("could not decode the complete gzip payload")]
    Read(#[from] io::Error),
    #[error("expected one regular root member named dm in a ustar record")]
    Member,
    #[error("GNU/Linux executable size is outside the allowed range")]
    Size,
    #[error("could not reserve memory for dm")]
    Reserve(#[source] TryReserveError),
    #[error("unexpected bytes outside the dm member")]
    Padding,
    #[error("dm is not the expected GNU/Linux x86-64 executable")]
    Image(#[from] LinuxImageError),
}

/// Exact read-only member bytes. Inspection neither runs nor installs them.
pub struct InspectedLinuxGnuCli(Vec<u8>);

impl InspectedLinuxGnuCli {
    /// Read a single gzip stream produced by the project's ustar packer.
    ///
    /// Requires a regular root `dm`, bounded to 64 MiB, with zero record
    /// padding, a valid gzip trailer, and the expected GNU ELF interpreter.
    /// Does not check host glibc compatibility or create any files.
    pub fn from_payload(payload: &VerifiedPayload) -> Result<Self, LinuxArchiveError> {
        if payload.target() != Target::LinuxGnuX64 {
            return Err(LinuxArchiveError::Target);
        }
        inspect(payload.bytes()).map(Self)
    }

    /// Stage the exact inspected GNU/Linux CLI in a private scratch directory.
    ///
    /// `scratch` must be an existing absolute directory owned by the caller
    /// throughout the operation. A symbolic link at the final component is
    /// refused; existing ancestors are the caller's responsibility. The
    /// returned handle exposes only length and a readback SHA-256 check, not
    /// a filename or executable handle. Dropping it discards the staging file.
    ///
    /// # Errors
    ///
    /// Returns a staging or integrity error without touching the installation.
    ///
    /// ```no_run
    /// use dm_installer::linux_archive::InspectedLinuxGnuCli;
    /// fn offline_check(cli: InspectedLinuxGnuCli) -> Result<u64, Box<dyn std::error::Error>> {
    ///     let scratch = tempfile::tempdir()?;
    ///     let mut stage = cli.stage_in(scratch.path())?;
    ///     stage.verify_contents()?;
    ///     Ok(stage.image_len())
    /// }
    /// ```
    pub fn stage_in(self, scratch: &Path) -> Result<StagedCli, StageError> {
        StagedCli::write_stage(self.0, private_tempfile(scratch)?)
    }

    /// Borrow the same bytes that passed all checks.
    pub fn bytes(&self) -> &[u8] {
        &self.0
    }
}

fn octal(bytes: &[u8]) -> Option<usize> {
    if bytes.is_empty() {
        return None;
    }
    bytes.iter().try_fold(0usize, |value, &byte| {
        if !(b'0'..=b'7').contains(&byte) {
            return None;
        }
        value.checked_mul(8)?.checked_add(usize::from(byte - b'0'))
    })
}

fn inspect(bytes: &[u8]) -> Result<Vec<u8>, LinuxArchiveError> {
    use LinuxArchiveError as Error;
    let mut reader = GzDecoder::new(bytes);
    let mut header = [0u8; BLOCK];
    reader.read_exact(&mut header)?;
    let checksum: usize = header[..148]
        .iter()
        .chain(&header[156..])
        .map(|&byte| usize::from(byte))
        .sum::<usize>()
        + 8 * usize::from(b' ');
    if &header[..2] != b"dm"
        || header[2..100].iter().any(|&byte| byte != 0)
        || header[156] != b'0'
        || header[157..257].iter().any(|&byte| byte != 0)
        || &header[257..265] != b"ustar\x0000"
        || header[345..].iter().any(|&byte| byte != 0)
        || &header[154..156] != b"\0 "
        || octal(&header[148..154]) != Some(checksum)
    {
        return Err(Error::Member);
    }
    let size = octal(&header[124..135])
        .filter(|size| header[135] == 0 && (1..=MAX_IMAGE_BYTES).contains(size))
        .ok_or(Error::Size)?;
    let mut image = Vec::new();
    image.try_reserve_exact(size).map_err(Error::Reserve)?;
    image.resize(size, 0);
    reader.read_exact(&mut image)?;

    let padding_len = (BLOCK + size.next_multiple_of(BLOCK) + 2 * BLOCK).next_multiple_of(RECORD)
        - (BLOCK + size);
    let mut padding = [0u8; RECORD + 3 * BLOCK];
    reader.read_exact(&mut padding[..padding_len])?;
    if padding[..padding_len].iter().any(|&byte| byte != 0)
        || reader.read(&mut [0u8; 1])? != 0
        || !reader.into_inner().is_empty()
    {
        return Err(Error::Padding);
    }

    inspect_linux_gnu_release_member(&image)?;
    Ok(image)
}

#[cfg(test)]
mod tests;
