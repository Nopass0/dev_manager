use super::*;
use crate::release_plan::{ReleaseAsset, ReleaseMetadata, Target, plan_manifest_review};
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
                    size: 7,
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
