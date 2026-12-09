//! Kanban-доска: локальный HTTP-сервер на :11001 с todo/kanban UI.
//!
//! Данные хранятся в `.dm/board.json` с контрольной суммой для обнаружения случайного повреждения.
//! Сервер без внешних зависимостей: raw TCP + встроенный HTML/JS.

use serde::{Deserialize, Serialize};
use std::io::{Read, Write};
use std::net::TcpListener;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

mod order;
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
}

impl Board {
    /// Загружает доску из файла с проверкой контрольной суммы.
    ///
    /// Формат файла: первая строка — hex(контрольной суммы), остальное — JSON.
    /// Если хеш не совпадает — ошибка (не криптографическая подпись).
    pub fn load(path: &PathBuf) -> std::io::Result<Self> {
        if !path.exists() {
            return Ok(Self::default());
        }
        let content = std::fs::read_to_string(path)?;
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
        if json_part.trim().is_empty() {
            return Ok(Self::default());
        }
        serde_json::from_str(&json_part)
            .map_err(|e| std::io::Error::new(std::io::ErrorKind::InvalidData, e))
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

    /// Добавляет задачу.
    pub fn add(&mut self, title: &str, status: Status) -> &Task {
        let mut next = self.tasks.len() + 1;
        let id = loop {
            let candidate = format!("t{next}");
            if !self.tasks.iter().any(|task| task.id == candidate) {
                break candidate;
            }
            next += 1;
        };
        self.tasks.push(Task {
            id,
            title: title.to_string(),
            description: String::new(),
            status,
            tags: vec![],
            priority: 0,
        });
        self.tasks.last().unwrap()
    }

    /// Перемещает задачу в новый статус.
    pub fn move_task(&mut self, id: &str, status: Status) -> bool {
        self.move_before(id, status, None).is_ok()
    }

    /// Удаляет задачу.
    pub fn remove(&mut self, id: &str) -> bool {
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
    let mut buf = [0u8; 8192];
    let n = stream.read(&mut buf).unwrap_or(0);
    let req_str = String::from_utf8_lossy(&buf[..n]);
    let (method, path) = parse_request_line(&req_str);

    // Read/modify/save is one transaction for concurrent requests to this server.
    // Do not hold the board lock while reading or writing the socket.
    let (status, body, content_type) = {
        let _transaction = gate
            .lock()
            .map_err(|_| std::io::Error::other("board lock failed"))?;
        board_response(&method, &path, board_path)
    };
    let resp = format!(
        "HTTP/1.1 {status}\r\nContent-Type: {content_type}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
        body.len()
    );
    stream.write_all(resp.as_bytes())?;
    stream.write_all(body.as_bytes())?;
    Ok(())
}

fn board_response(
    method: &str,
    path: &str,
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
            board.add(&title, Status::Todo);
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
<style>
* {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family:system-ui,-apple-system,sans-serif; background:#0f172a; color:#e2e8f0; padding:20px; }}
h1 {{ color:#f97316; margin-bottom:4px; }}
.sub {{ color:#64748b; margin-bottom:20px; font-size:14px; }}
.add-bar {{ display:flex; gap:8px; margin-bottom:20px; }}
.add-bar input {{ flex:1; padding:10px 14px; border-radius:8px; border:1px solid #334155; background:#1e293b; color:#e2e8f0; font-size:14px; }}
.add-bar button {{ padding:10px 20px; border-radius:8px; border:none; background:#f97316; color:#fff; font-weight:600; cursor:pointer; }}
.add-bar button:hover {{ background:#ea580c; }}
.search-bar label {{ display:block; margin-bottom:5px; font-weight:600; }}
.search-bar input {{ width:min(100%,32rem); min-height:44px; padding:8px 12px; border-radius:8px;
  border:1px solid #64748b; background:#1e293b; color:#e2e8f0; font:inherit; }}
.search-bar input:focus-visible {{ outline:2px solid #38bdf8; outline-offset:2px; }}
#board-search-status {{ font-size:13px; color:#cbd5e1; margin-top:6px; }}
.column-count {{ margin-left:8px; font-variant-numeric:tabular-nums; color:#cbd5e1; }}
.card[draggable=false] {{ cursor:auto; }}
.card button:disabled {{ opacity:.65; cursor:not-allowed; }}
.board {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:16px; }}
.column {{ background:#1e293b; border-radius:12px; padding:16px; min-height:400px; }}
.column h2 {{ font-size:13px; text-transform:uppercase; letter-spacing:1px; margin-bottom:12px; }}
.column-empty {{ border:1px dashed #64748b; border-radius:10px; color:#cbd5e1;
  padding:12px; font-size:13px; line-height:1.4; pointer-events:none; }}
.col-todo h2 {{ color:#38bdf8; }}
.col-doing h2 {{ color:#f59e0b; }}
.col-done h2 {{ color:#22c55e; }}
.card {{ background:#0f172a; border-radius:8px; padding:12px; margin-bottom:8px; position:relative; border-left:3px solid #334155; cursor:grab; }}
.card:hover {{ border-left-color:#f97316; }}
.card.dragging {{ opacity:.4; }}
.card.drop-before {{ outline:2px solid #38bdf8; outline-offset:2px; }}
.column.drop-end {{ box-shadow:inset 0 -4px #38bdf8; }}
#message {{ min-height:1.5rem; margin-bottom:8px; color:#fbbf24; }}
@media(max-width:650px) {{ .board {{ grid-template-columns:1fr; }} .column {{ min-height:10rem; }} }}
.card .title {{ font-size:14px; font-weight:500; margin-bottom:8px; overflow-wrap:anywhere; }}
.card .drag-handle {{ display:none; }}
@media (any-pointer:coarse) {{
  .card .title {{ padding-right:44px; min-height:36px; }}
  .card .drag-handle {{ display:grid; place-items:center; position:absolute; top:3px; right:5px;
    width:44px; height:44px; border-radius:8px; background:#1e293b; color:#e2e8f0;
    font-size:22px; touch-action:none; user-select:none; }}
}}
.card .actions {{ display:flex; gap:4px; flex-wrap:wrap; }}
.card button {{ font-size:11px; padding:3px 8px; border-radius:4px; border:1px solid #334155; background:#1e293b; color:#94a3b8; cursor:pointer; }}
.card button:hover {{ background:#334155; color:#fff; }}
.card button.del {{ color:#ef4444; }}
#move-dialog {{ margin:auto; width:min(420px,calc(100% - 32px)); max-height:calc(100% - 32px);
  overflow:auto; color:#e2e8f0; background:#1e293b; padding:22px;
  border:1px solid #64748b; border-radius:14px; color-scheme:dark; }}
#move-dialog::backdrop {{ background:#0f172acc; }}
#move-dialog h2 {{ font-size:20px; }}
#move-subject {{ margin:6px 0 16px; color:#cbd5e1; overflow-wrap:anywhere; }}
#move-dialog label {{ display:block; margin-top:12px; }}
#move-dialog select, #move-dialog button {{ min-height:44px; padding:6px 10px; border-radius:6px;
  font:inherit; background:#0f172a; color:#e2e8f0; border:1px solid #64748b; }}
#move-dialog select {{ display:block; width:100%; max-width:100%; margin-top:4px; }}
#move-dialog select:focus-visible, #move-dialog button:focus-visible {{ outline:2px solid #38bdf8; outline-offset:2px; }}
#move-dialog button:disabled {{ opacity:.65; }}
#move-dialog .move-actions {{ display:flex; justify-content:flex-end; flex-wrap:wrap; gap:8px; }}
#move-error {{ min-height:1.5rem; color:#fbbf24; margin:10px 0; overflow-wrap:anywhere; }}
</style></head><body>
<h1>📋 Dev Manager Kanban</h1>
<div class="sub">Локальная доска задач проекта · данные в <code>.dm/board.json</code></div>
<div class="add-bar">
  <input id="nt" placeholder="Новая задача..." onkeydown="if(event.key==='Enter')add()">
  <button onclick="add()">+ Добавить</button>
</div>
<div class="search-bar">
  <label for="board-search">Поиск по названиям</label>
  <input id="board-search" type="search" autocomplete="off" placeholder="Например: выпуск">
  <p id="board-search-status" role="status" aria-live="polite"></p>
</div>
<p id="message" role="status" aria-live="polite"></p>
<div class="board">
  <div class="column col-todo" data-status="todo"><h2>▢ Todo<span class="column-count">0</span></h2><div id="todo"></div><p class="column-empty" hidden></p></div>
  <div class="column col-doing" data-status="doing"><h2>◐ In Progress<span class="column-count">0</span></h2><div id="doing"></div><p class="column-empty" hidden></p></div>
  <div class="column col-done" data-status="done"><h2>✓ Done<span class="column-count">0</span></h2><div id="done"></div><p class="column-empty" hidden></p></div>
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
<script>{move_dialog}
{client}</script>
</body></html>"#,
        move_dialog = include_str!("board/move_dialog.js"),
        client = include_str!("board/client.js")
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn board_add_task() {
        let mut b = Board::default();
        b.add("Write tests", Status::Todo);
        assert_eq!(b.tasks.len(), 1);
        assert_eq!(b.tasks[0].title, "Write tests");
        assert_eq!(b.tasks[0].status, Status::Todo);
    }

    #[test]
    fn board_move_task() {
        let mut b = Board::default();
        b.add("Task A", Status::Todo);
        assert!(b.move_task("t1", Status::Doing));
        assert_eq!(b.tasks[0].status, Status::Doing);
        assert!(!b.move_task("nonexistent", Status::Done));
    }

    #[test]
    fn board_remove_task() {
        let mut b = Board::default();
        b.add("Task A", Status::Todo);
        b.add("Task B", Status::Done);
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
        b.add("Test task", Status::Doing);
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
        b.add("Original", Status::Todo);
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
    fn ordered_move_response_persists_and_stale_target_does_not_write() {
        let path =
            std::env::temp_dir().join(format!("dm-ordered-board-{}.json", std::process::id()));
        let mut board = Board::default();
        board.add("alpha", Status::Todo);
        board.add("beta", Status::Todo);
        board.add("gamma", Status::Doing);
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
