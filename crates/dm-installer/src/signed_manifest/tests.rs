use super::*;
use crate::release_plan::{ReleaseAsset, ReleaseMetadata, plan_manifest_review};
use ring::signature::{Ed25519KeyPair, KeyPair};
use serde_json::{Value, json};

const ARCHIVE: &str = "dm-x86_64-unknown-linux-gnu.tar.gz";

fn fixture_key(seed: u8) -> Ed25519KeyPair {
    // A deterministic test-only key, never shipped as a release trust root.
    Ed25519KeyPair::from_seed_unchecked(&[seed; 32]).unwrap()
}

fn manifest() -> Value {
    json!({
        "schema": 1, "repository": REPOSITORY, "tag": "v0.9.0",
        "archives": [{"name": ARCHIVE, "size": 7, "sha256": "ab".repeat(32)}]
    })
}

fn review() -> ManifestReview {
    review_for_size(7)
}

fn review_for_size(archive_size: u64) -> ManifestReview {
    plan_manifest_review(
        "0.8.0",
        Target::LinuxGnuX64,
        &ReleaseMetadata {
            tag: "v0.9.0",
            draft: false,
            prerelease: false,
            assets: &[
                ReleaseAsset {
                    name: ARCHIVE,
                    size: archive_size,
                },
                ReleaseAsset {
                    name: "dm-release-manifest.json",
                    size: 256,
                },
                ReleaseAsset {
                    name: "dm-release-manifest.json.sig",
                    size: 64,
                },
            ],
        },
    )
    .unwrap()
}

fn verify(json: &[u8]) -> Result<VerifiedArchive, ManifestError> {
    let signing = fixture_key(7);
    let key = signing.public_key().as_ref().try_into().unwrap();
    verify_manifest(&review(), key, json, signing.sign(json).as_ref())
}

#[test]
fn accepts_raw_signature_and_matches_release_archive() {
    let proof = verify(&serde_json::to_vec(&manifest()).unwrap()).unwrap();
    assert_eq!(proof.size(), 7);
    assert_eq!(proof.sha256(), &[0xab; 32]);
}

#[test]
fn rejects_wrong_key_edited_bytes_and_bad_lengths() {
    let signing = fixture_key(7);
    let json = serde_json::to_vec(&manifest()).unwrap();
    let sig = signing.sign(&json);
    let key = signing.public_key().as_ref().try_into().unwrap();
    let wrong = fixture_key(8);
    let wrong_key = wrong.public_key().as_ref().try_into().unwrap();
    assert_eq!(
        verify_manifest(&review(), wrong_key, &json, sig.as_ref()),
        Err(ManifestError::InvalidSignature)
    );
    let mut edited = json.clone();
    edited.push(b' ');
    assert_eq!(
        verify_manifest(&review(), key, &edited, sig.as_ref()),
        Err(ManifestError::InvalidSignature)
    );
    assert_eq!(
        verify_manifest(&review(), key, &json, &sig.as_ref()[..63]),
        Err(ManifestError::InvalidLength)
    );
    for invalid in [vec![], vec![b' '; MAX_MANIFEST_BYTES as usize + 1]] {
        assert_eq!(
            verify_manifest(&review(), key, &invalid, sig.as_ref()),
            Err(ManifestError::InvalidLength)
        );
    }
}

#[test]
fn rejects_signed_cross_release_and_size_confusion() {
    let baseline = manifest();
    for (path, value) in [
        ("/repository", json!("elsewhere/dev_manager")),
        ("/tag", json!("v0.8.9")),
        ("/archives/0/size", json!(8)),
        ("/archives/0/name", json!("dm-x86_64-pc-windows-msvc.zip")),
    ] {
        let mut bad = baseline.clone();
        *bad.pointer_mut(path).unwrap() = value;
        assert_eq!(
            verify(&serde_json::to_vec(&bad).unwrap()),
            Err(ManifestError::UnexpectedRelease),
            "{path}"
        );
    }
}

#[test]
fn rejects_signed_ambiguous_or_malformed_documents() {
    let baseline = manifest();
    let mut duplicate = baseline.clone();
    duplicate["archives"]
        .as_array_mut()
        .unwrap()
        .push(baseline["archives"][0].clone());
    let mut unknown = baseline.clone();
    unknown["key"] = json!("untrusted");
    let mut bad_hash = baseline.clone();
    bad_hash["archives"][0]["sha256"] = json!("AB".repeat(32));
    let mut bad_path = baseline.clone();
    bad_path["archives"][0]["name"] = json!("../../dm");
    let mut bad_size = baseline.clone();
    bad_size["archives"][0]["size"] = json!(MAX_ARCHIVE_BYTES + 1);
    let mut bad_schema = baseline.clone();
    bad_schema["schema"] = json!(2);
    for bad in [duplicate, unknown, bad_hash, bad_path, bad_size, bad_schema] {
        assert_eq!(
            verify(&serde_json::to_vec(&bad).unwrap()),
            Err(ManifestError::InvalidManifest)
        );
    }
    let duplicate_json_key =
        serde_json::to_string(&baseline)
            .unwrap()
            .replacen("{", "{\"schema\":1,", 1);
    assert_eq!(
        verify(duplicate_json_key.as_bytes()),
        Err(ManifestError::InvalidManifest)
    );
}

#[test]
fn checks_signed_archive_across_chunks_and_rejects_modified_bytes() {
    use crate::archive_check::{ArchiveError, VerifiedPayload, verify_archive_bytes};
    use ring::digest::{SHA256, digest};

    let data: Vec<_> = (0..65_793u32)
        .map(|n| (n.wrapping_mul(31) % 251) as u8)
        .collect();
    let hash: String = digest(&SHA256, &data)
        .as_ref()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    let mut document = manifest();
    document["archives"][0]["sha256"] = json!(hash);
    document["archives"][0]["size"] = json!(data.len());
    let json = serde_json::to_vec(&document).unwrap();
    let signing = fixture_key(7);
    let key = signing.public_key().as_ref().try_into().unwrap();
    let description = verify_manifest(
        &review_for_size(data.len() as u64),
        key,
        &json,
        signing.sign(&json).as_ref(),
    )
    .unwrap();

    assert!(verify_archive_bytes(&description, &mut data.as_slice()).is_ok());
    let owned = data.clone();
    let backing = owned.as_ptr();
    let verified = VerifiedPayload::verify(&description, owned).unwrap();
    let mut supplied = std::io::Cursor::new(&data);
    let streamed = VerifiedPayload::from_reader(&description, &mut supplied).unwrap();
    assert_eq!(streamed.bytes(), data);
    assert_eq!(supplied.position(), description.size());
    let mut altered = data.clone();
    altered[17] ^= 1;
    assert!(matches!(
        VerifiedPayload::from_reader(&description, &mut altered.as_slice()),
        Err(ArchiveError::DigestMismatch)
    ));
    let mut cut = &data[..data.len() - 1];
    assert!(matches!(
        VerifiedPayload::from_reader(&description, &mut cut),
        Err(ArchiveError::ShortArchive)
    ));
    let mut extra = data.clone();
    extra.extend_from_slice(&[7, 8, 9]);
    let mut extra = std::io::Cursor::new(extra);
    assert!(matches!(
        VerifiedPayload::from_reader(&description, &mut extra),
        Err(ArchiveError::TrailingData)
    ));
    assert_eq!(extra.position(), description.size() + 1);
    assert_eq!(verified.bytes().as_ptr(), backing);
    assert_eq!(verified.bytes(), data.as_slice());
    let mut replaced = data.clone();
    replaced[0] ^= 1;
    assert!(matches!(
        VerifiedPayload::verify(&description, replaced),
        Err(ArchiveError::DigestMismatch)
    ));
    assert!(matches!(
        VerifiedPayload::verify(&description, data[..data.len() - 1].to_vec()),
        Err(ArchiveError::ShortArchive)
    ));
    let mut extended = data.clone();
    extended.push(0);
    assert!(matches!(
        VerifiedPayload::verify(&description, extended),
        Err(ArchiveError::TrailingData)
    ));

    let mut edited = data.clone();
    edited[32_768] ^= 1;
    assert!(matches!(
        verify_archive_bytes(&description, &mut edited.as_slice()),
        Err(ArchiveError::DigestMismatch)
    ));
    assert!(matches!(
        verify_archive_bytes(&description, &mut &data[..data.len() - 1]),
        Err(ArchiveError::ShortArchive)
    ));
    let mut extra = data.clone();
    extra.extend_from_slice(&[0, 1, 2]);
    let mut remaining = extra.as_slice();
    assert!(matches!(
        verify_archive_bytes(&description, &mut remaining),
        Err(ArchiveError::TrailingData)
    ));
    assert_eq!(
        remaining,
        &[1, 2],
        "reads only one byte past the signed size"
    );

    use std::io::{self, Read};
    struct InterruptThenShort<'a> {
        data: &'a [u8],
        first: bool,
    }
    impl Read for InterruptThenShort<'_> {
        fn read(&mut self, out: &mut [u8]) -> io::Result<usize> {
            if std::mem::take(&mut self.first) {
                return Err(io::ErrorKind::Interrupted.into());
            }
            let len = out.len().min(113);
            self.data.read(&mut out[..len])
        }
    }
    let mut short = InterruptThenShort {
        data: &data,
        first: true,
    };
    assert!(verify_archive_bytes(&description, &mut short).is_ok());

    struct CannotConfirmEof;
    impl Read for CannotConfirmEof {
        fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
            Err(io::ErrorKind::BrokenPipe.into())
        }
    }
    assert!(
        matches!(verify_archive_bytes(&description, &mut data.as_slice().chain(CannotConfirmEof)),
                     Err(ArchiveError::Read(err)) if err.kind() == io::ErrorKind::BrokenPipe)
    );
}

#[test]
fn retains_the_selected_signed_target_for_either_payload_constructor() {
    use crate::archive_check::VerifiedPayload;
    use ring::digest::{SHA256, digest};

    // Deliberately use the same bytes for every entry: comparing hashes
    // alone cannot recover which target the release planner selected.
    let data = b"fixture, not a binary";
    let hash: String = digest(&SHA256, data)
        .as_ref()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    let mut assets = vec![
        ReleaseAsset {
            name: "dm-release-manifest.json",
            size: 256,
        },
        ReleaseAsset {
            name: "dm-release-manifest.json.sig",
            size: 64,
        },
    ];
    assets.extend(Target::ALL.map(|target| ReleaseAsset {
        name: target.archive(),
        size: data.len() as u64,
    }));
    let mut document = manifest();
    document["archives"] = json!(Target::ALL.map(|target| json!({
        "name": target.archive(), "size": data.len(), "sha256": hash
    })));
    let json = serde_json::to_vec(&document).unwrap();
    let signing = fixture_key(7);
    let key = signing.public_key().as_ref().try_into().unwrap();
    let sig = signing.sign(&json);
    for target in Target::ALL {
        let review = plan_manifest_review(
            "0.8.0",
            target,
            &ReleaseMetadata {
                tag: "v0.9.0",
                draft: false,
                prerelease: false,
                assets: &assets,
            },
        )
        .unwrap();
        let description = verify_manifest(&review, key, &json, sig.as_ref()).unwrap();
        assert_eq!(description.target(), target);
        for payload in [
            VerifiedPayload::verify(&description, data.to_vec()).unwrap(),
            VerifiedPayload::from_reader(&description, &mut data.as_slice()).unwrap(),
        ] {
            assert_eq!(payload.target(), target);
            assert_eq!(payload.bytes(), data);
        }
    }
}
