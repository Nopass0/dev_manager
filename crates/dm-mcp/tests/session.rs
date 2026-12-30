use dm_mcp::{ProjectSnapshot, serve, serve_with_source_read};
use serde_json::{Value, json};
use std::fs;
use std::io::{Cursor, ErrorKind};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicUsize, Ordering};

static NEXT: AtomicUsize = AtomicUsize::new(0);

struct Temp(PathBuf);

impl Temp {
    fn new() -> Self {
        let path = std::env::temp_dir().join(format!(
            "dm-mcp-test-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        fs::create_dir(&path).unwrap();
        Self(path)
    }
}

impl Drop for Temp {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn begin() -> Value {
    json!({"jsonrpc":"2.0", "id":"init", "method":"initialize", "params":{
        "protocolVersion":"2025-11-25", "clientInfo":{"name":"test","version":"1"},
        "capabilities":{}
    }})
}

fn request(id: u32, method: &str, params: Value) -> Value {
    json!({"jsonrpc":"2.0","id":id,"method":method,"params":params})
}

fn drive(proj: &ProjectSnapshot, msgs: &[Value]) -> Vec<Value> {
    let lines = msgs
        .iter()
        .map(|x| x.to_string() + "\r\n")
        .collect::<String>();
    let mut bytes = Vec::new();
    serve(proj, Cursor::new(lines.as_bytes()), &mut bytes).unwrap();
    String::from_utf8(bytes)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect()
}

#[test]
fn project_info_schema_describes_an_empty_workspace_without_grants() {
    let temp = Temp::new();
    let project = ProjectSnapshot::open(&temp.0, &[]).unwrap();
    let replies = drive(
        &project,
        &[
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            request(1, "tools/list", json!({})),
            request(
                2,
                "tools/call",
                json!({"name":"project.info","arguments":{}}),
            ),
        ],
    );
    let info = replies[1]["result"]["tools"]
        .as_array()
        .unwrap()
        .iter()
        .find(|tool| tool["name"] == "project.info")
        .unwrap();
    let schema = &info["outputSchema"];
    assert_eq!(
        schema["required"],
        json!(["name", "sourceCount", "readOnly", "access"])
    );
    assert_eq!(schema["additionalProperties"], false);
    assert_eq!(schema["properties"]["sourceCount"]["minimum"], 0);
    assert_eq!(schema["properties"]["sourceCount"]["maximum"], 64);
    assert_eq!(schema["properties"]["readOnly"]["const"], true);
    let access = &schema["properties"]["access"];
    assert_eq!(access["additionalProperties"], false);
    for key in ["write", "execute", "network"] {
        assert_eq!(access["properties"][key]["const"], false);
    }
    let result = &replies[2]["result"];
    assert_eq!(
        result["structuredContent"],
        json!({
            "name":temp.0.file_name().unwrap().to_str().unwrap(),
            "sourceCount":0,"readOnly":true,"access":{
                "sourceExcerpts":false,"markerMetadata":false,
                "write":false,"execute":false,"network":false
            }
        })
    );
    assert_eq!(
        serde_json::from_str::<Value>(result["content"][0]["text"].as_str().unwrap()).unwrap(),
        result["structuredContent"]
    );
}

#[test]
fn project_info_pages_only_explicit_startup_source_ids() {
    let temp = Temp::new();
    let names = ["z.rs", "я.rs", "a two.rs", "m.rs", "b.rs"];
    for name in names.into_iter().chain(["unselected.rs"]) {
        fs::write(
            temp.0.join(name),
            "fixture body must never leave the server",
        )
        .unwrap();
    }
    let paths: Vec<PathBuf> = names.into_iter().map(PathBuf::from).collect();
    let snapshot = ProjectSnapshot::open(&temp.0, &paths).unwrap();
    let info = |id, args| {
        request(
            id,
            "tools/call",
            json!({"name":"project.info","arguments":args}),
        )
    };
    let replies = drive(
        &snapshot,
        &[
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            info(1, json!({})),
            info(2, json!({"sourceOffset":0})),
            info(3, json!({"sourceOffset":4})),
            info(4, json!({"sourceOffset":5})),
            info(5, json!({"sourceOffset":6})),
            info(6, json!({"sourceOffset":null})),
            info(7, json!({"sourceOffset":-1})),
            info(8, json!({"sourceOffset":0,"file":"unselected.rs"})),
        ],
    );
    assert!(
        replies[1]["result"]["structuredContent"]
            .get("sourcePage")
            .is_none()
    );
    for (index, expected) in [
        (
            2,
            json!({"ids":["a two.rs","b.rs","m.rs","z.rs"],"nextOffset":4}),
        ),
        (3, json!({"ids":["я.rs"],"nextOffset":null})),
        (4, json!({"ids":[],"nextOffset":null})),
    ] {
        let result = &replies[index]["result"];
        assert_eq!(result["structuredContent"]["sourcePage"], expected);
        assert_eq!(
            result["structuredContent"]["access"]["sourceExcerpts"],
            false
        );
        assert_eq!(
            serde_json::from_str::<Value>(result["content"][0]["text"].as_str().unwrap()).unwrap(),
            result["structuredContent"]
        );
    }
    for response in &replies[5..] {
        assert_eq!(response["result"]["isError"], true);
    }
    let wire = replies.iter().map(Value::to_string).collect::<String>();
    assert!(!wire.contains("fixture body"));
}

#[cfg(unix)]
#[test]
fn source_page_with_escaped_ids_fits_one_frame() {
    let temp = Temp::new();
    let dir = "\"".repeat(246);
    fs::create_dir(temp.0.join(&dir)).unwrap();
    let paths: Vec<PathBuf> = (0..4)
        .map(|i| Path::new(&dir).join(format!("{}{i}.rs", "\"".repeat(246))))
        .collect();
    for p in &paths {
        fs::write(temp.0.join(p), "ignored").unwrap();
    }
    let project = ProjectSnapshot::open(&temp.0, &paths).unwrap();
    let replies = drive(
        &project,
        &[
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            request(
                1,
                "tools/call",
                json!({"name":"project.info","arguments":{"sourceOffset":0}}),
            ),
        ],
    );
    assert_eq!(
        replies[1]["result"]["structuredContent"]["sourcePage"]["ids"]
            .as_array()
            .unwrap()
            .len(),
        4
    );
    assert!(replies[1].to_string().len() < 16 * 1024);
}

#[test]
fn code_search_schema_only_describes_bounded_location_metadata() {
    let temp = Temp::new();
    let project = ProjectSnapshot::open(&temp.0, &[]).unwrap();
    let replies = drive(
        &project,
        &[
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            request(1, "tools/list", json!({})),
            request(
                2,
                "tools/call",
                json!({"name":"code.search","arguments":{"query":"needle"}}),
            ),
        ],
    );
    let search = replies[1]["result"]["tools"]
        .as_array()
        .unwrap()
        .iter()
        .find(|tool| tool["name"] == "code.search")
        .unwrap();
    let schema = &search["outputSchema"];
    assert_eq!(schema["required"], json!(["matches", "truncated"]));
    assert_eq!(schema["additionalProperties"], false);
    assert_eq!(schema["properties"]["matches"]["maxItems"], 100);
    let location = &schema["properties"]["matches"]["items"];
    assert_eq!(location["required"], json!(["path", "line", "column"]));
    assert_eq!(location["additionalProperties"], false);
    assert_eq!(location["properties"]["path"]["maxLength"], 512);
    assert_eq!(location["properties"]["line"]["minimum"], 1);
    assert_eq!(location["properties"]["column"]["minimum"], 1);
    let out = &replies[2]["result"];
    assert_eq!(
        out["structuredContent"],
        json!({"matches":[],"truncated":false})
    );
    assert_eq!(
        serde_json::from_str::<Value>(out["content"][0]["text"].as_str().unwrap()).unwrap(),
        out["structuredContent"]
    );
}

#[test]
fn ascii_search_is_opt_in_and_keeps_authorized_utf8_positions() {
    let temp = Temp::new();
    fs::write(temp.0.join("chosen.rs"), "🧊 aB Ab áB\r\nAB").unwrap();
    fs::write(temp.0.join("other.rs"), "AB").unwrap();
    let snapshot = ProjectSnapshot::open(&temp.0, &["chosen.rs".into()]).unwrap();
    let search = |id, args| {
        request(
            id,
            "tools/call",
            json!({"name":"code.search","arguments":args}),
        )
    };
    let replies = drive(
        &snapshot,
        &[
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            search(1, json!({"query":"AB","sourceId":"chosen.rs"})),
            search(
                2,
                json!({"query":"AB","sourceId":"chosen.rs","asciiIgnoreCase":true,"lineRange":{"start":1,"end":1}}),
            ),
            search(
                3,
                json!({"query":"AB","sourceId":"other.rs","asciiIgnoreCase":true}),
            ),
            search(
                4,
                json!({"query":"AB","sourceId":"chosen.rs","asciiIgnoreCase":null}),
            ),
        ],
    );
    assert_eq!(
        replies[1]["result"]["structuredContent"],
        json!({
            "matches":[{"path":"chosen.rs","line":2,"column":1}],"truncated":false,
        })
    );
    assert_eq!(
        replies[2]["result"]["structuredContent"],
        json!({
            "matches":[{"path":"chosen.rs","line":1,"column":3},{"path":"chosen.rs","line":1,"column":6}],
            "truncated":false,
        })
    );
    assert_eq!(replies[3]["result"]["isError"], true);
    assert_eq!(replies[4]["result"]["isError"], true);
}

#[test]
fn real_utf8_locations_with_explicit_scope_and_order() {
    let temp = Temp::new();
    fs::create_dir(temp.0.join("with space")).unwrap();
    let selected = temp.0.join("with space/α.rs");
    fs::write(&selected, "я needle needle\r\nno\r\nneedle\r\n").unwrap();
    fs::write(temp.0.join("not-selected.rs"), "needle").unwrap();
    fs::write(temp.0.join(".env"), "needle=private").unwrap();
    let proj = ProjectSnapshot::open(&temp.0, &["with space/α.rs".into()]).unwrap();
    fs::write(&selected, "no").unwrap(); // calls only see the startup snapshot
    let replies = drive(
        &proj,
        &[
            request(0, "tools/list", json!({})),
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            request(1, "tools/list", json!({})),
            request(2, "tools/call", json!({"name":"project.info"})),
            request(
                3,
                "tools/call",
                json!({"name":"code.search","arguments":{"query":"needle","limit":2}}),
            ),
            request(
                4,
                "tools/call",
                json!({"name":"code.search","arguments":{"query":"needle","limit":3}}),
            ),
            request(
                5,
                "tools/call",
                json!({"name":"code.search","arguments":{"query":"needle","path":".."}}),
            ),
            request(6, "tools/call", json!({"name":"shell.exec"})),
        ],
    );
    assert_eq!(replies.len(), 8);
    assert_eq!(replies[0]["error"]["code"], -32002);
    assert_eq!(replies[1]["id"], "init");
    assert_eq!(replies[2]["result"]["tools"].as_array().unwrap().len(), 2);
    assert_eq!(replies[3]["result"]["structuredContent"]["sourceCount"], 1);
    assert_eq!(
        replies[3]["result"]["structuredContent"]["access"],
        json!({
            "sourceExcerpts": false,
            "markerMetadata": false,
            "write": false,
            "execute": false,
            "network": false
        })
    );
    let s = &replies[4]["result"]["structuredContent"];
    assert_eq!(
        s["matches"],
        json!([
            {"path":"with space/α.rs","line":1,"column":3},
            {"path":"with space/α.rs","line":1,"column":10}
        ])
    );
    assert_eq!(s["truncated"], true);
    assert_eq!(
        replies[5]["result"]["structuredContent"]["truncated"],
        false
    );
    assert_eq!(replies[6]["result"]["isError"], true);
    assert_eq!(replies[7]["error"]["code"], -32602);
}

#[test]
fn invalid_frames_do_not_turn_into_paths_or_unbounded_allocations() {
    let tmp = Temp::new();
    let project = ProjectSnapshot::open(&tmp.0, &[]).unwrap();
    let mut out = Vec::new();
    let mut invalid = Cursor::new(b"not-json\n".as_slice());
    serve(&project, &mut invalid, &mut out).unwrap();
    assert_eq!(
        serde_json::from_slice::<Value>(&out).unwrap()["error"]["code"],
        -32700
    );
    out.clear();
    let mut input = vec![b'a'; 16 * 1024 + 1];
    input.push(b'\n');
    assert_eq!(
        serve(&project, Cursor::new(input), &mut out)
            .unwrap_err()
            .kind(),
        ErrorKind::InvalidData
    );
    assert!(out.is_empty());
    assert_eq!(
        serve(&project, Cursor::new(b"{}".as_slice()), out)
            .unwrap_err()
            .kind(),
        ErrorKind::UnexpectedEof
    );
}

#[test]
fn rejects_hidden_traversal_duplicates_and_non_source_files() {
    let tmp = Temp::new();
    for path in ["visible.rs", ".hidden.rs", "test-secret.rs", "sample.toml"] {
        fs::write(tmp.0.join(path), "fixture").unwrap();
    }
    for path in [
        ".hidden.rs",
        "../visible.rs",
        "test-secret.rs",
        "sample.toml",
        "NUL.rs",
        "visible.rs:stream",
    ] {
        assert!(
            ProjectSnapshot::open(&tmp.0, &[Path::new(path).into()]).is_err(),
            "{path}"
        );
    }
    assert!(ProjectSnapshot::open(&tmp.0, &["visible.rs".into(), "visible.rs".into()]).is_err());
    assert!(ProjectSnapshot::open(&tmp.0, &[tmp.0.join("visible.rs")]).is_err());
}

#[cfg(unix)]
#[test]
fn skips_symlinks_hardlinks_and_symlinked_directories() {
    use std::os::unix::fs::symlink;
    let tmp = Temp::new();
    let outside = Temp::new();
    let file = outside.0.join("outside.rs");
    fs::write(&file, "not authorized").unwrap();
    symlink(&file, tmp.0.join("alias.rs")).unwrap();
    symlink(&outside.0, tmp.0.join("external")).unwrap();
    fs::hard_link(&file, tmp.0.join("hard.rs")).unwrap();
    for path in ["alias.rs", "external/outside.rs", "hard.rs"] {
        assert!(
            ProjectSnapshot::open(&tmp.0, &[path.into()]).is_err(),
            "{path}"
        );
    }
}

#[test]
fn excerpt_is_opt_in_and_cannot_read_after_snapshot_or_escape_it() {
    let temp = Temp::new();
    fs::create_dir(temp.0.join("with space")).unwrap();
    let file = temp.0.join("with space/α.rs");
    fs::write(
        &file,
        format!("я needle\r\n\t🧪\r\n{}\n\u{001b}[0m", "a".repeat(2049)),
    )
    .unwrap();
    fs::write(temp.0.join("unselected.rs"), "unselected").unwrap();
    let snapshot = ProjectSnapshot::open(&temp.0, &["with space/α.rs".into()]).unwrap();
    fs::remove_file(file).unwrap();
    let read = |id, value| {
        request(
            id,
            "tools/call",
            json!({"name":"code.read","arguments":value}),
        )
    };
    let messages = [
        begin(),
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
        request(1, "tools/list", json!({})),
        read(2, json!({"path":"with space/α.rs","start":1,"count":2})),
        read(3, json!({"path":"with space/α.rs","start":3,"count":1})),
        read(4, json!({"path":"with space/α.rs","start":4,"count":1})),
        read(5, json!({"path":"with space/α.rs","start":1,"count":33})),
        read(6, json!({"path":"with space/α.rs","start":1,"count":8})),
        read(7, json!({"path":"../unselected.rs","start":1,"count":1})),
        read(8, json!({"path":"unselected.rs","start":1,"count":1})),
        read(9, json!({"path":"with space/α.rs","start":0,"count":1})),
    ];
    let unprivileged = drive(&snapshot, &messages);
    assert_eq!(
        unprivileged[1]["result"]["tools"].as_array().unwrap().len(),
        2
    );
    assert_eq!(unprivileged[2]["error"]["code"], -32602);
    let input = messages
        .iter()
        .map(|msg| msg.to_string() + "\n")
        .collect::<String>();
    let mut out = Vec::new();
    serve_with_source_read(&snapshot, Cursor::new(input.as_bytes()), &mut out, true).unwrap();
    let replies: Vec<Value> = String::from_utf8(out)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    let tools = replies[1]["result"]["tools"].as_array().unwrap();
    assert_eq!(tools.len(), 3);
    let read = tools
        .iter()
        .find(|tool| tool["name"] == "code.read")
        .unwrap();
    let schema = &read["outputSchema"];
    assert_eq!(schema["required"], json!(["path", "lines"]));
    assert_eq!(schema["additionalProperties"], false);
    let lines = &schema["properties"]["lines"];
    assert_eq!(lines["minItems"], 1);
    assert_eq!(lines["maxItems"], 32);
    assert_eq!(lines["items"]["required"], json!(["number", "text"]));
    assert_eq!(lines["items"]["additionalProperties"], false);
    let response = &replies[2]["result"];
    let legacy: Value =
        serde_json::from_str(response["content"][0]["text"].as_str().unwrap()).unwrap();
    assert_eq!(legacy, response["structuredContent"]);
    assert_eq!(
        response["structuredContent"],
        json!({
            "path":"with space/α.rs",
            "lines":[{"number":1,"text":"я needle"},{"number":2,"text":"\t🧪"}]
        })
    );
    assert!(
        replies[3..]
            .iter()
            .all(|reply| reply["result"]["isError"] == true)
    );
}

#[test]
fn startup_markers_expose_only_metadata_and_are_opt_in() {
    let tmp = Temp::new();
    fs::write(tmp.0.join("sample.rs"), "α\r\ntrusted synthetic sample\r\n").unwrap();
    fs::write(tmp.0.join("excluded.rs"), "outside").unwrap();
    let sources = ["sample.rs".into()];
    for bad in ["p:excluded.rs:1", "p:sample.rs:3", "p:sample.rs:0"] {
        assert!(
            ProjectSnapshot::open(&tmp.0, &sources)
                .unwrap()
                .with_markers(&[bad.into()])
                .is_err()
        );
    }
    let project = ProjectSnapshot::open(&tmp.0, &sources)
        .unwrap()
        .with_markers(&["z:sample.rs:2".into(), "a:sample.rs:1".into()])
        .unwrap();
    fs::remove_file(tmp.0.join("sample.rs")).unwrap();
    let messages = [
        begin(),
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
        request(1, "tools/list", json!({})),
        request(2, "tools/call", json!({"name":"project.markers"})),
        request(
            3,
            "tools/call",
            json!({"name":"project.markers","arguments":{"path":"excluded.rs"}}),
        ),
        request(
            4,
            "tools/call",
            json!({"name":"code.read","arguments":{"path":"sample.rs","start":1,"count":1}}),
        ),
    ];
    let replies = drive(&project, &messages);
    let tools = replies[1]["result"]["tools"].as_array().unwrap();
    assert_eq!(tools.len(), 3);
    assert_eq!(tools[2]["name"], "project.markers");
    assert_eq!(
        replies[2]["result"]["structuredContent"],
        json!({"markers":[
            {"id":"a","path":"sample.rs","line":1}, {"id":"z","path":"sample.rs","line":2}
        ]})
    );
    assert_eq!(replies[3]["result"]["isError"], true);
    assert_eq!(replies[4]["error"]["code"], -32602);
    assert!(!replies[2].to_string().contains("trusted synthetic sample"));

    let prefixes = [
        json!({"idPrefix":"a"}),
        json!({"idPrefix":"missing"}),
        json!({"idPrefix":""}),
        json!({"idPrefix":"../a"}),
        json!({"idPrefix":null}),
        json!({"idPrefix":"a","path":"sample.rs"}),
        json!({"idPrefix":"a".repeat(33)}),
        json!({"idPrefix":"A"}),
    ];
    let mut requests = vec![
        begin(),
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
    ];
    for (i, arguments) in prefixes.iter().enumerate() {
        requests.push(request(
            u32::try_from(i).unwrap() + 10,
            "tools/call",
            json!({"name":"project.markers","arguments":arguments}),
        ));
    }
    let filtered = drive(&project, &requests);
    assert_eq!(
        filtered[1]["result"]["structuredContent"],
        json!({"markers":[{"id":"a","path":"sample.rs","line":1}]})
    );
    assert_eq!(
        filtered[2]["result"]["structuredContent"],
        json!({"markers":[]})
    );
    assert!(filtered[3..].iter().all(|r| r["result"]["isError"] == true));
}

#[test]
fn exact_marker_selection_does_not_return_longer_ids_or_source_text() {
    let tmp = Temp::new();
    fs::write(tmp.0.join("sample.rs"), "first\r\nsecond\r\n").unwrap();
    let project = ProjectSnapshot::open(&tmp.0, &["sample.rs".into()])
        .unwrap()
        .with_markers(&["a:sample.rs:1".into(), "a-long:sample.rs:2".into()])
        .unwrap();
    let mut requests = vec![
        begin(),
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
        request(2, "tools/list", json!({})),
    ];
    for (i, arguments) in [
        json!({"id":"a"}),
        json!({"idPrefix":"a"}),
        json!({"id":"missing"}),
        json!({"id":"a","idPrefix":"a"}),
        json!({"id":null}),
        json!({"id":"A"}),
        json!({"id":"a".repeat(33)}),
    ]
    .into_iter()
    .enumerate()
    {
        requests.push(request(
            u32::try_from(i).unwrap() + 3,
            "tools/call",
            json!({"name":"project.markers","arguments":arguments}),
        ));
    }
    let replies = drive(&project, &requests);
    let schema = &replies[1]["result"]["tools"][2]["inputSchema"];
    assert_eq!(schema["maxProperties"], 1);
    assert_eq!(schema["properties"]["id"]["maxLength"], 32);
    assert_eq!(
        replies[2]["result"]["structuredContent"],
        json!({"markers":[{"id":"a","path":"sample.rs","line":1}]})
    );
    assert_eq!(
        replies[3]["result"]["structuredContent"],
        json!({"markers":[
            {"id":"a","path":"sample.rs","line":1},
            {"id":"a-long","path":"sample.rs","line":2}
        ]})
    );
    assert_eq!(
        replies[4]["result"]["structuredContent"],
        json!({"markers":[]})
    );
    assert!(replies[5..].iter().all(|r| r["result"]["isError"] == true));
}

#[test]
fn filter_markers_by_exact_startup_source_id_without_opening_it() {
    let tmp = Temp::new();
    fs::create_dir(tmp.0.join("space here")).unwrap();
    fs::write(tmp.0.join("space here/a.rs"), "unpublished fixture first\n").unwrap();
    fs::write(tmp.0.join("b.rs"), "second\n").unwrap();
    let project = ProjectSnapshot::open(&tmp.0, &["space here/a.rs".into(), "b.rs".into()])
        .unwrap()
        .with_markers(&["a:space here/a.rs:1".into(), "b:b.rs:1".into()])
        .unwrap();
    fs::remove_file(tmp.0.join("space here/a.rs")).unwrap();
    let mut calls = vec![
        begin(),
        json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
    ];
    for (i, args) in [
        json!({"sourceId":"space here/a.rs"}),
        json!({"sourceId":"space here/b.rs"}),
        json!({"sourceId":"SPACE HERE/a.rs"}),
        json!({"sourceId":"../b.rs"}),
        json!({"sourceId":".env"}),
        json!({"sourceId":"b.rs","id":"b"}),
        json!({"sourceId":"b.rs","path":"b.rs"}),
        json!({"sourceId":42}),
    ]
    .into_iter()
    .enumerate()
    {
        calls.push(request(
            i as u32 + 2,
            "tools/call",
            json!({"name":"project.markers","arguments":args}),
        ));
    }
    let replies = drive(&project, &calls);
    assert_eq!(
        replies[1]["result"]["structuredContent"],
        json!({"markers":[{"id":"a","path":"space here/a.rs","line":1}]})
    );
    for reply in &replies[2..4] {
        assert_eq!(reply["result"]["structuredContent"], json!({"markers":[]}));
    }
    assert!(
        replies[4..]
            .iter()
            .all(|reply| reply["result"]["isError"] == true)
    );
    assert!(!replies[1].to_string().contains("unpublished fixture"));
}

#[test]
fn code_search_can_select_one_exact_snapshot_id() {
    let temp = Temp::new();
    fs::write(temp.0.join("first.rs"), "word word\n").unwrap();
    fs::write(temp.0.join("other space.rs"), "я word\r\n").unwrap();
    let project =
        ProjectSnapshot::open(&temp.0, &["first.rs".into(), "other space.rs".into()]).unwrap();
    fs::write(temp.0.join("other space.rs"), "new text\n").unwrap();
    let call = |id, query, source| {
        request(
            id,
            "tools/call",
            json!({
                "name":"code.search", "arguments":{"query":query, "limit":1, "sourceId":source},
            }),
        )
    };
    let result = drive(
        &project,
        &[
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            call(1, "word", json!("other space.rs")),
            call(2, "new", json!("other space.rs")),
            call(3, "word", json!("OTHER SPACE.rs")),
            call(4, "word", json!("../first.rs")),
            call(5, "word", Value::Null),
        ],
    );
    assert_eq!(
        result[1]["result"]["structuredContent"],
        json!({
            "matches":[{"path":"other space.rs","line":1,"column":3}], "truncated":false,
        })
    );
    assert_eq!(
        result[2]["result"]["structuredContent"],
        json!({"matches":[], "truncated":false})
    );
    for reply in &result[3..] {
        assert_eq!(reply["result"]["isError"], true);
    }
}

#[test]
fn marker_range_and_prefix_intersect_without_reading_source() {
    let tmp = Temp::new();
    fs::write(
        tmp.0.join("sample.rs"),
        "only metadata\nthere are no excerpts\n",
    )
    .unwrap();
    let project = ProjectSnapshot::open(&tmp.0, &["sample.rs".into()])
        .unwrap()
        .with_markers(&[
            "a-before:sample.rs:1".into(),
            "a-live:sample.rs:2".into(),
            "b-live:sample.rs:2".into(),
        ])
        .unwrap();
    let scope = |prefix| json!({"sourceRange":{"sourceId":"sample.rs","start":2,"end":2,"idPrefix":prefix}});
    let replies = drive(
        &project,
        &[
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            request(
                2,
                "tools/call",
                json!({"name":"project.markers","arguments":scope(json!("a-"))}),
            ),
            request(
                3,
                "tools/call",
                json!({"name":"project.markers","arguments":scope(Value::Null)}),
            ),
        ],
    );
    assert_eq!(
        replies[1]["result"]["structuredContent"],
        json!({"markers":[{"id":"a-live","path":"sample.rs","line":2}]})
    );
    assert_eq!(replies[2]["result"]["isError"], true);
    assert!(!replies[1].to_string().contains("excerpts"));
}

#[test]
fn marker_output_schema_describes_point_range_and_empty_results() {
    let temp = Temp::new();
    fs::write(temp.0.join("sample.rs"), "fixture one\nfixture two\n").unwrap();
    let project = ProjectSnapshot::open(&temp.0, &["sample.rs".into()])
        .unwrap()
        .with_markers(&["point:sample.rs:1".into(), "span:sample.rs:1-2".into()])
        .unwrap();
    let replies = drive(
        &project,
        &[
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            request(5, "tools/list", json!({})),
            request(6, "tools/call", json!({"name":"project.markers"})),
            request(
                7,
                "tools/call",
                json!({"name":"project.markers","arguments":{"id":"absent"}}),
            ),
        ],
    );
    let tools = replies[1]["result"]["tools"].as_array().unwrap();
    assert!(!tools.iter().any(|tool| tool["name"] == "code.read"));
    let markers = tools
        .iter()
        .find(|tool| tool["name"] == "project.markers")
        .unwrap();
    let schema = &markers["outputSchema"];
    assert_eq!(schema["required"], json!(["markers"]));
    let markers = &schema["properties"]["markers"];
    assert_eq!(markers["maxItems"], 16);
    assert_eq!(markers["items"]["required"], json!(["id", "path", "line"]));
    assert_eq!(markers["items"]["additionalProperties"], false);
    assert_eq!(markers["items"]["properties"]["endLine"]["type"], "integer");
    let all = &replies[2]["result"]["structuredContent"];
    assert_eq!(
        all,
        &json!({"markers":[
            {"id":"point","path":"sample.rs","line":1},
            {"id":"span","path":"sample.rs","line":1,"endLine":2}
        ]})
    );
    assert_eq!(
        replies[3]["result"]["structuredContent"],
        json!({"markers":[]})
    );
    assert_eq!(
        serde_json::from_str::<Value>(replies[2]["result"]["content"][0]["text"].as_str().unwrap())
            .unwrap(),
        *all
    );
}

#[test]
fn literal_search_can_bound_one_snapshot_to_inclusive_lines() {
    let temp = Temp::new();
    fs::write(
        temp.0.join("source.rs"),
        "needle\r\nя needle needle\r\nneedle\r\n",
    )
    .unwrap();
    fs::write(temp.0.join("unselected.rs"), "needle\n").unwrap();
    let snapshot = ProjectSnapshot::open(&temp.0, &["source.rs".into()]).unwrap();
    fs::write(temp.0.join("source.rs"), "replaced after startup\n").unwrap();
    let call = |id, arguments| {
        request(
            id,
            "tools/call",
            json!({"name":"code.search","arguments":arguments}),
        )
    };
    let scope = |start, end, limit| json!({"query":"needle","sourceId":"source.rs","lineRange":{"start":start,"end":end},"limit":limit});
    let replies = drive(
        &snapshot,
        &[
            begin(),
            json!({"jsonrpc":"2.0","method":"notifications/initialized"}),
            call(1, scope(2, 2, 2)),
            call(2, scope(2, 2, 1)),
            call(3, scope(3, 99, 1)),
            call(4, scope(99, 99, 1)),
            call(5, scope(2, 1, 2)),
            call(6, scope(0, 2, 2)),
            call(
                7,
                json!({"query":"needle","sourceId":"source.rs","lineRange":null}),
            ),
            call(8, json!({"query":"needle","lineRange":{"start":1,"end":2}})),
            call(
                9,
                json!({"query":"needle","sourceId":"unselected.rs","lineRange":{"start":1,"end":2}}),
            ),
        ],
    );
    let matches = json!([
        {"path":"source.rs","line":2,"column":3},
        {"path":"source.rs","line":2,"column":10},
    ]);
    assert_eq!(
        replies[1]["result"]["structuredContent"],
        json!({"matches":matches,"truncated":false})
    );
    assert_eq!(
        replies[2]["result"]["structuredContent"],
        json!({"matches":[matches[0]],"truncated":true})
    );
    assert_eq!(
        replies[3]["result"]["structuredContent"],
        json!({"matches":[{"path":"source.rs","line":3,"column":1}],"truncated":false})
    );
    assert_eq!(
        replies[4]["result"]["structuredContent"],
        json!({"matches":[],"truncated":false})
    );
    for reply in &replies[5..] {
        assert_eq!(reply["result"]["isError"], true);
    }
}
