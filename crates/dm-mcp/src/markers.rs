//! Validated labels for lines and bounded ranges in the in-memory project snapshot.

use serde::Serialize;
use std::collections::BTreeSet;
use std::io;

pub(crate) const MAX_MARKERS: usize = 16;
const MAX_SPAN_LINES: usize = 32;

#[derive(Serialize, Debug, PartialEq, Eq)]
pub(crate) struct Marker {
    pub id: String,
    pub path: String,
    pub line: usize,
    #[serde(rename = "endLine", skip_serializing_if = "Option::is_none")]
    pub end_line: Option<usize>,
}

impl Marker {
    pub(crate) fn last_line(&self) -> usize {
        self.end_line.unwrap_or(self.line)
    }
}

pub(crate) fn valid_id(value: &str) -> bool {
    (1..=32).contains(&value.len())
        && value.as_bytes()[0].is_ascii_lowercase()
        && value
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b"-_".contains(&b))
}

// Validate the syntax only. The matcher never opens or resolves this input;
// it compares against source IDs already approved at startup.
pub(crate) fn valid_source_id(value: &str) -> bool {
    (1..=256).contains(&value.len())
        && !value.contains([':', '\\'])
        && !value.chars().any(char::is_control)
        && value
            .split('/')
            .all(|part| !part.is_empty() && !part.starts_with('.'))
}

fn positive_line(value: &str) -> Option<usize> {
    if value.is_empty() || value.starts_with('0') || !value.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    let line: u32 = value.parse().ok()?;
    usize::try_from(line).ok()
}

pub(crate) fn parse(
    raw: &[String],
    available: impl Fn(&str, usize) -> bool,
) -> io::Result<Vec<Marker>> {
    let invalid = || {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            "use at most 16 unique marker IDs as ID:SOURCE:LINE or ID:SOURCE:START-END (at most 32 selected lines)",
        )
    };
    if raw.len() > MAX_MARKERS {
        return Err(invalid());
    }
    let mut seen = BTreeSet::new();
    let mut markers = Vec::with_capacity(raw.len());
    for arg in raw {
        if arg.len() > 320 {
            return Err(invalid());
        }
        let (id, target) = arg.split_once(':').ok_or_else(invalid)?;
        let (path, number) = target.rsplit_once(':').ok_or_else(invalid)?;
        if !valid_id(id) || !valid_source_id(path) {
            return Err(invalid());
        }
        let (first, last) = number.split_once('-').unwrap_or((number, number));
        let line = positive_line(first).ok_or_else(invalid)?;
        let end = positive_line(last).ok_or_else(invalid)?;
        let span = end.checked_sub(line).ok_or_else(invalid)?;
        if span >= MAX_SPAN_LINES
            || !available(path, line)
            || (span != 0 && !available(path, end))
            || !seen.insert(id)
        {
            return Err(invalid());
        }
        markers.push(Marker {
            id: id.into(),
            path: path.into(),
            line,
            end_line: (span != 0).then_some(end),
        });
    }
    markers.sort_unstable_by(|a, b| a.id.cmp(&b.id));
    Ok(markers)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn load(items: &[&str]) -> io::Result<Vec<Marker>> {
        let raw: Vec<_> = items.iter().map(|s| s.to_string()).collect();
        parse(&raw, |path, line| {
            path == "src/file.rs" && (1..=3).contains(&line)
        })
    }

    #[test]
    fn labels_are_sorted_and_only_describe_selected_lines() {
        let result = load(&["second:src/file.rs:3", "first:src/file.rs:1"]).unwrap();
        assert_eq!(result[0].id, "first");
        assert_eq!(result[1].line, 3);
        assert_eq!(result[1].path, "src/file.rs");
    }

    #[test]
    fn spans_are_bounded_and_single_line_shape_is_preserved() {
        let snapshot = load(&["region:src/file.rs:1-3", "point:src/file.rs:2-2"]).unwrap();
        assert_eq!(snapshot[0].last_line(), 2);
        assert!(
            serde_json::to_value(&snapshot[0])
                .unwrap()
                .get("endLine")
                .is_none()
        );
        assert_eq!(snapshot[1].last_line(), 3);
        assert_eq!(serde_json::to_value(&snapshot[1]).unwrap()["endLine"], 3);
        let accepts = |_: &str, _: usize| true;
        assert!(parse(&["x:src/file.rs:5-36".into()], accepts).is_ok());
        assert!(parse(&["x:src/file.rs:5-37".into()], accepts).is_err());
        assert!(parse(&["x:src/file.rs:4294967295-4294967296".into()], accepts).is_err());
    }

    #[test]
    fn invalid_records_do_not_publish_a_partial_set() {
        for value in [
            "one:src/file.rs:0",
            "one:src/file.rs:01",
            "one:src/file.rs:+1",
            "one:src/file.rs:4",
            "one:src/file.rs:1-4",
            "one:src/file.rs:3-1",
            "one:src/file.rs:0-3",
            "one:src/file.rs:1-03",
            "one:src/file.rs:1-",
            "one:src/file.rs:1-2-3",
            "one:../src/file.rs:1",
            "one:.env:1",
            "X:src/file.rs:1",
            "one:src/file.rs:9999999999999999999999999",
        ] {
            assert!(load(&["valid:src/file.rs:1", value]).is_err());
        }
        assert!(load(&["one:src/file.rs:1", "one:src/file.rs:2"]).is_err());
        assert!(load(&["one:src/file.rs:1"; MAX_MARKERS + 1]).is_err());
    }
}
