//! Bounded, offline decoding of the GitHub Releases REST listing.
//! This is not a GitHub client and does not authenticate the input source.

use crate::release_plan::{
    LatestReviewError, MAX_ASSETS, MAX_RELEASES, ManifestReview, ReleaseAsset, ReleaseMetadata,
    Target, plan_latest_manifest_review,
};
use serde::de::{Error as _, IgnoredAny, SeqAccess, Visitor};
use serde::{Deserialize, Deserializer};
use std::fmt;
use std::marker::PhantomData;

/// Maximum input size of a complete uncompressed response body.
pub const MAX_RELEASE_LIST_BYTES: usize = 256 * 1024;

/// Whether the upstream caller has accounted for all pages.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ListingExtent {
    /// The body contains the complete listing (not a partial page).
    Complete,
    /// At least one more page exists, or pagination was not checked.
    Incomplete,
}

/// Why no signed-manifest review can be planned from the input bytes.
#[derive(Debug, PartialEq, Eq, thiserror::Error)]
pub enum ReleaseListError {
    #[error("release listing is incomplete")]
    Incomplete,
    #[error("release listing exceeds the allowed body size")]
    TooLarge,
    #[error("release listing has invalid fields or too many records or assets")]
    InvalidListing,
    #[error("latest stable release cannot be reviewed: {0:?}")]
    Policy(LatestReviewError),
}

struct BoundedList<T, const N: usize>(Vec<T>);

impl<'de, T: Deserialize<'de>, const N: usize> Deserialize<'de> for BoundedList<T, N> {
    fn deserialize<D: Deserializer<'de>>(input: D) -> Result<Self, D::Error> {
        struct Bound<T, const N: usize>(PhantomData<T>);
        impl<'de, T: Deserialize<'de>, const N: usize> Visitor<'de> for Bound<T, N> {
            type Value = BoundedList<T, N>;

            fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
                write!(f, "a sequence of at most {N} entries")
            }

            fn visit_seq<A: SeqAccess<'de>>(self, mut seq: A) -> Result<Self::Value, A::Error> {
                let mut entries = Vec::new();
                while entries.len() < N {
                    match seq.next_element()? {
                        Some(value) => entries.push(value),
                        None => return Ok(BoundedList(entries)),
                    }
                }
                if seq.next_element::<IgnoredAny>()?.is_some() {
                    return Err(A::Error::custom("release list limit exceeded"));
                }
                Ok(BoundedList(entries))
            }
        }
        input.deserialize_seq(Bound::<T, N>(PhantomData))
    }
}

#[derive(Deserialize)]
struct Record {
    tag_name: String,
    draft: bool,
    prerelease: bool,
    assets: BoundedList<Asset, MAX_ASSETS>,
}

#[derive(Deserialize)]
struct Asset {
    name: String,
    size: u64,
    state: String,
}

/// Decode a complete official release listing and plan manifest review.
///
/// The caller must obtain and authenticate the listing from the official
/// repository, confirm that it is complete, and bound any decompression before
/// handing over its bytes. Download URLs and other unused fields are ignored.
/// Non-uploaded assets cannot satisfy required files. There are no requests,
/// signature checks, or filesystem writes inside this function.
///
/// # Errors
/// Rejects incomplete, oversized, invalid, or ambiguous listings and never
/// substitutes a lower version when the highest stable record is unreviewable.
///
/// ```
/// use dm_installer::github_release_list::{ListingExtent, plan_from_github_listing};
/// use dm_installer::release_plan::Target;
/// let plan = plan_from_github_listing("1.2.0", Target::WindowsX64, ListingExtent::Complete, b"[]");
/// assert_eq!(plan, Ok(None));
/// ```
pub fn plan_from_github_listing(
    installed: &str,
    target: Target,
    extent: ListingExtent,
    json: &[u8],
) -> Result<Option<ManifestReview>, ReleaseListError> {
    if extent != ListingExtent::Complete {
        return Err(ReleaseListError::Incomplete);
    }
    if json.len() > MAX_RELEASE_LIST_BYTES {
        return Err(ReleaseListError::TooLarge);
    }
    let BoundedList(records) = serde_json::from_slice::<BoundedList<Record, MAX_RELEASES>>(json)
        .map_err(|_| ReleaseListError::InvalidListing)?;
    let assets: Vec<Vec<_>> = records
        .iter()
        .map(|record| {
            record
                .assets
                .0
                .iter()
                .map(|asset| ReleaseAsset {
                    name: &asset.name,
                    size: if asset.state == "uploaded" {
                        asset.size
                    } else {
                        0
                    },
                })
                .collect()
        })
        .collect();
    let metadata: Vec<_> = records
        .iter()
        .zip(&assets)
        .map(|(record, assets)| ReleaseMetadata {
            tag: &record.tag_name,
            draft: record.draft,
            prerelease: record.prerelease,
            assets,
        })
        .collect();
    plan_latest_manifest_review(installed, target, &metadata).map_err(ReleaseListError::Policy)
}

#[cfg(test)]
mod tests;
