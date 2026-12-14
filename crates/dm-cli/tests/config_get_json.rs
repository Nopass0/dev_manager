use std::{
    fs,
    path::PathBuf,
    process::{Command, Output},
    time::{SystemTime, UNIX_EPOCH},
};

#[test]
fn config_get_json_uses_raw_typed_yaml_and_legacy_output_is_unchanged() {
    struct Cleanup(PathBuf);
    impl Drop for Cleanup {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }
    let time = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let root = std::env::temp_dir().join(format!("dm-config-get-{}-{time}", std::process::id()));
    fs::create_dir(&root).unwrap();
    let _cleanup = Cleanup(root.clone());
    let sub = root.join("вложенный каталог");
    fs::create_dir(&sub).unwrap();
    let config = root.join("dm.yaml");
    let bytes = concat!(
        "version: 1\r\n",
        "enabled: true\r\n",
        "none: null\r\n",
        "nonfinite: .inf\r\n",
        "services:\r\n",
        "  api:\r\n",
        "    path: \"./тест # папка\" # комментарий\r\n",
        "    token: '${DO_NOT_SUBSTITUTE}'\r\n",
    );
    fs::write(&config, bytes).unwrap();
    let run = |args: &[&str]| -> Output {
        Command::new(env!("CARGO_BIN_EXE_dm"))
            .args(args)
            .current_dir(&sub)
            .env("DO_NOT_SUBSTITUTE", "wrong replacement")
            .env("NO_COLOR", "1")
            .output()
            .unwrap()
    };
    let help = run(&["config", "get", "--help"]);
    assert!(help.status.success());
    assert!(String::from_utf8_lossy(&help.stdout).contains("--json"));
    assert!(String::from_utf8_lossy(&help.stdout).contains("--from <DIR>"));
    for shell in ["bash", "powershell"] {
        let completion = run(&["completions", shell]);
        assert!(completion.status.success());
        assert!(String::from_utf8_lossy(&completion.stdout).contains("--json"));
        assert!(
            String::from_utf8_lossy(&completion.stdout)
                .matches("--from")
                .count()
                >= 2
        );
    }
    for (key, expected) in [
        ("version", serde_json::json!(1)),
        ("enabled", serde_json::json!(true)),
        ("none", serde_json::Value::Null),
        ("services.api.path", serde_json::json!("./тест # папка")),
        (
            "services.api.token",
            serde_json::json!("${DO_NOT_SUBSTITUTE}"),
        ),
    ] {
        let output = run(&["config", "get", key, "--json"]);
        assert!(output.status.success(), "{output:?}");
        assert_eq!(
            serde_json::from_slice::<serde_json::Value>(&output.stdout).unwrap(),
            expected
        );
        assert!(output.stderr.is_empty(), "{output:?}");
    }
    for key in [
        "path",
        "services",
        "services..path",
        "services.api.missing",
        "nonfinite",
    ] {
        let output = run(&["config", "get", key, "--json"]);
        assert!(!output.status.success(), "{output:?}");
        assert!(output.stdout.is_empty(), "{output:?}");
        assert!(!output.stderr.is_empty());
    }
    let old = run(&["config", "get", "services.api.path"]);
    assert!(old.status.success());
    assert!(String::from_utf8_lossy(&old.stdout).contains("\"./тест # папка\" # комментарий"));
    assert!(run(&["config", "get", "missing"]).status.success());
    let sibling = root.join("другой проект");
    let nested = sibling.join("src");
    fs::create_dir_all(&nested).unwrap();
    let sibling_config = sibling.join("dm.yml");
    let sibling_bytes = "version: 2\r\nservices:\r\n  api:\r\n    path: './другая папка'\r\n";
    fs::write(&sibling_config, sibling_bytes).unwrap();
    let selected = run(&[
        "config",
        "get",
        "services.api.path",
        "--json",
        "--from",
        "../другой проект/src",
    ]);
    assert!(selected.status.success(), "{selected:?}");
    assert_eq!(
        serde_json::from_slice::<serde_json::Value>(&selected.stdout).unwrap(),
        serde_json::json!("./другая папка")
    );
    let displayed = run(&[
        "config",
        "get",
        "services.api.path",
        "--from",
        "../другой проект",
    ]);
    assert!(displayed.status.success(), "{displayed:?}");
    assert!(String::from_utf8_lossy(&displayed.stdout).contains("'./другая папка'"));
    for invalid in ["../missing", "../dm.yaml"] {
        let failed = run(&["config", "get", "version", "--json", "--from", invalid]);
        assert!(!failed.status.success(), "{failed:?}");
        assert!(failed.stdout.is_empty(), "{failed:?}");
    }
    assert_eq!(fs::read(&sibling_config).unwrap(), sibling_bytes.as_bytes());
    assert_eq!(fs::read(&config).unwrap(), bytes.as_bytes());
}
