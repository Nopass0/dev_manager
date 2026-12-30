//! Bounded startup snapshot. Remote inputs do not appear in filesystem calls.

use crate::markers::{self, Marker};
use serde::Serialize;
use std::collections::BTreeSet;
use std::fs::{self, File, Metadata};
use std::io::{self, Read};
use std::path::{Component, Path, PathBuf};

pub(crate) const MAX_FILES: usize = 64;
// Four 512-byte IDs keep both JSON representations under the stdio frame budget,
// even when quote characters have to be escaped in the text representation.
pub(crate) const MAX_SOURCE_IDS_PER_PAGE: usize = 4;
pub(crate) const MAX_PROJECT_NAME_CHARS: usize = 128;
const MAX_FILE_BYTES: usize = 128 * 1024;
const MAX_QUERY_BYTES: usize = 256;
pub(crate) const MAX_RESULTS: usize = 100;
pub(crate) const MAX_READ_LINES: usize = 32;
pub(crate) const MAX_READ_BYTES: usize = 2048;

/// Content opened once from user-supplied source paths, not MCP arguments.
pub struct ProjectSnapshot {
    name: String,
    files: Vec<(String, String)>,
    markers: Vec<Marker>,
}

#[derive(Debug, Eq, PartialEq, Serialize)]
pub(crate) struct Location<'a> {
    pub path: &'a str,
    pub line: usize,
    pub column: usize,
}

#[derive(Debug, Eq, PartialEq, Serialize)]
pub(crate) struct SearchResult<'a> {
    pub matches: Vec<Location<'a>>,
    pub truncated: bool,
}

#[derive(Serialize)]
pub(crate) struct SourceLine<'a> {
    number: usize,
    text: &'a str,
}

#[derive(Serialize)]
pub(crate) struct SourceRead<'a> {
    path: &'a str,
    lines: Vec<SourceLine<'a>>,
}

#[derive(Serialize)]
#[serde(rename_all = "camelCase")]
pub(crate) struct SourcePage<'a> {
    ids: Vec<&'a str>,
    next_offset: Option<usize>,
}

impl ProjectSnapshot {
    /// Snapshot an absolute project directory and up to 64 explicitly
    /// named, project-relative UTF-8 source files.
    ///
    /// Each file is capped at 128 KiB. Hidden and sensitive paths, links,
    /// non-source extensions, and traversal are rejected. This is a local
    /// workspace boundary, not an OS sandbox against concurrent local changes.
    pub fn open(root: &Path, sources: &[PathBuf]) -> io::Result<Self> {
        if !root.is_absolute() || sources.len() > MAX_FILES {
            return Err(invalid(
                "use an absolute workspace and at most 64 source files",
            ));
        }
        let root_file = fs::symlink_metadata(root)?;
        if !root_file.is_dir() || is_link(&root_file) {
            return Err(invalid("workspace must be a direct directory"));
        }
        let root = root.canonicalize()?;
        let name = root
            .file_name()
            .and_then(|s| s.to_str())
            .ok_or_else(|| invalid("workspace must be a named UTF-8 directory"))?;
        if name.chars().count() > MAX_PROJECT_NAME_CHARS || name.chars().any(char::is_control) {
            return Err(invalid("invalid workspace name"));
        }
        let mut files = Vec::with_capacity(sources.len());
        let mut seen = BTreeSet::new();
        for src in sources {
            let path = src
                .to_str()
                .ok_or_else(|| invalid("source path must be UTF-8"))?;
            if path.is_empty()
                || path.len() > 512
                || path.contains(':')
                || path.split(['/', '\\']).any(forbidden_name)
            {
                return Err(invalid("source path must be visible and project-relative"));
            }
            let mut absolute = root.clone();
            let mut parts = Vec::new();
            for c in src.components() {
                let Component::Normal(c) = c else {
                    return Err(invalid("source path must be project-relative"));
                };
                parts.push(
                    c.to_str()
                        .ok_or_else(|| invalid("source path must be UTF-8"))?,
                );
                absolute.push(c);
                if is_link(&fs::symlink_metadata(&absolute)?) {
                    return Err(invalid("source path contains a link"));
                }
            }
            let relative = parts.join("/");
            if !seen.insert(relative.to_ascii_lowercase()) {
                return Err(invalid("duplicate source path"));
            }
            let metadata = fs::symlink_metadata(&absolute)?;
            if !is_source_extension(src)
                || !metadata.is_file()
                || is_link(&metadata)
                || !single_link(&metadata)
            {
                return Err(invalid("source must be a regular allowlisted file"));
            }
            let resolved = absolute.canonicalize()?;
            if !resolved.starts_with(&root) {
                return Err(invalid("source is outside the workspace"));
            }
            let file = File::open(resolved)?;
            let opened = file.metadata()?;
            if !opened.is_file() || !single_link(&opened) || opened.len() > MAX_FILE_BYTES as u64 {
                return Err(invalid("invalid source file or source exceeds 128 KiB"));
            }
            let mut bytes = Vec::new();
            file.take(MAX_FILE_BYTES as u64 + 1)
                .read_to_end(&mut bytes)?;
            if bytes.len() > MAX_FILE_BYTES {
                return Err(invalid("source exceeds 128 KiB"));
            }
            let text = String::from_utf8(bytes).map_err(|_| invalid("source must be UTF-8"))?;
            if text.contains('\0') {
                return Err(invalid("binary source is not supported"));
            }
            files.push((relative, text));
        }
        files.sort_unstable_by(|a, b| a.0.cmp(&b.0));
        Ok(Self {
            name: name.to_owned(),
            files,
            markers: Vec::new(),
        })
    }

    /// Attach local startup markers as ID:SOURCE:LINE or ID:SOURCE:START-END.
    ///
    /// SOURCE is an exact already-selected source ID with slash separators;
    /// Positions are one-based in the cached source, inclusive and at most
    /// 32 lines per marker. Returns the new
    /// snapshot, or InvalidInput without opening any file. At most 16 markers
    /// are accepted, with distinct ASCII IDs. The client cannot add markers.
    pub fn with_markers(mut self, requested: &[String]) -> io::Result<Self> {
        self.markers = markers::parse(requested, |path, line| {
            self.files
                .binary_search_by(|(id, _)| id.as_str().cmp(path))
                .ok()
                .is_some_and(|i| line <= self.files[i].1.lines().count())
        })?;
        Ok(self)
    }

    pub(crate) fn markers(&self) -> &[Marker] {
        &self.markers
    }

    pub(crate) fn name(&self) -> &str {
        &self.name
    }

    pub(crate) fn len(&self) -> usize {
        self.files.len()
    }

    /// Return a page of normalized relative IDs from the immutable snapshot.
    /// Only a one-past-end offset is accepted as the empty terminal page.
    pub(crate) fn source_page(&self, offset: usize) -> Option<SourcePage<'_>> {
        let end = offset
            .saturating_add(MAX_SOURCE_IDS_PER_PAGE)
            .min(self.len());
        let files = self.files.get(offset..end)?;
        Some(SourcePage {
            ids: files.iter().map(|(id, _)| id.as_str()).collect(),
            next_offset: (end < self.len()).then_some(end),
        })
    }

    /// Select a complete line range from an exact startup snapshot ID.
    /// No filesystem lookup takes place, even for an unknown ID.
    pub(crate) fn read_lines(
        &self,
        id: &str,
        start: usize,
        count: usize,
    ) -> Option<SourceRead<'_>> {
        if !(1..=512).contains(&id.len()) || start == 0 || !(1..=MAX_READ_LINES).contains(&count) {
            return None;
        }
        let index = self
            .files
            .binary_search_by(|(path, _)| path.as_str().cmp(id))
            .ok()?;
        let (path, source) = &self.files[index];
        let mut bytes = 0usize;
        let mut lines = Vec::with_capacity(count);
        for (i, text) in source.lines().enumerate().skip(start - 1).take(count) {
            bytes += text.len();
            if bytes > MAX_READ_BYTES || text.chars().any(|c| c.is_control() && c != '\t') {
                return None;
            }
            lines.push(SourceLine {
                number: i + 1,
                text,
            });
        }
        if lines.len() != count {
            return None;
        }
        Some(SourceRead { path, lines })
    }

    /// Search a literal in the startup snapshot, optionally restricting the
    /// scan to an exact source ID and an inclusive one-based line range.
    /// Unknown IDs, reversed ranges or invalid queries return None;
    /// an authorized file with no matching text returns an empty result.
    /// Optional ASCII folding preserves byte offsets and Unicode columns.
    pub(crate) fn search(
        &self,
        query: &str,
        limit: usize,
        source_id: Option<&str>,
        line_range: Option<std::ops::RangeInclusive<usize>>,
        ascii_ignore_case: bool,
    ) -> Option<SearchResult<'_>> {
        if query.is_empty()
            || query.len() > MAX_QUERY_BYTES
            || query.chars().any(char::is_control)
            || !(1..=MAX_RESULTS).contains(&limit)
            || line_range
                .as_ref()
                .is_some_and(|range| source_id.is_none() || *range.start() == 0 || range.is_empty())
        {
            return None;
        }
        let files = match source_id {
            Some(id) => {
                let index = self
                    .files
                    .binary_search_by(|(path, _)| path.as_str().cmp(id))
                    .ok()?;
                &self.files[index..index + 1]
            }
            None => &self.files[..],
        };
        let start = line_range.as_ref().map_or(1, |r| *r.start());
        let end = line_range.as_ref().map_or(usize::MAX, |r| *r.end());
        use std::borrow::Cow;

        let needle = if ascii_ignore_case {
            Cow::Owned(query.to_ascii_lowercase())
        } else {
            Cow::Borrowed(query)
        };
        let mut matches = Vec::with_capacity(limit);
        for (path, text) in files {
            for (i, line) in text.lines().enumerate().take(end).skip(start - 1) {
                let haystack = if ascii_ignore_case {
                    Cow::Owned(line.to_ascii_lowercase())
                } else {
                    Cow::Borrowed(line)
                };
                for (start, _) in haystack.match_indices(needle.as_ref()) {
                    if matches.len() == limit {
                        return Some(SearchResult {
                            matches,
                            truncated: true,
                        });
                    }
                    matches.push(Location {
                        path,
                        line: i + 1,
                        column: line[..start].chars().count() + 1,
                    });
                }
            }
        }
        Some(SearchResult {
            matches,
            truncated: false,
        })
    }
}

fn forbidden_name(name: &str) -> bool {
    let lower = name.to_ascii_lowercase();
    let stem = lower.split('.').next().unwrap_or_default();
    let reserved = matches!(stem, "aux" | "con" | "nul" | "prn")
        || ((stem.starts_with("com") || stem.starts_with("lpt"))
            && stem.len() == 4
            && stem.as_bytes()[3].is_ascii_digit());
    name.is_empty()
        || name.starts_with('.')
        || name.ends_with(['.', ' '])
        || name.chars().any(char::is_control)
        || reserved
        || [
            "secret",
            "credential",
            "private_key",
            "node_modules",
            "target",
            "vendor",
        ]
        .iter()
        .any(|word| lower.contains(word))
}

fn is_source_extension(path: &Path) -> bool {
    let ext = path
        .extension()
        .and_then(|s| s.to_str())
        .unwrap_or_default();
    matches!(
        ext.to_ascii_lowercase().as_str(),
        "rs" | "ts"
            | "tsx"
            | "js"
            | "jsx"
            | "py"
            | "go"
            | "c"
            | "cc"
            | "h"
            | "hpp"
            | "cpp"
            | "zig"
            | "lua"
            | "java"
            | "kt"
            | "swift"
            | "css"
            | "html"
    )
}

fn is_link(meta: &Metadata) -> bool {
    if meta.file_type().is_symlink() {
        return true;
    }
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        meta.file_attributes() & 0x400 != 0 // FILE_ATTRIBUTE_REPARSE_POINT
    }
    #[cfg(not(windows))]
    false
}

#[cfg(unix)]
fn single_link(meta: &Metadata) -> bool {
    use std::os::unix::fs::MetadataExt;
    meta.nlink() == 1
}

#[cfg(not(unix))]
fn single_link(_meta: &Metadata) -> bool {
    true
}

fn invalid(reason: &'static str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, reason)
}
