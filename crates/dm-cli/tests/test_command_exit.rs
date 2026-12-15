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
aliases:
  alias-pass: 'echo ALIAS_PASSED'
  alias-fail: 'exit 19'
  alias-signal: 'kill -TERM $$'
  alias-stream-pass: 'sh ./emit-streams.sh 0'
  alias-stream-fail: 'sh ./emit-streams.sh 37'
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

#[test]
fn alias_entry_points_do_not_mask_the_childs_failure() {
    let fixture = Fixture::new();
    let dm = PathBuf::from(env!("CARGO_BIN_EXE_dm"));
    let dmx = fixture
        .0
        .join(format!("dmx{}", std::env::consts::EXE_SUFFIX));
    fs::copy(&dm, &dmx).expect("prepare disposable dmx shortcut");

    for (exe, prefix) in [(&dm, &["alias"][..]), (&dm, &["x"][..]), (&dmx, &[][..])] {
        let invoke = |name: &str| {
            Command::new(exe)
                .args(prefix)
                .arg(name)
                .current_dir(&fixture.0)
                .env("NO_COLOR", "1")
                .output()
                .expect("run actual alias entry point")
        };

        let passed = invoke("alias-pass");
        assert_eq!(passed.status.code(), Some(0));
        assert!(
            String::from_utf8_lossy(&passed.stdout)
                .lines()
                .any(|line| line.trim() == "ALIAS_PASSED")
        );

        let failed = invoke("alias-fail");
        assert_eq!(failed.status.code(), Some(1));
        assert!(String::from_utf8_lossy(&failed.stderr).contains("кодом 19"));
        assert!(!String::from_utf8_lossy(&failed.stdout).contains("выполнен"));

        let missing = invoke("alias-unknown");
        assert_eq!(missing.status.code(), Some(1));
        assert!(
            String::from_utf8_lossy(&missing.stderr).contains("алиас 'alias-unknown' не найден")
        );
    }
}

#[cfg(unix)]
#[test]
fn alias_signal_without_exit_code_does_not_report_success() {
    let fixture = Fixture::new();
    let dm = PathBuf::from(env!("CARGO_BIN_EXE_dm"));
    let dmx = fixture.0.join("dmx");
    fs::copy(&dm, &dmx).expect("prepare disposable dmx shortcut");

    for (exe, prefix) in [(&dm, &["alias"][..]), (&dm, &["x"][..]), (&dmx, &[][..])] {
        let output = Command::new(exe)
            .args(prefix)
            .arg("alias-signal")
            .current_dir(&fixture.0)
            .env("NO_COLOR", "1")
            .output()
            .expect("run alias whose local child terminates itself");
        assert_eq!(output.status.code(), Some(1));
        assert!(String::from_utf8_lossy(&output.stderr).contains("без кода выхода"));
        assert!(!String::from_utf8_lossy(&output.stdout).contains("выполнен"));
    }
}

#[cfg(unix)]
#[test]
fn aliases_keep_child_streams_separate_for_success_and_failure() {
    let fixture = Fixture::new();
    let script = fixture.0.join("emit-streams.sh");
    let source = r#"printf 'CHILD_STDOUT_лес\r\n'
printf 'CHILD_STDERR_предупреждение\r\n' >&2
exit "$1"
"#;
    fs::write(&script, source).unwrap();
    let dm = PathBuf::from(env!("CARGO_BIN_EXE_dm"));
    let dmx = fixture.0.join("dmx");
    fs::copy(&dm, &dmx).unwrap();

    for (exe, prefix) in [(&dm, &["alias"][..]), (&dm, &["x"][..]), (&dmx, &[][..])] {
        for (name, exit) in [("alias-stream-pass", 0), ("alias-stream-fail", 1)] {
            let output = Command::new(exe)
                .current_dir(&fixture.0)
                .env("NO_COLOR", "1")
                .args(prefix)
                .arg(name)
                .output()
                .unwrap();
            let stdout = std::str::from_utf8(&output.stdout).unwrap();
            let stderr = std::str::from_utf8(&output.stderr).unwrap();
            assert_eq!(stdout.matches("CHILD_STDOUT_лес\r\n").count(), 1);
            assert_eq!(stderr.matches("CHILD_STDERR_предупреждение\r\n").count(), 1);
            assert!(!stdout.contains("CHILD_STDERR") && !stderr.contains("CHILD_STDOUT"));
            assert_eq!(
                output.status.code(),
                Some(exit),
                "{name}: {stdout}\n{stderr}"
            );
            if exit != 0 {
                assert!(stderr.contains("кодом 37"), "{stderr}");
            }
        }
    }
    assert_eq!(fs::read_to_string(script).unwrap(), source);
}
