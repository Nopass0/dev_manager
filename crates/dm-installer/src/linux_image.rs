//! Read-only ELF header and load-segment checks for the planned Linux archive.

/// Why a bounded candidate member failed preflight.
#[derive(Clone, Copy, Debug, PartialEq, Eq, thiserror::Error)]
pub enum LinuxImageError {
    #[error("missing, truncated or unsupported ELF header")]
    Header,
    #[error("expected a little-endian x86-64 ELF image")]
    Architecture,
    #[error("expected an executable image with a nonzero entry point")]
    ImageKind,
    #[error("invalid or truncated program header table")]
    ProgramTable,
    #[error("invalid file or memory range in a loadable segment")]
    Segment,
    #[error("entry point is not in a file-backed executable segment")]
    Entry,
    #[error("expected one exact GNU x86-64 program interpreter")]
    Interpreter,
}

/// Check the shape of an ELF64 x86-64 candidate member without executing it.
///
/// `image` is an exact bounded member, not an archive. This preflight accepts
/// a conventional executable or PIE-shaped ELF and requires its entry to
/// lie inside an executable file-backed load segment. It does not authenticate
/// the archive, distinguish the GNU ABI from other ELF ABIs, load code or
/// authorize any install. Verify the signed target and member policy separately.
///
/// # Errors
/// Returns a distinct reason for an invalid header, target, type, table,
/// loadable range or entry point.
///
/// ```
/// use dm_installer::linux_image::{inspect_linux_x64_cli, LinuxImageError};
/// assert_eq!(inspect_linux_x64_cli(b"not an ELF"), Err(LinuxImageError::Header));
/// ```
pub fn inspect_linux_x64_cli(image: &[u8]) -> Result<(), LinuxImageError> {
    checked_program_table(image).map(|_| ())
}

/// Confirm the exact interpreter used by the project's GNU/Linux x86-64 artifact.
///
/// First validates the bounded ELF and executable entry point. Then requires
/// exactly one PT_INTERP containing the known NUL-terminated GNU loader path.
/// This is an additional identity check, not proof the dependencies are present
/// on the host, an archive decoder, or permission to execute or install.
///
/// # Errors
/// Returns the structural ELF error, or [LinuxImageError::Interpreter] when
/// the interpreter is missing, different, out of bounds or appears twice.
///
/// ```
/// use dm_installer::linux_image::{inspect_linux_gnu_release_member, LinuxImageError};
/// assert_eq!(inspect_linux_gnu_release_member(b"not ELF"), Err(LinuxImageError::Header));
/// ```
pub fn inspect_linux_gnu_release_member(image: &[u8]) -> Result<(), LinuxImageError> {
    const GNU_INTERPRETER: &[u8] = b"/lib64/ld-linux-x86-64.so.2\0";
    let mut found = false;
    for segment in checked_program_table(image)?.chunks_exact(56) {
        if le32(segment, 0) != 3 {
            continue;
        }
        let start = usize::try_from(le64(segment, 8)).map_err(|_| LinuxImageError::Interpreter)?;
        let end = start
            .checked_add(GNU_INTERPRETER.len())
            .ok_or(LinuxImageError::Interpreter)?;
        if found
            || le64(segment, 32) != GNU_INTERPRETER.len() as u64
            || image.get(start..end) != Some(GNU_INTERPRETER)
        {
            return Err(LinuxImageError::Interpreter);
        }
        found = true;
    }
    found.then_some(()).ok_or(LinuxImageError::Interpreter)
}

fn checked_program_table(image: &[u8]) -> Result<&[u8], LinuxImageError> {
    use LinuxImageError::{Architecture, Entry, Header, ImageKind, ProgramTable, Segment};
    const HEADER: usize = 64;
    const PROGRAM_HEADER: usize = 56;
    let header = image.get(..HEADER).ok_or(Header)?;
    if &header[..4] != b"\x7fELF" || header[6] != 1 || le32(header, 20) != 1 {
        return Err(Header);
    }
    if header[4] != 2 || header[5] != 1 || le16(header, 18) != 62 {
        return Err(Architecture);
    }
    let entry = le64(header, 24);
    if !matches!(le16(header, 16), 2 | 3) || entry == 0 {
        return Err(ImageKind);
    }
    if le16(header, 52) != HEADER as u16 {
        return Err(Header);
    }
    let start = usize::try_from(le64(header, 32)).map_err(|_| ProgramTable)?;
    let count = usize::from(le16(header, 56));
    if start < HEADER || le16(header, 54) != PROGRAM_HEADER as u16 || !(1..=128).contains(&count) {
        return Err(ProgramTable);
    }
    let end = start
        .checked_add(count * PROGRAM_HEADER)
        .ok_or(ProgramTable)?;
    let table = image.get(start..end).ok_or(ProgramTable)?;

    let mut entry_backed = false;
    for segment in table.chunks_exact(PROGRAM_HEADER) {
        // PT_LOAD only; sections and advisory segment types are not used here.
        if le32(segment, 0) != 1 {
            continue;
        }
        let file = le64(segment, 8);
        let address = le64(segment, 16);
        let filesz = le64(segment, 32);
        let memsz = le64(segment, 40);
        let align = le64(segment, 48);
        if filesz > memsz
            || file
                .checked_add(filesz)
                .filter(|&end| end <= image.len() as u64)
                .is_none()
            || address.checked_add(memsz).is_none()
            || (align > 1 && (!align.is_power_of_two() || address % align != file % align))
        {
            return Err(Segment);
        }
        let backed = entry
            .checked_sub(address)
            .is_some_and(|delta| delta < filesz);
        entry_backed |= le32(segment, 4) & 1 != 0 && backed;
    }
    if !entry_backed {
        return Err(Entry);
    }
    Ok(table)
}

fn le16(data: &[u8], at: usize) -> u16 {
    u16::from_le_bytes(data[at..at + 2].try_into().expect("fixed validated header"))
}
fn le32(data: &[u8], at: usize) -> u32 {
    u32::from_le_bytes(data[at..at + 4].try_into().expect("fixed validated header"))
}
fn le64(data: &[u8], at: usize) -> u64 {
    u64::from_le_bytes(data[at..at + 8].try_into().expect("fixed validated header"))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture(kind: u16) -> Vec<u8> {
        let mut elf = vec![0; 128];
        elf[..7].copy_from_slice(b"\x7fELF\x02\x01\x01");
        elf[16..18].copy_from_slice(&kind.to_le_bytes());
        elf[18..20].copy_from_slice(&62u16.to_le_bytes());
        elf[20..24].copy_from_slice(&1u32.to_le_bytes());
        elf[24..32].copy_from_slice(&0x400078u64.to_le_bytes());
        elf[32..40].copy_from_slice(&64u64.to_le_bytes());
        elf[52..54].copy_from_slice(&64u16.to_le_bytes());
        elf[54..56].copy_from_slice(&56u16.to_le_bytes());
        elf[56..58].copy_from_slice(&1u16.to_le_bytes());
        elf[64..68].copy_from_slice(&1u32.to_le_bytes());
        elf[68..72].copy_from_slice(&5u32.to_le_bytes());
        elf[80..88].copy_from_slice(&0x400000u64.to_le_bytes());
        elf[96..104].copy_from_slice(&128u64.to_le_bytes());
        elf[104..112].copy_from_slice(&256u64.to_le_bytes());
        elf[112..120].copy_from_slice(&4096u64.to_le_bytes());
        elf
    }

    #[test]
    fn accepts_executable_and_pie_headers_and_rejects_all_truncations() {
        for kind in [2, 3] {
            let image = fixture(kind);
            assert_eq!(inspect_linux_x64_cli(&image), Ok(()));
            for end in 0..image.len() {
                assert!(inspect_linux_x64_cli(&image[..end]).is_err());
            }
        }
    }

    #[test]
    fn gnu_target_requires_one_exact_bounded_interpreter() {
        const PATH: &[u8] = b"/lib64/ld-linux-x86-64.so.2\0";
        let fallback = fixture(3);
        assert_eq!(inspect_linux_x64_cli(&fallback), Ok(()));
        assert_eq!(
            inspect_linux_gnu_release_member(&fallback),
            Err(LinuxImageError::Interpreter)
        );

        let mut elf = fallback;
        elf.resize(288, 0);
        elf[56..58].copy_from_slice(&2u16.to_le_bytes());
        elf[120..124].copy_from_slice(&3u32.to_le_bytes());
        elf[128..136].copy_from_slice(&240u64.to_le_bytes());
        elf[152..160].copy_from_slice(&(PATH.len() as u64).to_le_bytes());
        elf[240..240 + PATH.len()].copy_from_slice(PATH);
        assert_eq!(inspect_linux_gnu_release_member(&elf), Ok(()));
        for (offset, bytes) in [
            (56, &3u16.to_le_bytes()[..]),
            (128, &u64::MAX.to_le_bytes()[..]),
            (152, &(PATH.len() as u64 + 1).to_le_bytes()[..]),
            (240, b"/lib/ld-musl-x86_64.so.1"),
            (240 + PATH.len() - 1, b"X"),
        ] {
            let mut changed = elf.clone();
            changed[offset..offset + bytes.len()].copy_from_slice(bytes);
            if offset == 56 {
                changed.copy_within(120..176, 176);
            }
            assert_eq!(
                inspect_linux_gnu_release_member(&changed),
                Err(LinuxImageError::Interpreter),
                "offset {offset}"
            );
        }
    }

    #[test]
    #[ignore = "requires the actual published CI artifact member"]
    fn reads_trusted_ci_linux_gnu_member_without_launching() {
        use std::io::Read;
        let path = std::env::var_os("DM_CI_LINUX_GNU_MEMBER").expect("fixture path");
        let bytes = std::fs::File::open(path).unwrap();
        let mut data = Vec::new();
        bytes
            .take(64 * 1024 * 1024 + 1)
            .read_to_end(&mut data)
            .unwrap();
        assert!(data.len() <= 64 * 1024 * 1024);
        inspect_linux_gnu_release_member(&data).unwrap();
    }

    #[test]
    fn separates_architecture_type_table_segment_and_entry_errors() {
        use LinuxImageError::*;
        for (offset, value, expected) in [
            (18, &183u16.to_le_bytes()[..], Architecture),
            (16, &1u16.to_le_bytes()[..], ImageKind),
            (32, &u64::MAX.to_le_bytes()[..], ProgramTable),
            (56, &129u16.to_le_bytes()[..], ProgramTable),
            (104, &127u64.to_le_bytes()[..], Segment),
            (112, &3u64.to_le_bytes()[..], Segment),
            (24, &0x400080u64.to_le_bytes()[..], Entry),
            (68, &4u32.to_le_bytes()[..], Entry),
        ] {
            let mut image = fixture(3);
            image[offset..offset + value.len()].copy_from_slice(value);
            assert_eq!(inspect_linux_x64_cli(&image), Err(expected), "at {offset}");
        }
    }
}
