use super::*;

fn assets() -> Vec<ReleaseAsset<'static>> {
    vec![
        ReleaseAsset {
            name: Target::WindowsX64.archive(),
            size: 100,
        },
        ReleaseAsset {
            name: MANIFEST,
            size: 500,
        },
        ReleaseAsset {
            name: SIGNATURE,
            size: 64,
        },
    ]
}

fn review(
    tag: &str,
    target: Target,
    assets: &[ReleaseAsset<'_>],
) -> Result<ManifestReview, PlanError> {
    plan_manifest_review(
        "1.1.0",
        target,
        &ReleaseMetadata {
            tag,
            draft: false,
            prerelease: false,
            assets,
        },
    )
}

#[test]
fn returns_the_fixed_manifest_review_urls_not_an_install_action() {
    let result = review("v1.2.0", Target::WindowsX64, &assets()).unwrap();
    assert_eq!(result.tag, "v1.2.0");
    assert_eq!(
        result.manifest_url,
        format!("{OFFICIAL_DOWNLOAD_ROOT}/v1.2.0/{MANIFEST}")
    );
    assert_eq!(
        result.signature_url,
        format!("{OFFICIAL_DOWNLOAD_ROOT}/v1.2.0/{SIGNATURE}")
    );
    assert_eq!(result.expected_archive_name, Target::WindowsX64.archive());
}

#[test]
fn rejects_old_equal_preview_and_noncanonical_releases() {
    for tag in ["v1.1.0", "v0.8.0"] {
        assert_eq!(
            review(tag, Target::WindowsX64, &assets()),
            Err(PlanError::NotNewer)
        );
    }
    for tag in ["v1.2", "v1.02.0", "vv1.2.0", "v1.2.0-rc.1", "v1.2.0+build"] {
        assert_eq!(
            review(tag, Target::WindowsX64, &assets()),
            Err(PlanError::NotStable)
        );
    }
    for (draft, prerelease) in [(true, false), (false, true)] {
        let data = ReleaseMetadata {
            tag: "v1.2.0",
            draft,
            prerelease,
            assets: &assets(),
        };
        assert_eq!(
            plan_manifest_review("1.1.0", Target::WindowsX64, &data),
            Err(PlanError::NotStable)
        );
    }
}

#[test]
fn rejects_missing_foreign_duplicate_or_oversized_assets() {
    assert_eq!(
        review("v1.2.0", Target::LinuxGnuX64, &assets()),
        Err(PlanError::MissingOrInvalidAsset(
            Target::LinuxGnuX64.archive()
        ))
    );
    let no_signature = &assets()[..2];
    assert_eq!(
        review("v1.2.0", Target::WindowsX64, no_signature),
        Err(PlanError::MissingOrInvalidAsset(SIGNATURE))
    );
    let mut item = assets();
    item[1].size = MAX_MANIFEST_BYTES + 1;
    assert_eq!(
        review("v1.2.0", Target::WindowsX64, &item),
        Err(PlanError::MissingOrInvalidAsset(MANIFEST))
    );
    let mut item = assets();
    item.push(ReleaseAsset {
        name: MANIFEST,
        size: 500,
    });
    assert_eq!(
        review("v1.2.0", Target::WindowsX64, &item),
        Err(PlanError::MissingOrInvalidAsset(MANIFEST))
    );
    assert_eq!(
        review(
            "v1.2.0",
            Target::WindowsX64,
            &vec![item[0].clone(); MAX_ASSETS + 1]
        ),
        Err(PlanError::TooLarge)
    );
}

#[test]
fn target_selection_does_not_guess_an_abi_or_an_architecture() {
    for (triple, expected) in [
        ("x86_64-pc-windows-msvc", Some(Target::WindowsX64)),
        ("x86_64-unknown-linux-gnu", Some(Target::LinuxGnuX64)),
        ("aarch64-apple-darwin", Some(Target::MacArm64)),
        ("x86_64-unknown-linux-musl", None),
        ("x86_64-unknown-linux-gnux32", None),
        ("aarch64-unknown-linux-gnu", None),
        ("x86_64-pc-windows-gnu", None),
        ("x86_64-uwp-windows-msvc", None),
        ("aarch64-pc-windows-msvc", None),
        ("x86_64-apple-darwin", None),
        ("x86_64-unknown-freebsd", None),
    ] {
        assert_eq!(Target::from_triple(triple), expected);
    }
}

#[test]
fn build_dispatch_matches_cargos_built_in_target() {
    let actual = Target::current().map(Target::archive);
    let expected = match env!("DM_INSTALLER_BUILD_TARGET") {
        "x86_64-unknown-linux-gnu" => Some("dm-x86_64-unknown-linux-gnu.tar.gz"),
        "x86_64-pc-windows-msvc" => Some("dm-x86_64-pc-windows-msvc.zip"),
        "aarch64-apple-darwin" => Some("dm-aarch64-apple-darwin.tar.gz"),
        _ => None,
    };
    assert_eq!(actual, expected);
}

#[test]
fn linux_gnu_release_does_not_fall_back_to_a_legacy_musl_caption() {
    let mut item = assets();
    item[0].name = "dm-x86_64-unknown-linux-musl.tar.gz";
    let expected = Target::LinuxGnuX64.archive();
    assert_eq!(
        review("v1.2.0", Target::LinuxGnuX64, &item),
        Err(PlanError::MissingOrInvalidAsset(expected))
    );
    item.push(ReleaseAsset {
        name: expected,
        size: 100,
    });
    let v = review("v1.2.0", Target::LinuxGnuX64, &item).unwrap();
    assert_eq!(v.expected_archive_name, expected);
}
