use super::*;
use crate::release_plan::{ReleaseAsset, ReleaseMetadata, plan_manifest_review};
use crate::signed_manifest::verify_manifest;
use ring::digest::{SHA256, digest};
use ring::signature::{Ed25519KeyPair, KeyPair};
use std::fs;
use std::io::{Seek, Write};
use zip::ZipWriter;
use zip::write::SimpleFileOptions;

fn signed_payload(target: Target, archive: Vec<u8>) -> VerifiedPayload {
    let name = target.archive();
    let size = archive.len() as u64;
    let sha256 = digest(&SHA256, &archive)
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
    let description =
        verify_manifest(&review, public_key, &manifest, key.sign(&manifest).as_ref()).unwrap();
    VerifiedPayload::verify(&description, archive).unwrap()
}

fn zip_file(method: CompressionMethod, items: &[(&str, &[u8])]) -> Vec<u8> {
    let mut zip = ZipWriter::new(Cursor::new(Vec::new()));
    for &(name, contents) in items {
        zip.start_file(
            name,
            SimpleFileOptions::default().compression_method(method),
        )
        .unwrap();
        zip.write_all(contents).unwrap();
    }
    zip.finish().unwrap().into_inner()
}

#[test]
fn signed_zip_reads_the_exact_stored_and_deflated_image() {
    let pe = crate::windows_image::test_console_image();
    for method in [CompressionMethod::Stored, CompressionMethod::Deflated] {
        let payload = signed_payload(Target::WindowsX64, zip_file(method, &[("dm.exe", &pe)]));
        assert_eq!(
            InspectedWindowsCli::from_payload(&payload).unwrap().bytes(),
            pe
        );
    }
}

#[test]
fn refuses_a_different_signed_target_before_parsing() {
    let payload = signed_payload(Target::LinuxGnuX64, b"not a Windows archive".to_vec());
    assert!(matches!(
        InspectedWindowsCli::from_payload(&payload),
        Err(WindowsArchiveError::Target)
    ));
}

#[test]
fn refuses_other_members_and_non_windows_contents() {
    let pe = crate::windows_image::test_console_image();
    for files in [
        vec![("other.exe", pe.as_slice())],
        vec![("dm.exe", pe.as_slice()), ("README.txt", b"description")],
    ] {
        let payload = signed_payload(
            Target::WindowsX64,
            zip_file(CompressionMethod::Stored, &files),
        );
        assert!(matches!(
            InspectedWindowsCli::from_payload(&payload),
            Err(WindowsArchiveError::Member)
        ));
    }
    let payload = signed_payload(
        Target::WindowsX64,
        zip_file(CompressionMethod::Stored, &[("dm.exe", b"plain text")]),
    );
    assert!(matches!(
        InspectedWindowsCli::from_payload(&payload),
        Err(WindowsArchiveError::Image(WindowsImageError::Header))
    ));
}

#[test]
#[ignore = "requires a trusted CI archive and its externally supplied expected SHA-256 of dm.exe"]
fn checks_a_trusted_windows_ci_archive_without_running_it() {
    let archive = std::env::var_os("DM_CI_WINDOWS_ARCHIVE").expect("archive path");
    let exe_sha = std::env::var("DM_CI_WINDOWS_EXE_SHA256").expect("expected digest");
    let payload = signed_payload(Target::WindowsX64, std::fs::read(archive).unwrap());
    let image = InspectedWindowsCli::from_payload(&payload).unwrap();
    let digest = digest(&SHA256, image.bytes())
        .as_ref()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect::<String>();
    assert_eq!(digest, exe_sha);
    let image_len = image.bytes().len() as u64;
    let scratch = tempfile::tempdir().unwrap();
    let existing = scratch.path().join("dm.exe");
    let existing_bytes = b"sentinel: existing file, not an executable";
    std::fs::write(&existing, existing_bytes).unwrap();

    // On Windows, enforce a genuine share conflict on the named file.
    // This is only a disposable sentinel in scratch, never an install path.
    #[cfg(windows)]
    let existing_handle = {
        use std::os::windows::fs::OpenOptionsExt;
        let existing_handle = std::fs::OpenOptions::new()
            .read(true)
            .share_mode(0x1) // FILE_SHARE_READ: no write or delete sharing.
            .open(&existing)
            .unwrap();
        assert_eq!(
            std::fs::OpenOptions::new()
                .write(true)
                .open(&existing)
                .unwrap_err()
                .raw_os_error(),
            Some(32) // ERROR_SHARING_VIOLATION
        );
        existing_handle
    };
    #[cfg(not(windows))]
    let existing_handle = std::fs::File::open(&existing).unwrap();

    let mut staged = image.stage_in(scratch.path()).unwrap();
    assert_eq!(staged.image_len(), image_len);
    staged.verify_contents().unwrap();
    assert_eq!(std::fs::read(&existing).unwrap(), existing_bytes);
    drop(staged);
    assert_eq!(std::fs::read_dir(scratch.path()).unwrap().count(), 1);
    drop(existing_handle);
    assert_eq!(std::fs::read(&existing).unwrap(), existing_bytes);
}

#[test]
fn stages_only_inspected_bytes_and_rechecks_the_same_handle() {
    let pe = crate::windows_image::test_console_image();
    let payload = signed_payload(
        Target::WindowsX64,
        zip_file(CompressionMethod::Deflated, &[("dm.exe", &pe)]),
    );
    let mut staged = InspectedWindowsCli::from_payload(&payload)
        .unwrap()
        .stage()
        .unwrap();
    assert_eq!(staged.image_len(), pe.len() as u64);
    staged.verify_contents().unwrap();
    staged.verify_contents().unwrap();
    staged.file_mut().rewind().unwrap();
    staged.file_mut().write_all(b"!").unwrap();
    assert!(matches!(
        staged.verify_contents(),
        Err(WindowsStageError::Integrity)
    ));
    staged.file_mut().set_len(0).unwrap();
    assert!(matches!(
        staged.verify_contents(),
        Err(WindowsStageError::Integrity)
    ));
}

#[test]
fn stages_in_private_scratch_without_changing_existing_entries() {
    let pe = crate::windows_image::test_console_image();
    let payload = signed_payload(
        Target::WindowsX64,
        zip_file(CompressionMethod::Stored, &[("dm.exe", &pe)]),
    );
    let scratch = tempfile::tempdir().unwrap();
    let sentinel = scratch.path().join("dm.exe");
    fs::write(&sentinel, b"the previous bytes").unwrap();
    let mut staged = InspectedWindowsCli::from_payload(&payload)
        .unwrap()
        .stage_in(scratch.path())
        .unwrap();
    assert_eq!(staged.image_len(), pe.len() as u64);
    staged.verify_contents().unwrap();
    assert_eq!(fs::read(&sentinel).unwrap(), b"the previous bytes");
    drop(staged);
    assert_eq!(fs::read_dir(scratch.path()).unwrap().count(), 1);
    assert_eq!(fs::read(&sentinel).unwrap(), b"the previous bytes");
}

#[test]
fn rejects_relative_file_and_missing_scratch_without_creating_paths() {
    let pe = crate::windows_image::test_console_image();
    let payload = signed_payload(
        Target::WindowsX64,
        zip_file(CompressionMethod::Stored, &[("dm.exe", &pe)]),
    );
    let inspected = || InspectedWindowsCli::from_payload(&payload).unwrap();
    let scratch = tempfile::tempdir().unwrap();
    let file = scratch.path().join("ordinary-file");
    let missing = scratch.path().join("not-yet-created");
    fs::write(&file, b"keep").unwrap();
    assert!(matches!(
        inspected().stage_in(Path::new(".")),
        Err(WindowsStageError::Scratch)
    ));
    assert!(matches!(
        inspected().stage_in(&file),
        Err(WindowsStageError::Scratch)
    ));
    assert!(matches!(
        inspected().stage_in(&missing),
        Err(WindowsStageError::Io(e)) if e.kind() == io::ErrorKind::NotFound
    ));
    assert!(!missing.exists());
    assert_eq!(fs::read(&file).unwrap(), b"keep");
}

#[cfg(unix)]
#[test]
fn refuses_a_symbolic_link_to_a_scratch_directory() {
    let pe = crate::windows_image::test_console_image();
    let payload = signed_payload(
        Target::WindowsX64,
        zip_file(CompressionMethod::Stored, &[("dm.exe", &pe)]),
    );
    let scratch = tempfile::tempdir().unwrap();
    let real = scratch.path().join("real");
    let link = scratch.path().join("alias");
    fs::create_dir(&real).unwrap();
    std::os::unix::fs::symlink(&real, &link).unwrap();
    for alias in [link.clone(), link.join("."), link.join("")] {
        assert!(matches!(
            InspectedWindowsCli::from_payload(&payload)
                .unwrap()
                .stage_in(&alias),
            Err(WindowsStageError::Scratch)
        ));
    }
    assert_eq!(fs::read_dir(real).unwrap().count(), 0);
}
