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
