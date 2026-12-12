//! Exercises the real CLI and Git only in independent disposable repos.
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};

static NEXT: AtomicUsize = AtomicUsize::new(0);

struct Fixture(PathBuf);

impl Fixture {
    fn new() -> Self {
        let n = NEXT.fetch_add(1, Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!("dm-git-exit-{}-{n}", std::process::id()));
        fs::create_dir(&dir).expect("create test project");
        fs::write(dir.join("local-gitconfig"), "").expect("isolate global Git configuration");
        fs::write(
            dir.join("dm.yaml"),
            "version: 1\nproject_name: git-exit\nservices:\n  first: { path: ./first, repo: ./first, language: other }\n  second: { path: ./second, repo: ./second, language: other }\n",
        )
        .expect("write fixture config");
        let f = Self(dir);
        for repo in ["first", "second"] {
            let path = f.0.join(repo);
            fs::create_dir(&path).expect("new repository directory");
            f.git(&path, &["init", "--quiet", "--initial-branch=fixture"]);
            f.git(
                &path,
                &[
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=fixture@example.invalid",
                    "-c",
                    "commit.gpgsign=false",
                    "commit",
                    "--quiet",
                    "--allow-empty",
                    "-m",
                    "fixture",
                ],
            );
        }
        f.git(&f.0.join("first"), &["branch", "target"]);
        f
    }

    fn env(&self, cmd: &mut Command) {
        cmd.env("GIT_CONFIG_NOSYSTEM", "1")
            .env("GIT_CONFIG_GLOBAL", self.0.join("local-gitconfig"))
            .env("GIT_TERMINAL_PROMPT", "0")
            .env_remove("GIT_DIR")
            .env_remove("GIT_COMMON_DIR")
            .env_remove("GIT_WORK_TREE")
            .env_remove("GIT_INDEX_FILE")
            .env_remove("GIT_CONFIG_COUNT")
            .env_remove("GIT_CONFIG_PARAMETERS");
    }

    fn git(&self, cwd: &Path, args: &[&str]) -> Vec<u8> {
        let mut cmd = Command::new("git");
        self.env(&mut cmd);
        let out = cmd.current_dir(cwd).args(args).output().expect("run Git");
        assert!(out.status.success(), "{args:?}: {out:?}");
        out.stdout
    }

    fn rebase(&self, onto: &str) -> Output {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_dm"));
        self.env(&mut cmd);
        cmd.current_dir(&self.0)
            .env("NO_COLOR", "1")
            .args(["git", "rebase", onto])
            .output()
            .expect("run actual dm")
    }

    fn heads(&self) -> [Vec<u8>; 2] {
        ["first", "second"].map(|name| self.git(&self.0.join(name), &["rev-parse", "HEAD"]))
    }
}

impl Drop for Fixture {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn rebase_reports_every_repo_then_fails_if_any_failed() {
    let f = Fixture::new();
    let before = f.heads();
    let mixed = f.rebase("target");
    let out = String::from_utf8_lossy(&mixed.stdout);
    assert_eq!(mixed.status.code(), Some(1), "{mixed:?}");
    assert!(out.contains("1/2") && out.contains('✓') && out.contains('✗'));
    assert_eq!(f.heads(), before);

    let failed = f.rebase("missing-fixture-target");
    let out = String::from_utf8_lossy(&failed.stdout);
    assert_eq!(failed.status.code(), Some(1), "{failed:?}");
    assert!(out.contains("0/2") && out.matches('✗').count() == 2);
    assert_eq!(f.heads(), before);
}

#[test]
fn rebase_still_returns_zero_when_every_repo_succeeds() {
    let f = Fixture::new();
    f.git(&f.0.join("second"), &["branch", "target"]);
    let before = f.heads();
    let out = f.rebase("target");
    assert_eq!(out.status.code(), Some(0), "{out:?}");
    assert!(String::from_utf8_lossy(&out.stdout).contains("2/2"));
    assert_eq!(f.heads(), before);
}
