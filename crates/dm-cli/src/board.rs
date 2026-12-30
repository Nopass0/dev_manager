//! Kanban-доска: локальный HTTP-сервер на :11001 с todo/kanban UI.
//!
//! Данные хранятся в `.dm/board.json` с контрольной суммой для обнаружения случайного повреждения.
//! Сервер без внешних зависимостей: raw TCP + встроенный HTML/JS.

use serde::{Deserialize, Serialize};
use std::io::Write;
use std::net::TcpListener;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

mod edit;
mod order;
mod request;
use order::MoveError;

/// Порт по умолчанию для kanban-сервера.
pub const DEFAULT_PORT: u16 = 11001;

/// Статус задачи (колонка kanban).
#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "lowercase")]
#[derive(Default)]
pub enum Status {
    #[default]
    Todo,
    Doing,
    Done,
}

/// Одна задача на kanban-доске.
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Task {
    pub id: String,
    pub title: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub status: Status,
    #[serde(default)]
    pub tags: Vec<String>,
    #[serde(default)]
    pub priority: u8,
}

/// Вся доска (храизируется в файле).
#[derive(Debug, Clone, Serialize, Deserialize, Default)]
pub struct Board {
    pub tasks: Vec<Task>,
    #[serde(default)]
    last_issued_id: u64,
}

impl Board {
    /// Загружает доску из файла с проверкой контрольной суммы.
    ///
    /// Формат файла: первая строка — hex(контрольной суммы), остальное — JSON.
    /// Если хеш не совпадает — ошибка (не криптографическая подпись).
    pub fn load(path: &PathBuf) -> std::io::Result<Self> {
        let content = match std::fs::read_to_string(path) {
            Ok(content) => content,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {
                return Ok(Self::default());
            }
            Err(error) => return Err(error),
        };
        let mut lines = content.lines();
        let stored_hash = lines.next().unwrap_or("");
        let json_part: String = lines.collect::<Vec<_>>().join("\n");
        // Проверка хеша.
        let actual_hash = sha256_hex(&json_part);
        if stored_hash != actual_hash {
            return Err(std::io::Error::new(
                std::io::ErrorKind::InvalidData,
                "контрольная сумма доски не совпадает",
            ));
        }
        let mut board: Self = serde_json::from_str(&json_part)
            .map_err(|e| std::io::Error::new(std::io::ErrorKind::InvalidData, e))?;
        board.remember_existing_ids();
        Ok(board)
    }

    /// Сохраняет доску в файл с контрольной суммой.
    pub fn save(&self, path: &PathBuf) -> std::io::Result<()> {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let json = serde_json::to_string_pretty(self)
            .map_err(|e| std::io::Error::new(std::io::ErrorKind::InvalidData, e))?;
        let hash = sha256_hex(&json);
        static NEXT_TEMP: AtomicU64 = AtomicU64::new(0);
        let name = format!(
            ".board-{}-{}.tmp",
            std::process::id(),
            NEXT_TEMP.fetch_add(1, Ordering::Relaxed)
        );
        let staged = path.with_file_name(name);
        let mut file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&staged)?;
        let result = (|| {
            write!(file, "{hash}\n{json}")?;
            file.sync_all()?;
            drop(file);
            std::fs::rename(&staged, path)
        })();
        if result.is_err() {
            let _ = std::fs::remove_file(staged);
        }
        result
    }

    /// Adds a card with a never-reused numeric ID, or None at exhaustion.
    ///
    /// Legacy arbitrary IDs remain unchanged. An overflow leaves the board
    /// unchanged; the HTTP caller can reject the operation without saving.
    pub fn add(&mut self, title: &str, status: Status) -> Option<&Task> {
        self.remember_existing_ids();
        let next = self.last_issued_id.checked_add(1)?;
        self.last_issued_id = next;
        let id = format!("t{next}");
        self.tasks.push(Task {
            id,
            title: title.to_string(),
            description: String::new(),
            status,
            tags: vec![],
            priority: 0,
        });
        self.tasks.last()
    }

    fn remember_existing_ids(&mut self) {
        for task in &self.tasks {
            if let Some(number) = task
                .id
                .strip_prefix('t')
                .and_then(|s| s.parse::<u64>().ok())
            {
                self.last_issued_id = self.last_issued_id.max(number);
            }
        }
    }

    /// Перемещает задачу в новый статус.
    pub fn move_task(&mut self, id: &str, status: Status) -> bool {
        self.move_before(id, status, None).is_ok()
    }

    /// Удаляет задачу.
    pub fn remove(&mut self, id: &str) -> bool {
        self.remember_existing_ids();
        let before = self.tasks.len();
        self.tasks.retain(|t| t.id != id);
        self.tasks.len() < before
    }
}

/// Запускает HTTP-сервер kanban-доски на `port`.
pub fn serve(board_path: PathBuf, port: u16) -> std::io::Result<()> {
    let listener = TcpListener::bind(("127.0.0.1", port))?;
    eprintln!("Kanban-доска: http://localhost:{port}  (Ctrl+C — выход)");
    eprintln!("Данные: {}", board_path.display());
    let gate = Arc::new(Mutex::new(()));
    loop {
        let (stream, _) = listener.accept()?;
        let board_path = board_path.clone();
        let gate = Arc::clone(&gate);
        std::thread::spawn(move || {
            let _ = handle_request(stream, &board_path, &gate);
        });
    }
}

/// Обрабатывает один HTTP-запрос (stream — TcpStream: Read + Write).
fn handle_request(
    mut stream: std::net::TcpStream,
    board_path: &PathBuf,
    gate: &Mutex<()>,
) -> std::io::Result<()> {
    let timeout = Some(std::time::Duration::from_secs(3));
    stream.set_read_timeout(timeout)?;
    stream.set_write_timeout(timeout)?;
    // Receive and validate the request before taking the board lock.
    let (status, body, content_type) = match request::read(&mut stream) {
        Ok((method, path, body)) => {
            let _transaction = gate
                .lock()
                .map_err(|_| std::io::Error::other("board lock failed"))?;
            board_response_with_body(&method, &path, &body, board_path)
        }
        Err(_) => ("400 Bad Request", "{}".into(), "application/json"),
    };
    let resp = format!(
        "HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        body.len()
    );
    stream.write_all(resp.as_bytes())?;
    stream.write_all(body.as_bytes())?;
    Ok(())
}

#[cfg(test)]
fn board_response(
    method: &str,
    path: &str,
    board_path: &PathBuf,
) -> (&'static str, String, &'static str) {
    board_response_with_body(method, path, &[], board_path)
}

fn board_response_with_body(
    method: &str,
    path: &str,
    body: &[u8],
    board_path: &PathBuf,
) -> (&'static str, String, &'static str) {
    const JSON: &str = "application/json";
    if method == "GET" && matches!(path, "/" | "/index.html") {
        return ("200 OK", render_html(), "text/html; charset=utf-8");
    }
    let Ok(mut board) = Board::load(board_path) else {
        return (
            "500 Internal Server Error",
            r#"{"error":"board read failed"}"#.into(),
            JSON,
        );
    };
    match (method, path) {
        ("GET", "/api/tasks") => {
            let json = serde_json::to_string(&board.tasks).unwrap_or_default();
            ("200 OK", json, JSON)
        }
        ("POST", p) if p.starts_with("/api/add/") => {
            let title = url_decode(&p["/api/add/".len()..]);
            if board.add(&title, Status::Todo).is_none() {
                return (
                    "409 Conflict",
                    r#"{"error":"card IDs exhausted"}"#.into(),
                    JSON,
                );
            }
            save_response(&board, board_path)
        }
        ("POST", p) if p.starts_with("/api/move/") => {
            let rest = &p["/api/move/".len()..];
            let mut parts = rest.split('/');
            let id = parts.next().unwrap_or("");
            let status = match parts.next() {
                Some("todo") => Status::Todo,
                Some("doing") => Status::Doing,
                Some("done") => Status::Done,
                _ => return ("400 Bad Request", "{}".into(), JSON),
            };
            let before = parts.next().map(url_decode);
            if parts.next().is_some() {
                return ("400 Bad Request", "{}".into(), JSON);
            }
            let id = url_decode(id);
            let moved = match &before {
                None if board.move_task(&id, status) => Ok(()),
                None => Err(MoveError::MissingCard),
                Some(anchor) => board.move_before(&id, status, Some(anchor)),
            };
            match moved {
                Ok(()) => save_response(&board, board_path),
                Err(MoveError::MissingCard) => ("404 Not Found", "{}".into(), JSON),
                Err(MoveError::StaleTarget) => ("409 Conflict", "{}".into(), JSON),
            }
        }
        ("POST", p) if p.starts_with("/api/edit/") => {
            let id = url_decode(&p["/api/edit/".len()..]);
            edit::response(&id, body, &mut board, board_path)
        }
        ("POST", p) if p.starts_with("/api/delete/") => {
            let id = url_decode(&p["/api/delete/".len()..]);
            if !board.remove(&id) {
                return ("404 Not Found", "{}".into(), JSON);
            }
            save_response(&board, board_path)
        }
        _ => ("404 Not Found", "Not Found".into(), "text/plain"),
    }
}

fn save_response(board: &Board, path: &PathBuf) -> (&'static str, String, &'static str) {
    match board.save(path) {
        Ok(()) => ("200 OK", "{}".into(), "application/json"),
        Err(_) => (
            "500 Internal Server Error",
            r#"{"error":"board write failed"}"#.into(),
            "application/json",
        ),
    }
}

/// Парсит первую строку HTTP-запроса → (method, path).
fn parse_request_line(req: &str) -> (String, String) {
    let first_line = req.lines().next().unwrap_or("");
    let mut parts = first_line.split_whitespace();
    let method = parts.next().unwrap_or("GET").to_string();
    let path = parts.next().unwrap_or("/").to_string();
    (method, path)
}

/// URL-декодирование (минимальное: %20 → пробел, + → пробел).
fn url_decode(s: &str) -> String {
    let mut out = Vec::with_capacity(s.len());
    let bytes = s.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%'
            && let Some(hex) = bytes.get(i + 1..i + 3)
            && let Ok(hex) = std::str::from_utf8(hex)
            && let Ok(byte) = u8::from_str_radix(hex, 16)
        {
            out.push(byte);
            i += 3;
            continue;
        }
        out.push(if bytes[i] == b'+' { b' ' } else { bytes[i] });
        i += 1;
    }
    String::from_utf8_lossy(&out).into_owned()
}

/// Контрольная сумма прежнего формата для случайных повреждений.
fn sha256_hex(input: &str) -> String {
    // Используем простой FNV-подобный хеш для MVP (не криптостойкий, но
    // достаточно для обнаружения случайных повреждений файла доски).
    // Полноценный SHA-256 требует добавления зависимости; в roadmap.
    let mut hash: u64 = 0xcbf29ce484222325;
    for b in input.as_bytes() {
        hash ^= *b as u64;
        hash = hash.wrapping_mul(0x100000001b3);
    }
    // Дополнительный проход для большей энтропии.
    let mut h2: u64 = 0x84222325cbf29ce4;
    for b in input.as_bytes().iter().rev() {
        h2 ^= *b as u64;
        h2 = h2.wrapping_mul(0x100000001b3);
    }
    format!("{hash:016x}{h2:016x}")
}

/// Рендерит HTML-страницу с kanban-доской.
fn render_html() -> String {
    format!(
        r#"<!DOCTYPE html>
<html lang="ru"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dev Manager — Kanban</title>
<script>{appearance}</script>
<style>{style}</style></head><body>
<header class="board-header">
  <div>
    <h1>📋 Dev Manager Kanban</h1>
    <div class="sub">Локальная доска задач проекта · данные в <code>.dm/board.json</code></div>
  </div>
  <div class="theme-preference">
    <label for="board-theme">Тема</label>
    <select id="board-theme"><option value="system">Как в системе</option><option value="light">Светлая</option><option value="dark">Тёмная</option></select>
  </div>
</header>
<form id="board-add" class="add-bar">
  <input id="nt" aria-label="Название новой задачи" placeholder="Новая задача..." required>
  <button id="board-add-submit" type="submit" disabled>+ Добавить</button>
</form>
<div class="search-bar">
  <div class="search-controls">
    <div>
      <label for="board-search">Поиск по названию, описанию и меткам</label>
      <input id="board-search" type="search" autocomplete="off" aria-keyshortcuts="Control+Shift+F Enter Shift+Enter" placeholder="Например: выпуск">
    </div>
    <div>
      <label for="board-tag">Метка</label>
      <select id="board-tag" disabled><option value="">Все метки</option></select>
    </div>
    <div>
      <label for="board-priority">Приоритет</label>
      <select id="board-priority" disabled><option value="">Все приоритеты</option></select>
    </div>
    <button id="board-clear-filters" type="button" disabled>Сбросить фильтры</button>
  </div>
  <p id="board-search-status" role="status" aria-live="polite"></p>
  <div class="board-result-jumps">
    <button id="board-jump-results" type="button" hidden disabled>К первой найденной карточке</button>
    <button id="board-jump-last-result" type="button" hidden disabled>К последней найденной карточке</button>
  </div>
</div>
<p id="message" role="status" aria-live="polite"></p>
<button id="board-refresh" type="button" hidden>Обновить доску</button>
<div class="board">
  <section class="column col-todo" data-status="todo" aria-labelledby="column-todo-title" aria-describedby="column-todo-count">
    <h2 id="column-todo-title"><span aria-hidden="true">▢ </span>Todo<span class="column-count" aria-hidden="true">0</span></h2>
    <span id="column-todo-count" class="column-count-description" hidden></span>
    <div id="todo"></div><p class="column-empty" hidden></p>
  </section>
  <section class="column col-doing" data-status="doing" aria-labelledby="column-doing-title" aria-describedby="column-doing-count">
    <h2 id="column-doing-title"><span aria-hidden="true">◐ </span>In Progress<span class="column-count" aria-hidden="true">0</span></h2>
    <span id="column-doing-count" class="column-count-description" hidden></span>
    <div id="doing"></div><p class="column-empty" hidden></p>
  </section>
  <section class="column col-done" data-status="done" aria-labelledby="column-done-title" aria-describedby="column-done-count">
    <h2 id="column-done-title"><span aria-hidden="true">✓ </span>Done<span class="column-count" aria-hidden="true">0</span></h2>
    <span id="column-done-count" class="column-count-description" hidden></span>
    <div id="done"></div><p class="column-empty" hidden></p>
  </section>
</div>
<dialog id="move-dialog" aria-labelledby="move-title" aria-describedby="move-subject">
  <form>
    <h2 id="move-title">Переместить карточку</h2>
    <p id="move-subject"></p>
    <label>Колонка
      <select id="move-column"><option value="todo">Todo</option><option value="doing">Doing</option><option value="done">Done</option></select>
    </label>
    <label>Позиция <select id="move-before"></select></label>
    <p id="move-error" role="status"></p>
    <div class="move-actions">
      <button id="move-cancel" type="button">Отмена</button>
      <button id="move-submit" type="submit" disabled>Переместить</button>
    </div>
  </form>
</dialog>
<dialog id="edit-dialog" aria-labelledby="edit-title">
  <form>
    <h2 id="edit-title">Редактировать карточку</h2>
    <label>Название <input id="edit-card-title" required maxlength="512"></label>
    <label>Описание <textarea id="edit-card-description" rows="5" maxlength="4096"></textarea></label>
    <p id="edit-error" role="status"></p>
    <div class="move-actions">
      <button id="edit-cancel" type="button">Отмена</button>
      <button id="edit-reconcile" type="button" hidden>Проверить состояние</button>
      <button id="edit-submit" type="submit" disabled>Сохранить</button>
    </div>
  </form>
</dialog>
<script>{move_dialog}
{edit_dialog}
{card_details}
{client}</script>
</body></html>"#,
        appearance = include_str!("board/appearance.js"),
        style = include_str!("board/style.css"),
        move_dialog = include_str!("board/move_dialog.js"),
        edit_dialog = include_str!("board/edit_dialog.js"),
        card_details = include_str!("board/card_details.js"),
        client = include_str!("board/client.js")
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn ids_survive_legacy_deletion_and_reload_without_reuse() {
        let mut b: Board = serde_json::from_str(
            r#"{"tasks":[{"id":"t11","title":"Old"},{"id":"foreign","title":"Leave alone"}]}"#,
        )
        .unwrap();
        assert!(b.remove("t11"));
        let bytes = serde_json::to_string(&b).unwrap();
        let mut b: Board = serde_json::from_str(&bytes).unwrap();
        assert_eq!(b.add("Old", Status::Todo).unwrap().id, "t12");
        assert!(!b.move_task("t11", Status::Done));
        assert_eq!(b.tasks[0].id, "foreign");
    }

    #[test]
    fn id_exhaustion_never_wraps_or_creates_a_card() {
        let mut b = Board {
            tasks: vec![],
            last_issued_id: u64::MAX,
        };
        assert!(b.add("No ID", Status::Todo).is_none());
        assert!(b.tasks.is_empty());
    }

    #[test]
    fn board_add_task() {
        let mut b = Board::default();
        b.add("Write tests", Status::Todo).unwrap();
        assert_eq!(b.tasks.len(), 1);
        assert_eq!(b.tasks[0].title, "Write tests");
        assert_eq!(b.tasks[0].status, Status::Todo);
    }

    #[test]
    fn board_move_task() {
        let mut b = Board::default();
        b.add("Task A", Status::Todo).unwrap();
        assert!(b.move_task("t1", Status::Doing));
        assert_eq!(b.tasks[0].status, Status::Doing);
        assert!(!b.move_task("nonexistent", Status::Done));
    }

    #[test]
    fn board_remove_task() {
        let mut b = Board::default();
        b.add("Task A", Status::Todo).unwrap();
        b.add("Task B", Status::Done).unwrap();
        assert!(b.remove("t1"));
        assert_eq!(b.tasks.len(), 1);
        assert_eq!(b.tasks[0].title, "Task B");
        assert!(!b.remove("nonexistent"));
    }

    #[test]
    fn board_save_load_roundtrip() {
        let tmp = std::env::temp_dir().join("dm_board_test.json");
        let _ = std::fs::remove_file(&tmp);
        let mut b = Board::default();
        b.add("Test task", Status::Doing).unwrap();
        b.save(&tmp).unwrap();
        let loaded = Board::load(&tmp).unwrap();
        assert_eq!(loaded.tasks.len(), 1);
        assert_eq!(loaded.tasks[0].title, "Test task");
        assert_eq!(loaded.tasks[0].status, Status::Doing);
        let _ = std::fs::remove_file(&tmp);
    }

    #[test]
    fn board_load_detects_tamper() {
        let tmp = std::env::temp_dir().join("dm_board_tamper_test.json");
        // Write a valid board, then tamper with the JSON (keeping old hash).
        let mut b = Board::default();
        b.add("Original", Status::Todo).unwrap();
        b.save(&tmp).unwrap();
        // Tamper: replace the JSON part but keep the hash line.
        let content = std::fs::read_to_string(&tmp).unwrap();
        let mut lines = content.lines();
        let hash_line = lines.next().unwrap();
        let tampered =
            format!("{hash_line}\n{{\"tasks\":[{{\"id\":\"t1\",\"title\":\"HACKED\"}}]}}");
        std::fs::write(&tmp, tampered).unwrap();
        let result = Board::load(&tmp);
        assert!(result.is_err(), "load should fail on tampered hash");
        let _ = std::fs::remove_file(&tmp);
    }

    #[test]
    fn board_empty_payload_is_not_a_new_board() {
        let path = std::env::temp_dir().join(format!(
            "dm-board-empty-payload-{}.json",
            std::process::id()
        ));
        let _ = std::fs::remove_file(&path);
        assert!(Board::load(&path).unwrap().tasks.is_empty());
        for payload in ["", " ", "  \t"] {
            let record = format!("{}\n{payload}", sha256_hex(payload));
            std::fs::write(&path, &record).unwrap();
            assert_eq!(
                Board::load(&path).unwrap_err().kind(),
                std::io::ErrorKind::InvalidData
            );
            assert_eq!(
                board_response("POST", "/api/add/blocked", &path).0,
                "500 Internal Server Error"
            );
            assert_eq!(std::fs::read(&path).unwrap(), record.as_bytes());
        }
        Board::default().save(&path).unwrap();
        assert!(Board::load(&path).unwrap().tasks.is_empty());
        std::fs::remove_file(path).unwrap();
    }

    #[test]
    fn ordered_move_response_persists_and_stale_target_does_not_write() {
        let path =
            std::env::temp_dir().join(format!("dm-ordered-board-{}.json", std::process::id()));
        let mut board = Board::default();
        board.add("alpha", Status::Todo).unwrap();
        board.add("beta", Status::Todo).unwrap();
        board.add("gamma", Status::Doing).unwrap();
        board.save(&path).unwrap();

        assert_eq!(
            board_response("POST", "/api/move/t2/todo/t1", &path).0,
            "200 OK"
        );
        assert_eq!(
            board_response("POST", "/api/move/t1/doing/t3", &path).0,
            "200 OK"
        );
        let stored = std::fs::read(&path).unwrap();
        assert_eq!(
            board_response("POST", "/api/move/t2/done/t3", &path).0,
            "409 Conflict"
        );
        assert_eq!(std::fs::read(&path).unwrap(), stored);
        let board = Board::load(&path).unwrap();
        let titles: Vec<_> = board
            .tasks
            .iter()
            .filter(|task| task.status == Status::Doing)
            .map(|task| task.title.as_str())
            .collect();
        assert_eq!(titles, ["alpha", "gamma"]);
        assert_eq!(
            board_response("POST", "/api/add/blocked", &path.join("board.json")).0,
            "500 Internal Server Error"
        );
        assert_eq!(std::fs::read(&path).unwrap(), stored);
        std::fs::remove_file(path).unwrap();
    }

    #[test]
    fn sha256_hex_deterministic() {
        let h1 = sha256_hex("hello");
        let h2 = sha256_hex("hello");
        assert_eq!(h1, h2, "hash must be deterministic");
        let h3 = sha256_hex("world");
        assert_ne!(h1, h3, "different inputs → different hashes");
    }

    #[test]
    fn url_decode_works() {
        assert_eq!(url_decode("hello%20world"), "hello world");
        assert_eq!(url_decode("a+b"), "a b");
        assert_eq!(url_decode("no+encoding"), "no encoding");
        assert_eq!(url_decode("%D0%A3%D1%80%D0%B0"), "Ура");
    }

    #[test]
    fn parse_request_line_extracts_method_and_path() {
        let (method, path) = parse_request_line("GET /api/tasks HTTP/1.1\r\nHost: localhost");
        assert_eq!(method, "GET");
        assert_eq!(path, "/api/tasks");
    }
}
