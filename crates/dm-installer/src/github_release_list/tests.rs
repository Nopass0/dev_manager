use super::*;
use crate::release_plan::PlanError;
use serde_json::{Value, json};

fn new_record(tag: &str) -> Value {
    json!({
        "tag_name": tag,
        "draft": false,
        "prerelease": false,
        "assets": [
            {"name": "dm-release-manifest.json", "size": 125, "state": "uploaded"},
            {"name": "dm-release-manifest.json.sig", "size": 64, "state": "uploaded"},
            {"name": "dm-x86_64-unknown-linux-gnu.tar.gz", "size": 4000, "state": "uploaded"}
        ],
        "name": "Device manager release fixture",
        "body": "Release notes are not a policy input"
    })
}

fn plan(releases: &[Value]) -> Result<Option<ManifestReview>, ReleaseListError> {
    plan_from_github_listing(
        "1.0.0",
        Target::LinuxGnuX64,
        ListingExtent::Complete,
        &serde_json::to_vec(releases).unwrap(),
    )
}

#[test]
fn uses_only_official_paths_and_numeric_stable_order() {
    let mut available = new_record("v1.10.0");
    available["assets"][0]["browser_download_url"] = json!("https://example.invalid/file");
    let mut prerelease = new_record("v3.0.0");
    prerelease["prerelease"] = json!(true);
    let mut draft = new_record("v4.0.0");
    draft["draft"] = json!(true);

    let info = plan(&[draft, available, prerelease, new_record("v1.2.0")])
        .unwrap()
        .unwrap();
    assert_eq!(info.tag, "v1.10.0");
    assert_eq!(info.expected_archive_size, 4000);
    assert_eq!(
        info.manifest_url,
        "https://github.com/Nopass0/dev_manager/releases/download/v1.10.0/dm-release-manifest.json"
    );
}

#[test]
fn staging_asset_on_newest_does_not_select_an_older_release() {
    let mut newest = new_record("v1.2.0");
    newest["assets"][2]["state"] = json!("starter");
    assert_eq!(
        plan(&[newest, new_record("v1.1.0")]),
        Err(ReleaseListError::Policy(
            LatestReviewError::UnreviewableLatest(PlanError::MissingOrInvalidAsset(
                Target::LinuxGnuX64.archive()
            ))
        ))
    );
    assert_eq!(
        plan(&[new_record("v1.2.0"), new_record("v1.2.0")]),
        Err(ReleaseListError::Policy(LatestReviewError::AmbiguousLatest))
    );
}

#[test]
fn incomplete_or_oversized_input_never_returns_a_plan() {
    let valid = serde_json::to_vec(&[new_record("v1.1.0")]).unwrap();
    assert_eq!(
        plan_from_github_listing(
            "1.0.0",
            Target::LinuxGnuX64,
            ListingExtent::Incomplete,
            &valid
        ),
        Err(ReleaseListError::Incomplete)
    );
    let mut body = b"[]".to_vec();
    body.resize(MAX_RELEASE_LIST_BYTES, b' ');
    let parse = |bytes: &[u8]| {
        plan_from_github_listing("1.0.0", Target::LinuxGnuX64, ListingExtent::Complete, bytes)
    };
    assert_eq!(parse(&body), Ok(None));
    body.push(b' ');
    assert_eq!(parse(&body), Err(ReleaseListError::TooLarge));
    assert_eq!(parse(b"[] []"), Err(ReleaseListError::InvalidListing));
}

#[test]
fn limits_records_and_assets_without_using_a_partial_result() {
    let mut records = vec![new_record("v1.0.0"); MAX_RELEASES];
    assert_eq!(plan(&records), Ok(None));
    records.push(new_record("v1.9.0"));
    assert_eq!(plan(&records), Err(ReleaseListError::InvalidListing));

    let mut newest = new_record("v1.2.0");
    let entries = newest["assets"].as_array_mut().unwrap();
    entries.resize(
        MAX_ASSETS,
        json!({"name": "extra", "size": 1, "state": "uploaded"}),
    );
    assert!(plan(&[newest.clone()]).unwrap().is_some());
    newest["assets"]
        .as_array_mut()
        .unwrap()
        .push(json!({"name": "extra", "size": 1, "state": "uploaded"}));
    assert_eq!(
        plan(&[newest, new_record("v1.1.0")]),
        Err(ReleaseListError::InvalidListing)
    );
}

#[test]
fn required_and_duplicate_json_fields_are_rejected() {
    for raw in [
        br#"[{"tag_name":"v1.2.0","draft":false,"assets":[]}]"#.as_slice(),
        br#"[{"tag_name":"v1.2.0","tag_name":"v1.2.1","draft":false,"prerelease":false,"assets":[]}]"#.as_slice(),
        br#"[{"tag_name":"v1.2.0","draft":false,"prerelease":false,"assets":[{"name":"unused","size":-1,"state":"uploaded"}]}]"#.as_slice(),
    ] {
        assert_eq!(
            plan_from_github_listing("1.0.0", Target::LinuxGnuX64, ListingExtent::Complete, raw),
            Err(ReleaseListError::InvalidListing)
        );
    }
}

#[test]
fn newest_release_requires_one_uploaded_raw_ed25519_signature() {
    const NAME: &str = "dm-release-manifest.json.sig";
    let valid = new_record("v1.2.0");
    assert_eq!(
        plan(std::slice::from_ref(&valid)).unwrap().unwrap().tag,
        "v1.2.0"
    );
    let older = new_record("v1.1.0");
    let invalid = Err(ReleaseListError::Policy(
        LatestReviewError::UnreviewableLatest(PlanError::MissingOrInvalidAsset(NAME)),
    ));
    for size in [0, 63, 65, 88, 1024] {
        let mut newest = valid.clone();
        newest["assets"][1]["size"] = json!(size);
        assert_eq!(plan(&[older.clone(), newest]), invalid, "size {size}");
    }
    let mut pending = valid.clone();
    pending["assets"][1]["state"] = json!("starter");
    assert_eq!(plan(&[pending, older.clone()]), invalid);

    let mut duplicate = valid;
    duplicate["assets"]
        .as_array_mut()
        .unwrap()
        .push(json!({"name": NAME, "size": 64, "state": "uploaded"}));
    assert_eq!(plan(&[duplicate, older]), invalid);
}
