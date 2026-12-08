//! Exercise the actual CLI, shell and project config in a disposable directory.
use std::fs;
use std::path::PathBuf;
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};

static NEXT: AtomicUsize = AtomicUsize::new(0);

struct Fixture(PathBuf);

impl Fixture {
    fn new() -> Self {
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let root = std::env::temp_dir().join(format!("dm-test-exit-{}-{id}", std::process::id()));
        fs::create_dir(&root).expect("new isolated project");
        fs::write(
            root.join("dm.yaml"),
            r#"project_name: fixture
services:
  first-fail:
    path: .
    language: other
    tests:
      cmd: 'exit 7'
  later-pass:
    path: .
    language: other
    tests:
      cmd: 'echo LATER_TEST_RAN'
  no-tests:
    path: .
    language: other
  spawn-error:
    path: ./missing
    language: other
    tests:
      cmd: 'echo MUST_NOT_RUN'
"#,
        )
        .expect("write project fixture");
        Self(root)
    }

    fn test(&self, service: Option<&str>) -> Output {
        Command::new(env!("CARGO_BIN_EXE_dm"))
            .arg("test")
            .args(service)
            .current_dir(&self.0)
            .env("NO_COLOR", "1")
            .output()
            .expect("run actual dm")
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn failing_service_and_missing_working_directory_return_failure() {
    let fixture = Fixture::new();
    let child_fail = fixture.test(Some("first-fail"));
    assert_eq!(child_fail.status.code(), Some(1));
    let stdout = String::from_utf8_lossy(&child_fail.stdout);
    assert!(stdout.contains("код 7") && stdout.contains("0/1"));

    let spawn_fail = fixture.test(Some("spawn-error"));
    assert_eq!(spawn_fail.status.code(), Some(1));
    let stdout = String::from_utf8_lossy(&spawn_fail.stdout);
    assert!(stdout.contains("ошибка запуска") && stdout.contains("0/1"));
    assert!(!stdout.lines().any(|line| line.trim() == "MUST_NOT_RUN"));
}

#[test]
fn mixed_run_continues_and_does_not_count_skipped_services_as_passing() {
    let fixture = Fixture::new();
    let out = fixture.test(None);
    assert_eq!(out.status.code(), Some(1));
    let stdout = String::from_utf8_lossy(&out.stdout);
    assert!(stdout.lines().any(|line| line.trim() == "LATER_TEST_RAN"));
    assert!(stdout.contains("1/3"));
}

#[test]
fn success_and_explicit_skip_return_zero_without_fake_pass() {
    let fixture = Fixture::new();
    let ok = fixture.test(Some("later-pass"));
    assert!(ok.status.success());
    assert!(String::from_utf8_lossy(&ok.stdout).contains("LATER_TEST_RAN"));

    let skipped = fixture.test(Some("no-tests"));
    assert!(skipped.status.success());
    let stdout = String::from_utf8_lossy(&skipped.stdout);
    assert!(stdout.contains("команда тестов не настроена"));
    assert!(!stdout.contains("все тесты прошли"));
}
