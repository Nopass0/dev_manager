//! Read-only policy for reviewing an official Dev Manager release.
//!
//! This module plans manifest verification. It neither verifies a signature
//! nor downloads, extracts, installs or executes anything.

pub(super) const MAX_ASSETS: usize = 64;
pub(super) const MAX_RELEASES: usize = 64;
const MANIFEST: &str = "dm-release-manifest.json";
const SIGNATURE: &str = "dm-release-manifest.json.sig";
pub(super) const MAX_MANIFEST_BYTES: u64 = 32 * 1024;
pub(super) const RAW_SIGNATURE_BYTES: usize = 64;
pub(super) const MAX_ARCHIVE_BYTES: u64 = 128 * 1024 * 1024;
const OFFICIAL_DOWNLOAD_ROOT: &str = "https://github.com/Nopass0/dev_manager/releases/download";

#[derive(Debug, PartialEq, Eq, PartialOrd, Ord)]
struct StableVersion([u64; 3]);

impl StableVersion {
    fn parse(value: &str) -> Option<Self> {
        let value = value.strip_prefix('v').unwrap_or(value);
        let mut parts = value.split('.');
        let mut version = [0; 3];
        for number in &mut version {
            let part = parts.next()?;
            if part.is_empty()
                || (part.len() > 1 && part.starts_with('0'))
                || !part.bytes().all(|b| b.is_ascii_digit())
            {
                return None;
            }
            *number = part.parse().ok()?;
        }
        parts.next().is_none().then_some(Self(version))
    }
}

/// A release build target supported by the policy, not a claim a release exists.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Target {
    WindowsX64,
    LinuxGnuX64,
    MacArm64,
}

impl Target {
    pub(super) const ALL: [Self; 3] = [Self::WindowsX64, Self::LinuxGnuX64, Self::MacArm64];

    /// Select the release target matching this binary's build configuration.
    ///
    /// Returns `None` when OS, architecture or ABI is not supported. This is
    /// not host probing: under emulation it still follows the binary's target.
    /// It does not select a fallback ABI or prove an archive is available.
    ///
    /// ```
    /// use dm_installer::release_plan::Target;
    ///
    /// match Target::current() {
    ///     Some(target) => println!("Review updates for {target:?}"),
    ///     None => println!("Keep the current build"),
    /// }
    /// ```
    pub fn current() -> Option<Self> {
        Self::from_triple(env!("DM_INSTALLER_BUILD_TARGET"))
    }

    fn from_triple(triple: &str) -> Option<Self> {
        match triple {
            "x86_64-pc-windows-msvc" => Some(Self::WindowsX64),
            "x86_64-unknown-linux-gnu" => Some(Self::LinuxGnuX64),
            "aarch64-apple-darwin" => Some(Self::MacArm64),
            _ => None,
        }
    }

    pub(super) fn archive(self) -> &'static str {
        match self {
            Self::WindowsX64 => "dm-x86_64-pc-windows-msvc.zip",
            Self::LinuxGnuX64 => "dm-x86_64-unknown-linux-gnu.tar.gz",
            Self::MacArm64 => "dm-aarch64-apple-darwin.tar.gz",
        }
    }
}

/// Why a release cannot reach manifest review.
#[derive(Debug, PartialEq, Eq)]
pub enum PlanError {
    InvalidInstalledVersion,
    TooLarge,
    NotStable,
    NotNewer,
    MissingOrInvalidAsset(&'static str),
}

/// Candidate metadata for a later signature-verification stage.
/// This is deliberately not an authorization to install an executable.
#[derive(Debug, PartialEq, Eq)]
pub struct ManifestReview {
    pub tag: String,
    pub manifest_url: String,
    pub signature_url: String,
    pub expected_archive_name: &'static str,
    /// Advertised archive length; the signed manifest must agree.
    pub expected_archive_size: u64,
}

/// Typed metadata from one release; no external URLs are accepted.
pub struct ReleaseMetadata<'a> {
    pub tag: &'a str,
    pub draft: bool,
    pub prerelease: bool,
    pub assets: &'a [ReleaseAsset<'a>],
}

/// An asset caption and advertised length, not proof of content.
#[derive(Clone)]
pub struct ReleaseAsset<'a> {
    pub name: &'a str,
    pub size: u64,
}

fn check_asset(
    assets: &[ReleaseAsset<'_>],
    name: &'static str,
    limit: u64,
) -> Result<u64, PlanError> {
    let mut found = assets.iter().filter(|asset| asset.name == name);
    let first = found.next().ok_or(PlanError::MissingOrInvalidAsset(name))?;
    if first.size == 0 || first.size > limit || found.next().is_some() {
        return Err(PlanError::MissingOrInvalidAsset(name));
    }
    Ok(first.size)
}

/// Decide whether one official GitHub Releases entry is worth reviewing.
///
/// The inputs are the installed stable version, the intended build target and
/// typed release metadata. Reject older, incomplete or ambiguous releases.
/// The returned URLs use only the fixed official repository; untrusted URL fields
/// are ignored. This function does not make network calls or write files.
pub fn plan_manifest_review(
    installed: &str,
    target: Target,
    release: &ReleaseMetadata<'_>,
) -> Result<ManifestReview, PlanError> {
    let installed = StableVersion::parse(installed).ok_or(PlanError::InvalidInstalledVersion)?;
    if release.assets.len() > MAX_ASSETS || release.tag.len() > 64 {
        return Err(PlanError::TooLarge);
    }
    if release.draft || release.prerelease || !release.tag.starts_with('v') {
        return Err(PlanError::NotStable);
    }
    let version = StableVersion::parse(&release.tag).ok_or(PlanError::NotStable)?;
    if version <= installed {
        return Err(PlanError::NotNewer);
    }
    let archive_size = check_asset(release.assets, target.archive(), MAX_ARCHIVE_BYTES)?;
    check_asset(release.assets, MANIFEST, MAX_MANIFEST_BYTES)?;
    let signature_bytes = RAW_SIGNATURE_BYTES as u64;
    if check_asset(release.assets, SIGNATURE, signature_bytes)? != signature_bytes {
        return Err(PlanError::MissingOrInvalidAsset(SIGNATURE));
    }
    let base = format!("{OFFICIAL_DOWNLOAD_ROOT}/{}", release.tag);
    Ok(ManifestReview {
        tag: release.tag.to_owned(),
        manifest_url: format!("{base}/{MANIFEST}"),
        signature_url: format!("{base}/{SIGNATURE}"),
        expected_archive_name: target.archive(),
        expected_archive_size: archive_size,
    })
}

/// Why a bounded set of official release records cannot be reviewed.
#[derive(Debug, PartialEq, Eq)]
pub enum LatestReviewError {
    /// The running version is not a supported stable version.
    InvalidInstalledVersion,
    /// More than 64 records were provided. No partial page was used.
    TooManyReleases,
    /// More than one published record claimed the highest newer stable version.
    AmbiguousLatest,
    /// The highest version could not be reviewed. No lower version was substituted.
    UnreviewableLatest(PlanError),
}

/// Plan the highest newer published stable release from at most 64 records.
///
/// Supply records from the official repository; ordering is not trusted, and
/// drafts, prereleases and malformed stable tags are ignored. Returns
/// `Ok(None)` if no newer stable release exists. Duplicate top versions and
/// missing or invalid assets on the top release fail closed; an earlier
/// version is never chosen as a fallback. This does not read network pages,
/// verify a signature, or authorize installation.
///
/// ```
/// use dm_installer::release_plan::{plan_latest_manifest_review, Target};
/// assert_eq!(plan_latest_manifest_review("1.2.0", Target::WindowsX64, &[]), Ok(None));
/// ```
pub fn plan_latest_manifest_review(
    installed: &str,
    target: Target,
    releases: &[ReleaseMetadata<'_>],
) -> Result<Option<ManifestReview>, LatestReviewError> {
    let installed_version =
        StableVersion::parse(installed).ok_or(LatestReviewError::InvalidInstalledVersion)?;
    if releases.len() > MAX_RELEASES {
        return Err(LatestReviewError::TooManyReleases);
    }

    let mut latest: Option<(StableVersion, &ReleaseMetadata<'_>, bool)> = None;
    for release in releases {
        if release.draft
            || release.prerelease
            || !release.tag.starts_with('v')
            || release.tag.len() > 64
        {
            continue;
        }
        let Some(version) = StableVersion::parse(release.tag) else {
            continue;
        };
        if version <= installed_version {
            continue;
        }
        match &mut latest {
            Some((best, _, duplicate)) if *best == version => *duplicate = true,
            Some((best, _, _)) if *best > version => (),
            _ => latest = Some((version, release, false)),
        }
    }

    match latest {
        None => Ok(None),
        Some((_, _, true)) => Err(LatestReviewError::AmbiguousLatest),
        Some((_, release, false)) => plan_manifest_review(installed, target, release)
            .map(Some)
            .map_err(LatestReviewError::UnreviewableLatest),
    }
}

#[cfg(test)]
mod tests;
