//! Exercise explicit and inherited env files through the real CLI.
use std::{fs, path::PathBuf, process::Command};

struct Fixture(PathBuf);

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn env_sync_uses_reset_or_inherited_file_in_the_selected_overlay() {
    let path = std::env::temp_dir().join(format!("dm env слой {}", std::process::id()));
    fs::create_dir(&path).expect("new isolated project");
    let root = Fixture(path);
    fs::create_dir(root.0.join("api")).unwrap();

    let sources = [
        (
            "base.yaml",
            "version: 1\nenv_file: inherited.env\nservices:\n  api:\n    path: ./api\n    language: rust\n",
        ),
        ("dm.yaml", "extends: base.yaml\n"),
        ("dm.reset.yaml", "env_file: '.env'\n"),
        ("dm.inherited.yaml", "project_name: inherited\n"),
        ("inherited.env", "[api]\nLAYER=synthetic_inherited\n"),
        (".env", "[api]\nLAYER=synthetic_default\n"),
    ];
    for (path, content) in sources {
        fs::write(root.0.join(path), content).unwrap();
    }

    for (profile, expected) in [
        ("inherited", "LAYER=synthetic_inherited"),
        ("reset", "LAYER=synthetic_default"),
        ("inherited", "LAYER=synthetic_inherited"),
    ] {
        let result = Command::new(env!("CARGO_BIN_EXE_dm"))
            .args(["--env", profile, "env", "sync"])
            .current_dir(&root.0)
            .env_remove("DM_ENV")
            .env("NO_COLOR", "1")
            .output()
            .expect("run the built binary");
        assert!(
            result.status.success(),
            "profile {profile}: {}",
            String::from_utf8_lossy(&result.stderr)
        );
        let actual = fs::read_to_string(root.0.join("api").join(".env")).unwrap();
        assert!(
            actual.lines().any(|line| line == expected),
            "profile {profile}: {actual}"
        );
    }

    for (path, content) in sources {
        assert_eq!(fs::read_to_string(root.0.join(path)).unwrap(), content);
    }
}

#[test]
fn explicit_default_in_a_child_config_never_falls_back_when_the_source_is_missing() {
    let path = std::env::temp_dir().join(format!("dm env child {}", std::process::id()));
    fs::create_dir(&path).expect("new isolated project");
    let root = Fixture(path);
    fs::create_dir(root.0.join("api")).unwrap();
    let source = root.0.join(".env");
    let target = root.0.join("api").join(".env");
    for (path, text) in [
        (
            "base.yaml",
            "version: 1\nenv_file: inherited.env\nservices:\n  api:\n    path: ./api\n    language: rust\n",
        ),
        ("dm.yaml", "extends: base.yaml\nenv_file: .env\n"),
        ("inherited.env", "[api]\nMARKER=wrong_input\n"),
        ("api/.env", "PRESERVE=fixture\r\n"),
    ] {
        fs::write(root.0.join(path), text).unwrap();
    }
    let sync = || {
        Command::new(env!("CARGO_BIN_EXE_dm"))
            .args(["env", "sync"])
            .current_dir(&root.0)
            .env_remove("DM_ENV")
            .env("NO_COLOR", "1")
            .output()
            .expect("run the built binary")
    };
    let missing = sync();
    assert!(missing.status.success(), "{missing:?}");
    assert!(String::from_utf8_lossy(&missing.stdout).contains("нечего синхронизировать"));
    assert!(!source.exists());
    assert_eq!(fs::read(&target).unwrap(), b"PRESERVE=fixture\r\n");

    let input = b"[api]\r\nMARKER=right_input\r\n";
    fs::write(&source, input).unwrap();
    let first = sync();
    assert!(first.status.success(), "{first:?}");
    let bytes = fs::read(&target).unwrap();
    assert!(
        String::from_utf8_lossy(&bytes)
            .lines()
            .any(|line| line == "MARKER=right_input")
    );
    assert!(sync().status.success());
    assert_eq!(fs::read(&target).unwrap(), bytes);
    assert_eq!(fs::read(&source).unwrap(), input);
    assert_eq!(
        fs::read(root.0.join("inherited.env")).unwrap(),
        b"[api]\nMARKER=wrong_input\n"
    );
}

#[test]
fn reset_profile_updates_only_selected_services_from_nested_working_directory() {
    let path = std::env::temp_dir().join(format!("dm env два сервиса {}", std::process::id()));
    fs::create_dir(&path).expect("new isolated project");
    let root = Fixture(path);
    let api = root.0.join("api");
    let worker = root.0.join("worker");
    fs::create_dir(&api).unwrap();
    fs::create_dir(&worker).unwrap();
    let api_output = api.join(".env");
    let worker_output = worker.join(".env");
    let default_source = root.0.join(".env");
    let inherited_source = root.0.join("inherited.env");
    let inherited = b"[api]\r\nMARKER=inherited_api\r\n[worker]\r\nMARKER=inherited_worker\r\n";
    let explicit = b"[api]\r\nMARKER=default_api\r\n";
    fs::write(
        root.0.join("base.yaml"),
        concat!(
            "version: 1\nenv_file: inherited.env\nservices:\n",
            "  api:\n    path: ./api\n    language: rust\n",
            "  worker:\n    path: ./worker\n    language: rust\n",
        ),
    )
    .unwrap();
    fs::write(root.0.join("dm.yaml"), "extends: base.yaml\n").unwrap();
    fs::write(root.0.join("dm.reset.yaml"), "env_file: .env\n").unwrap();
    fs::write(
        root.0.join("dm.inherited.yaml"),
        "project_name: inherited\n",
    )
    .unwrap();
    fs::write(&inherited_source, inherited).unwrap();
    fs::write(&api_output, b"KEEP=api\r\n").unwrap();
    fs::write(&worker_output, b"KEEP=worker\r\n").unwrap();

    let sync = |profile| {
        let result = Command::new(env!("CARGO_BIN_EXE_dm"))
            .args(["--env", profile, "env", "sync"])
            .current_dir(&api)
            .env_remove("DM_ENV")
            .env("NO_COLOR", "1")
            .output()
            .expect("run the built binary from a service directory");
        assert!(result.status.success(), "profile {profile}: {result:?}");
    };
    let variables = |path: &PathBuf| {
        fs::read_to_string(path)
            .unwrap()
            .lines()
            .filter(|line| !line.is_empty() && !line.starts_with('#'))
            .map(str::to_owned)
            .collect::<Vec<_>>()
    };
    sync("reset");
    assert_eq!(fs::read(&api_output).unwrap(), b"KEEP=api\r\n");
    assert_eq!(fs::read(&worker_output).unwrap(), b"KEEP=worker\r\n");
    assert!(!default_source.exists());

    fs::write(&default_source, explicit).unwrap();
    sync("reset");
    assert_eq!(variables(&api_output), ["MARKER=default_api"]);
    assert_eq!(fs::read(&worker_output).unwrap(), b"KEEP=worker\r\n");
    assert_eq!(fs::read(&default_source).unwrap(), explicit);

    sync("inherited");
    assert_eq!(variables(&api_output), ["MARKER=inherited_api"]);
    assert_eq!(variables(&worker_output), ["MARKER=inherited_worker"]);
    let api_after_inherit = fs::read(&api_output).unwrap();
    let worker_after_inherit = fs::read(&worker_output).unwrap();
    assert_eq!(fs::read(&default_source).unwrap(), explicit);

    fs::remove_file(&default_source).unwrap();
    sync("reset");
    assert!(!default_source.exists());
    assert_eq!(fs::read(&api_output).unwrap(), api_after_inherit);
    assert_eq!(fs::read(&worker_output).unwrap(), worker_after_inherit);
    assert_eq!(fs::read(&inherited_source).unwrap(), inherited);
}
