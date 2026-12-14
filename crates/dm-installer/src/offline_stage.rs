//! Anonymous on-disk staging for already inspected release members.
//!
//! No platform loader, path registration, install destination or activation
//! is provided. Archive inspection and staging are separate operations.
use std::fs::{self, File};
use std::io::{self, Read, Seek, Write};
use std::path::Path;
use thiserror::Error;

pub(crate) fn private_tempfile(scratch: &Path) -> Result<File, StageError> {
    if !scratch.is_absolute() {
        return Err(StageError::Scratch);
    }
    let (parent, name) = scratch
        .parent()
        .zip(scratch.file_name())
        .ok_or(StageError::Scratch)?;
    // Strip a trailing separator or dot before inspecting the last entry.
    let scratch = parent.join(name);
    let metadata = fs::symlink_metadata(&scratch)?;
    if !metadata.is_dir() || metadata.file_type().is_symlink() {
        return Err(StageError::Scratch);
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        const REPARSE_POINT: u32 = 0x400;
        if metadata.file_attributes() & REPARSE_POINT != 0 {
            return Err(StageError::Scratch);
        }
    }
    Ok(tempfile::tempfile_in(scratch)?)
}

/// Failure while staging an already inspected CLI image.
#[derive(Debug, Error)]
pub enum StageError {
    /// Caller supplied a relative, unsupported or non-directory location.
    #[error("staging requires an existing absolute private directory")]
    Scratch,
    /// The temporary file could not be created, written, synced or read.
    #[error("could not stage the inspected CLI image")]
    Io(#[from] io::Error),
    /// The staged length or exact digest differs from the inspected image.
    #[error("staged bytes no longer match the inspected image")]
    Integrity,
}

/// Short-lived, non-installable image staging handle with no public filename.
///
/// Dropping the last file handle releases the anonymous temporary file.
/// This is not an updater operation, a loader test, or a rollback record.
pub struct StagedCli {
    file: File,
    expected: ring::digest::Digest,
    len: u64,
}

impl StagedCli {
    pub(crate) fn write_stage(bytes: Vec<u8>, mut file: File) -> Result<Self, StageError> {
        let expected = ring::digest::digest(&ring::digest::SHA256, &bytes);
        file.write_all(&bytes)?;
        file.sync_all()?;
        let mut staged = Self {
            file,
            expected,
            len: bytes.len() as u64,
        };
        staged.verify_contents()?;
        Ok(staged)
    }

    #[cfg(test)]
    pub(crate) fn file_mut(&mut self) -> &mut File {
        &mut self.file
    }

    /// Return the inspected image length, not the archive's compressed length.
    pub fn image_len(&self) -> u64 {
        self.len
    }

    /// Recheck the length and SHA-256 of the same owned file handle.
    ///
    /// Reads only the inspected length and one EOF byte using a fixed 8 KiB
    /// scratch buffer. Returns an I/O or integrity error on any disagreement.
    pub fn verify_contents(&mut self) -> Result<(), StageError> {
        if self.file.metadata()?.len() != self.len {
            return Err(StageError::Integrity);
        }
        self.file.rewind()?;
        let mut context = ring::digest::Context::new(&ring::digest::SHA256);
        let mut remaining = self.len;
        let mut block = [0u8; 8192];
        while remaining != 0 {
            let limit = remaining.min(block.len() as u64) as usize;
            let chunk = &mut block[..limit];
            self.file.read_exact(chunk)?;
            context.update(chunk);
            remaining -= limit as u64;
        }
        if self.file.read(&mut [0])? != 0 || context.finish().as_ref() != self.expected.as_ref() {
            return Err(StageError::Integrity);
        }
        Ok(())
    }
}
