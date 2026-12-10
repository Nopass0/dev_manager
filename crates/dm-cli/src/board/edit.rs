//! Bounded, optimistic changes to card text; position and metadata are untouched.

use super::{Board, Task, save_response};
use serde::Deserialize;
use std::path::PathBuf;

pub(super) const MAX_EDIT_BYTES: usize = 24 * 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct CardText {
    title: String,
    description: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Edit {
    expected: CardText,
    replacement: CardText,
}

impl CardText {
    fn matches(&self, task: &Task) -> bool {
        self.title == task.title && self.description == task.description
    }
}

/// Save only title and description after checking the snapshot shown in the form.
pub(super) fn response(
    id: &str,
    body: &[u8],
    board: &mut Board,
    path: &PathBuf,
) -> (&'static str, String, &'static str) {
    const JSON: &str = "application/json";
    let reply = |status| (status, "{}".into(), JSON);
    let Ok(Edit {
        expected,
        replacement,
    }) = serde_json::from_slice(body)
    else {
        return reply("400 Bad Request");
    };
    let title = replacement.title.trim();
    if title.is_empty()
        || title.len() > 512
        || title.chars().any(char::is_control)
        || replacement.description.len() > 4096
    {
        return reply("400 Bad Request");
    }
    let Some(task) = board.tasks.iter_mut().find(|task| task.id == id) else {
        return reply("404 Not Found");
    };
    if !expected.matches(task) {
        return reply("409 Conflict");
    }
    if task.title == title && task.description == replacement.description {
        return reply("200 OK");
    }
    task.title = title.into();
    task.description = replacement.description;
    save_response(board, path)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn edit_preserves_metadata_and_refuses_stale_requests() {
        let root = std::env::temp_dir().join(format!("dm-board-edit-{}", std::process::id()));
        std::fs::create_dir(&root).unwrap();
        let path = root.join("board.json");
        let mut board = Board::default();
        board.add("A", super::super::Status::Todo);
        board.add("B", super::super::Status::Done);
        board.tasks[0].priority = 3;
        board.tasks[0].tags = vec!["язык".into()];
        let payload = serde_json::to_vec(&json!({
            "expected": {"title": "A", "description": ""},
            "replacement": {"title": " Б ", "description": "один\nдва"}
        }))
        .unwrap();
        assert_eq!(response("t1", &payload, &mut board, &path).0, "200 OK");
        let before = std::fs::read(&path).unwrap();
        assert_eq!(
            response("t1", &payload, &mut board, &path).0,
            "409 Conflict"
        );
        assert_eq!(std::fs::read(&path).unwrap(), before);
        let saved = Board::load(&path).unwrap();
        assert_eq!(saved.tasks[0].title, "Б");
        assert_eq!(saved.tasks[0].description, "один\nдва");
        assert_eq!(saved.tasks[0].priority, 3);
        assert_eq!(saved.tasks[0].tags, ["язык"]);
        assert_eq!(saved.tasks[0].status, super::super::Status::Todo);
        assert_eq!(saved.tasks[1].title, "B");
        std::fs::remove_dir_all(root).unwrap();
    }
}
