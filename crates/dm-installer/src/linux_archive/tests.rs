use super::*;
use crate::release_plan::{ReleaseAsset, ReleaseMetadata, plan_manifest_review};
use crate::signed_manifest::{VerifiedArchive, verify_manifest};
use flate2::{Compression, write::GzEncoder};
use ring::digest::{SHA256, digest};
use ring::signature::{Ed25519KeyPair, KeyPair};
use std::io::{self, Seek, Write};

fn signed_description(target: Target, archive: &[u8]) -> VerifiedArchive {
    let name = target.archive();
    let size = archive.len() as u64;
    let sha256 = digest(&SHA256, archive)
        .as_ref()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect::<String>();
    let manifest = serde_json::to_vec(&serde_json::json!({
        "schema": 1, "repository": "Nopass0/dev_manager", "tag": "v0.9.0",
        "archives": [{"name": name, "size": size, "sha256": sha256}]
    }))
    .unwrap();
    let review = plan_manifest_review(
        "0.8.0",
        target,
        &ReleaseMetadata {
            tag: "v0.9.0",
            draft: false,
            prerelease: false,
            assets: &[
                ReleaseAsset { name, size },
                ReleaseAsset {
                    name: "dm-release-manifest.json",
                    size: manifest.len() as u64,
                },
                ReleaseAsset {
                    name: "dm-release-manifest.json.sig",
                    size: 64,
                },
            ],
        },
    )
    .unwrap();
    // Deterministic offline test key, never a release trust root.
    let key = Ed25519KeyPair::from_seed_unchecked(&[12; 32]).unwrap();
    let public_key = key.public_key().as_ref().try_into().unwrap();
    verify_manifest(&review, public_key, &manifest, key.sign(&manifest).as_ref()).unwrap()
}

fn signed_payload(target: Target, archive: Vec<u8>) -> VerifiedPayload {
    let description = signed_description(target, &archive);
    VerifiedPayload::verify(&description, archive).unwrap()
}

fn gzip(contents: &[u8]) -> Vec<u8> {
    let mut writer = GzEncoder::new(Vec::new(), Compression::default());
    writer.write_all(contents).unwrap();
    writer.finish().unwrap()
}

#[test]
fn keeps_distinct_target_and_member_errors() {
    let not_tar = gzip(&[0u8; BLOCK]);
    let wrong = signed_payload(Target::WindowsX64, not_tar.clone());
    assert!(matches!(
        InspectedLinuxGnuCli::from_payload(&wrong),
        Err(LinuxArchiveError::Target)
    ));
    let wanted = signed_payload(Target::LinuxGnuX64, not_tar);
    assert!(matches!(
        InspectedLinuxGnuCli::from_payload(&wanted),
        Err(LinuxArchiveError::Member)
    ));
}

#[test]
fn canonical_record_reaches_elf_validation() {
    let mut tar = [0u8; RECORD];
    tar[..2].copy_from_slice(b"dm");
    tar[124..135].copy_from_slice(b"00000000003");
    tar[148..156].fill(b' ');
    tar[156] = b'0';
    tar[257..265].copy_from_slice(b"ustar\x0000");
    let checksum: usize = tar[..BLOCK].iter().map(|&byte| usize::from(byte)).sum();
    tar[148..156].copy_from_slice(format!("{checksum:06o}\0 ").as_bytes());
    tar[BLOCK..BLOCK + 3].copy_from_slice(b"abc");
    assert!(matches!(
        inspect(&gzip(&tar)),
        Err(LinuxArchiveError::Image(LinuxImageError::Header))
    ));
    assert!(matches!(
        inspect(&gzip(&tar[..2 * BLOCK])),
        Err(LinuxArchiveError::Read(_))
    ));
}

#[test]
#[ignore = "requires exact CI archive and independently known member digest"]
fn reads_trusted_linux_ci_archive_without_launching() {
    use crate::archive_check::ArchiveError;

    struct Fragmented<'a> {
        file: &'a mut std::fs::File,
        remaining: usize,
        eof_failure: Option<io::ErrorKind>,
    }

    impl Read for Fragmented<'_> {
        fn read(&mut self, buffer: &mut [u8]) -> io::Result<usize> {
            if self.remaining == 0 {
                assert_eq!(
                    buffer.len(),
                    1,
                    "the final check must read at most one byte"
                );
                if let Some(kind) = self.eof_failure.take() {
                    return Err(kind.into());
                }
            }
            let chunk = buffer.len().min(4001);
            let got = self.file.read(&mut buffer[..chunk])?;
            self.remaining -= got;
            Ok(got)
        }
    }

    let mut file =
        std::fs::File::open(std::env::var_os("DM_CI_LINUX_GNU_ARCHIVE").unwrap()).unwrap();
    let mut raw = Vec::new();
    (&mut file)
        .take(128 * 1024 * 1024 + 1)
        .read_to_end(&mut raw)
        .unwrap();
    assert!(raw.len() <= 128 * 1024 * 1024);
    let description = signed_description(Target::LinuxGnuX64, &raw);
    let remaining = raw.len();
    drop(raw);
    let fail = |file: &mut std::fs::File, kind| {
        file.rewind().unwrap();
        let mut reader = Fragmented {
            file,
            remaining,
            eof_failure: Some(kind),
        };
        let result = VerifiedPayload::from_reader(&description, &mut reader);
        assert_eq!(reader.remaining, 0, "must consume the full signed body");
        assert!(reader.eof_failure.is_none(), "must exercise the final read");
        result
    };
    assert!(matches!(
        fail(&mut file, io::ErrorKind::PermissionDenied),
        Err(ArchiveError::Read(error)) if error.kind() == io::ErrorKind::PermissionDenied
    ));
    println!("DM_LINUX_SIGNED_CI_EOF_ERROR_REFUSED");
    let payload = fail(&mut file, io::ErrorKind::Interrupted).unwrap();
    let image = InspectedLinuxGnuCli::from_payload(&payload).unwrap();
    let actual = digest(&SHA256, image.bytes())
        .as_ref()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect::<String>();
    assert_eq!(actual, std::env::var("DM_CI_LINUX_GNU_EXE_SHA256").unwrap());
    println!("DM_LINUX_SIGNED_CI_ARCHIVE_MEMBER_PASS {actual}");
    let image_len = image.bytes().len() as u64;
    let scratch = tempfile::tempdir().unwrap();
    let neighbor = scratch.path().join("leave untouched");
    std::fs::write(&neighbor, b"original").unwrap();
    {
        let second = InspectedLinuxGnuCli::from_payload(&payload).unwrap();
        let mut first = image.stage_in(scratch.path()).unwrap();
        let mut second = second.stage_in(scratch.path()).unwrap();
        assert_eq!(first.image_len(), image_len);
        assert_eq!(second.image_len(), image_len);
        #[cfg(unix)]
        {
            use std::os::unix::fs::{MetadataExt, PermissionsExt};
            let a = first.file_mut().metadata().unwrap();
            let b = second.file_mut().metadata().unwrap();
            assert_eq!(a.permissions().mode() & 0o111, 0);
            assert_eq!(b.permissions().mode() & 0o111, 0);
            assert_ne!((a.dev(), a.ino()), (b.dev(), b.ino()), "independent files");
        }
        first.verify_contents().unwrap();
        second.verify_contents().unwrap();
        drop(first);
        second.verify_contents().unwrap();
        assert_eq!(std::fs::read(&neighbor).unwrap(), b"original");
        println!("DM_LINUX_INDEPENDENT_OFFLINE_STAGES_PASS");
    }
    let entries: Vec<_> = scratch
        .path()
        .read_dir()
        .unwrap()
        .map(|entry| entry.unwrap().path())
        .collect();
    assert_eq!(entries, [neighbor]);
    println!("DM_LINUX_CI_OFFLINE_STAGE_PASS {image_len}");
}
