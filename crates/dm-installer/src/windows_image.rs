//! Read-only PE header inspection for the planned Windows release archive.

/// Why these bytes cannot be identified as the expected Windows CLI image.
#[derive(Clone, Copy, Debug, PartialEq, Eq, thiserror::Error)]
pub enum WindowsImageError {
    #[error("missing or out-of-bounds DOS/PE headers")]
    Header,
    #[error("expected an AMD64 PE32+ image")]
    Architecture,
    #[error("expected a console executable, not an object or DLL")]
    ImageKind,
    #[error("invalid or truncated section table")]
    SectionTable,
}

/// Verify the header identity of an inspected Windows x64 CLI member.
///
/// `image` is the exact bounded member read by the caller's archive parser.
/// Accepts only an AMD64 PE32+ console executable, with a file-backed section
/// table. This does not recognize archives, authenticate a signature,
/// validate individual sections, load code, or authorize installation.
/// The caller must still check signed archive identity and member policy
/// before using any parsed member.
///
/// # Errors
/// Returns a distinct header, architecture, image-kind or section-table error.
pub fn inspect_windows_x64_cli(image: &[u8]) -> Result<(), WindowsImageError> {
    use WindowsImageError::{Architecture, Header, ImageKind, SectionTable};
    if image.get(..2) != Some(b"MZ") {
        return Err(Header);
    }
    let raw = image.get(60..64).ok_or(Header)?;
    let offset = u32::from_le_bytes(raw.try_into().map_err(|_| Header)?) as usize;
    let pe = image.get(offset..).ok_or(Header)?;
    if offset < 64 || pe.get(..4) != Some(b"PE\0\0") {
        return Err(Header);
    }
    let coff = pe.get(4..24).ok_or(Header)?;
    let field = |i: usize| u16::from_le_bytes([coff[i], coff[i + 1]]);
    if field(0) != 0x8664 {
        return Err(Architecture);
    }
    let flags = field(18);
    if flags & 0x0002 == 0 || flags & 0x2000 != 0 {
        return Err(ImageKind);
    }

    let optional_len = usize::from(field(16));
    let optional_end = 24 + optional_len;
    let optional = pe.get(24..optional_end).ok_or(Header)?;
    // Fixed PE32+ fields, without assuming a particular data-directory count.
    if optional.len() < 112 {
        return Err(Header);
    }
    if u16::from_le_bytes([optional[0], optional[1]]) != 0x020b {
        return Err(Architecture);
    }
    if u16::from_le_bytes([optional[68], optional[69]]) != 3 {
        return Err(ImageKind);
    }

    let sections = usize::from(field(2));
    if !(1..=96).contains(&sections) || pe.get(optional_end..optional_end + sections * 40).is_none()
    {
        return Err(SectionTable);
    }
    Ok(())
}

#[cfg(test)]
pub(super) fn test_console_image() -> Vec<u8> {
    let mut out = vec![0u8; 64 + 24 + 112 + 40];
    out[..2].copy_from_slice(b"MZ");
    out[60..64].copy_from_slice(&64u32.to_le_bytes());
    out[64..68].copy_from_slice(b"PE\0\0");
    out[68..70].copy_from_slice(&0x8664u16.to_le_bytes());
    out[70..72].copy_from_slice(&1u16.to_le_bytes());
    out[84..86].copy_from_slice(&112u16.to_le_bytes());
    out[86..88].copy_from_slice(&2u16.to_le_bytes());
    out[88..90].copy_from_slice(&0x020bu16.to_le_bytes());
    out[156..158].copy_from_slice(&3u16.to_le_bytes());
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_only_complete_header_and_bounded_section_table() {
        let pe = test_console_image();
        assert_eq!(inspect_windows_x64_cli(&pe), Ok(()));
        for prefix in 0..pe.len() {
            assert!(inspect_windows_x64_cli(&pe[..prefix]).is_err());
        }
        let mut other = pe.clone();
        other[60..64].copy_from_slice(&u32::MAX.to_le_bytes());
        assert_eq!(
            inspect_windows_x64_cli(&other),
            Err(WindowsImageError::Header)
        );
        other = pe;
        other[70..72].copy_from_slice(&97u16.to_le_bytes());
        assert_eq!(
            inspect_windows_x64_cli(&other),
            Err(WindowsImageError::SectionTable)
        );
    }

    #[test]
    fn rejects_wrong_machine_word_size_and_windows_image_kind() {
        use WindowsImageError::{Architecture, ImageKind};
        for (offset, value, expected) in [
            (68, 0xaa64u16, Architecture),
            (88, 0x010b, Architecture),
            (86, 0x2002, ImageKind),
            (86, 0, ImageKind),
            (156, 2, ImageKind),
        ] {
            let mut pe = test_console_image();
            pe[offset..offset + 2].copy_from_slice(&value.to_le_bytes());
            assert_eq!(inspect_windows_x64_cli(&pe), Err(expected));
        }
    }
}
