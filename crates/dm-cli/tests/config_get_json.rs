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
    for shell in ["bash", "powershell"] {
        let completion = run(&["completions", shell]);
        assert!(completion.status.success());
        assert!(String::from_utf8_lossy(&completion.stdout).contains("--json"));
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
    assert_eq!(fs::read(&config).unwrap(), bytes.as_bytes());
}
