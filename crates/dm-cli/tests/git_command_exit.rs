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
            f.git(&path, &["config", "--local", "core.autocrlf", "false"]);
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

#[test]
fn mixed_rebase_keeps_the_successful_repo_updated() {
    let f = Fixture::new();
    let first = f.0.join("first");
    let second = f.0.join("second");
    let before = f.heads();

    f.git(&first, &["checkout", "--quiet", "target"]);
    fs::write(first.join("feature.txt"), b"accepted in first\n").unwrap();
    f.git(&first, &["add", "--", "feature.txt"]);
    f.git(
        &first,
        &[
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "--quiet",
            "-m",
            "add committed fixture file",
        ],
    );
    let target = f.git(&first, &["rev-parse", "target"]);
    f.git(&first, &["checkout", "--quiet", "fixture"]);
    assert_ne!(before[0], target);
    assert!(!first.join("feature.txt").exists());

    let mixed = f.rebase("target");
    let out = String::from_utf8_lossy(&mixed.stdout);
    assert!(out.contains("1/2") && out.contains('✓') && out.contains('✗'));
    assert_eq!(f.heads(), [target, before[1].clone()]);
    // Git for Windows may choose a local newline policy; inspect the committed blob.
    assert_eq!(
        f.git(&first, &["show", "HEAD:feature.txt"]),
        b"accepted in first\n"
    );
    assert!(!second.join("feature.txt").exists());
    for repo in [&first, &second] {
        assert!(f.git(repo, &["status", "--porcelain"]).is_empty());
        assert!(!repo.join(".git/rebase-merge").exists());
        assert!(!repo.join(".git/rebase-apply").exists());
    }
    assert_eq!(mixed.status.code(), Some(1), "{mixed:?}");
}

#[test]
fn mixed_rebase_preserves_a_real_conflict_for_manual_resolution() {
    let f = Fixture::new();
    let first = f.0.join("first");
    let second = f.0.join("second");
    for repo in [&first, &second] {
        f.git(repo, &["config", "--local", "user.name", "Fixture"]);
        f.git(
            repo,
            &["config", "--local", "user.email", "fixture@example.invalid"],
        );
        f.git(repo, &["config", "--local", "commit.gpgsign", "false"]);
    }
    let commit = |repo: &Path, path: &str, contents: &[u8], message: &str| {
        fs::write(repo.join(path), contents).unwrap();
        f.git(repo, &["add", "--", path]);
        f.git(repo, &["commit", "--quiet", "-m", message]);
    };

    f.git(&first, &["checkout", "--quiet", "target"]);
    commit(
        &first,
        "done.txt",
        b"fast forwarded\n",
        "clean target change",
    );
    let first_target = f.git(&first, &["rev-parse", "HEAD"]);
    f.git(&first, &["checkout", "--quiet", "fixture"]);

    commit(&second, "shared.txt", b"common\n", "common file");
    f.git(&second, &["checkout", "--quiet", "-b", "target"]);
    commit(&second, "shared.txt", b"upstream\n", "upstream change");
    let second_target = f.git(&second, &["rev-parse", "HEAD"]);
    f.git(&second, &["checkout", "--quiet", "fixture"]);
    commit(&second, "shared.txt", b"local\n", "local change");
    let second_original = f.git(&second, &["rev-parse", "HEAD"]);

    let mixed = f.rebase("target");
    let out = String::from_utf8_lossy(&mixed.stdout);
    assert!(
        out.contains("1/2") && out.contains('✓') && out.contains('✗'),
        "{mixed:?}"
    );
    assert_eq!(f.heads(), [first_target.clone(), second_target]);
    assert_eq!(
        f.git(&first, &["show", "HEAD:done.txt"]),
        b"fast forwarded\n"
    );
    assert!(f.git(&first, &["status", "--porcelain"]).is_empty());
    assert_eq!(f.git(&second, &["rev-parse", "ORIG_HEAD"]), second_original);
    assert_eq!(f.git(&second, &["show", ":2:shared.txt"]), b"upstream\n");
    assert_eq!(f.git(&second, &["show", ":3:shared.txt"]), b"local\n");
    assert!(!f.git(&second, &["ls-files", "--unmerged"]).is_empty());

    // A person can still abort the conflicted repo without undoing the good one.
    f.git(&second, &["rebase", "--abort"]);
    assert_eq!(f.heads(), [first_target, second_original]);
    assert!(f.git(&second, &["status", "--porcelain"]).is_empty());
    assert_eq!(mixed.status.code(), Some(1), "{mixed:?}");
}

#[test]
fn branch_reports_checked_out_worktree_failure_and_still_switches_other_repo() {
    let f = Fixture::new();
    let first = f.0.join("first");
    let second = f.0.join("second");
    let occupied = f.0.join("occupied checkout");
    f.git(
        &first,
        &[
            "worktree",
            "add",
            "--quiet",
            "../occupied checkout",
            "target",
        ],
    );
    let before = f.heads();
    let occupied_before = f.git(&occupied, &["rev-parse", "HEAD"]);

    let mut cmd = Command::new(env!("CARGO_BIN_EXE_dm"));
    f.env(&mut cmd);
    let mixed = cmd
        .current_dir(&f.0)
        .env("NO_COLOR", "1")
        .args(["git", "branch", "target"])
        .output()
        .expect("run actual dm");
    let out = String::from_utf8_lossy(&mixed.stdout);
    assert!(out.contains("1/2") && out.contains('✓') && out.contains('✗'));
    assert_eq!(f.heads(), before);
    assert_eq!(f.git(&first, &["branch", "--show-current"]), b"fixture\n");
    assert_eq!(f.git(&second, &["branch", "--show-current"]), b"target\n");
    assert_eq!(f.git(&occupied, &["branch", "--show-current"]), b"target\n");
    assert_eq!(f.git(&occupied, &["rev-parse", "HEAD"]), occupied_before);
    for path in [&first, &second, &occupied] {
        assert!(f.git(path, &["status", "--porcelain"]).is_empty());
    }
    assert_eq!(mixed.status.code(), Some(1), "{mixed:?}");
}

#[test]
fn stash_reports_locked_index_and_keeps_the_other_stash() {
    let f = Fixture::new();
    let first = f.0.join("first");
    let second = f.0.join("second");
    for repo in [&first, &second] {
        fs::write(repo.join("tracked.txt"), b"original\n").unwrap();
        f.git(repo, &["add", "--", "tracked.txt"]);
        f.git(
            repo,
            &[
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "--quiet",
                "-m",
                "tracked fixture",
            ],
        );
        f.git(repo, &["config", "--local", "user.name", "Fixture"]);
        f.git(
            repo,
            &["config", "--local", "user.email", "fixture@example.invalid"],
        );
        f.git(repo, &["config", "--local", "commit.gpgsign", "false"]);
    }
    fs::write(first.join("tracked.txt"), b"first local change\n").unwrap();
    fs::write(second.join("tracked.txt"), b"second local change\n").unwrap();
    let lock = first.join(".git/index.lock");
    fs::write(&lock, b"owned test lock\n").unwrap();
    let before = f.heads();

    let mut cmd = Command::new(env!("CARGO_BIN_EXE_dm"));
    f.env(&mut cmd);
    let mixed = cmd
        .current_dir(&f.0)
        .env("NO_COLOR", "1")
        .args(["git", "stash"])
        .output()
        .expect("run actual dm");
    let stdout = String::from_utf8_lossy(&mixed.stdout);
    assert!(
        stdout.contains("1/2") && stdout.contains('✓') && stdout.contains('✗'),
        "{mixed:?}"
    );
    assert_eq!(f.heads(), before);
    assert_eq!(fs::read(&lock).unwrap(), b"owned test lock\n");
    assert_eq!(
        fs::read(first.join("tracked.txt")).unwrap(),
        b"first local change\n"
    );
    assert_eq!(fs::read(second.join("tracked.txt")).unwrap(), b"original\n");
    assert!(f.git(&first, &["stash", "list"]).is_empty());
    assert_eq!(
        f.git(&second, &["show", "stash@{0}:tracked.txt"]),
        b"second local change\n"
    );
    assert!(f.git(&second, &["status", "--porcelain"]).is_empty());
    assert_eq!(mixed.status.code(), Some(1), "{mixed:?}");
}

#[test]
fn branch_reports_missing_configured_repo_without_touching_its_parent() {
    let f = Fixture::new();
    let first = f.0.join("first");
    let second = f.0.join("second");
    let missing = first.join("missing repo");
    let config = b"version: 1\nproject_name: git-exit\nservices:\n  first: { path: ./first, repo: './first/missing repo', language: other }\n  second: { path: ./second, repo: ./second, language: other }\n";
    fs::write(f.0.join("dm.yaml"), config).unwrap();
    fs::write(first.join("neighbor.txt"), b"untouched\0\r\n").unwrap();
    let before = f.heads();

    let mut cmd = Command::new(env!("CARGO_BIN_EXE_dm"));
    f.env(&mut cmd);
    let mixed = cmd
        .current_dir(&f.0)
        .env("NO_COLOR", "1")
        .args(["git", "branch", "chosen"])
        .output()
        .expect("run actual dm");
    let stdout = String::from_utf8_lossy(&mixed.stdout);
    assert!(
        stdout.contains("1/2") && stdout.contains('✓') && stdout.contains('✗'),
        "{mixed:?}"
    );
    assert_eq!(f.heads(), before);
    assert_eq!(f.git(&first, &["branch", "--show-current"]), b"fixture\n");
    assert_eq!(f.git(&second, &["branch", "--show-current"]), b"chosen\n");
    assert_eq!(
        fs::read(first.join("neighbor.txt")).unwrap(),
        b"untouched\0\r\n"
    );
    assert_eq!(fs::read(f.0.join("dm.yaml")).unwrap(), config);
    assert!(!missing.exists());
    assert!(f.git(&second, &["status", "--porcelain"]).is_empty());
    assert_eq!(mixed.status.code(), Some(1), "{mixed:?}");
}

#[test]
fn clean_stash_and_invalid_branch_preserve_both_repos() {
    let f = Fixture::new();
    let first = f.0.join("first");
    let second = f.0.join("second");
    for repo in [&first, &second] {
        fs::write(repo.join("tracked.txt"), b"stable\0\r\n").unwrap();
        f.git(repo, &["add", "--", "tracked.txt"]);
        f.git(
            repo,
            &[
                "-c",
                "user.name=Fixture",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                "commit",
                "--quiet",
                "-m",
                "tracked fixture",
            ],
        );
    }
    let snapshot = || {
        [&first, &second].map(|repo| {
            (
                f.git(repo, &["rev-parse", "HEAD"]),
                f.git(repo, &["branch", "--show-current"]),
                f.git(repo, &["status", "--porcelain"]),
                f.git(repo, &["stash", "list"]),
                f.git(repo, &["show-ref"]),
                fs::read(repo.join("tracked.txt")).unwrap(),
            )
        })
    };
    let before = snapshot();
    let config = fs::read(f.0.join("dm.yaml")).unwrap();
    let invoke = |args: &[&str]| {
        let mut cmd = Command::new(env!("CARGO_BIN_EXE_dm"));
        f.env(&mut cmd);
        cmd.current_dir(&f.0)
            .env("NO_COLOR", "1")
            .args(args)
            .output()
            .expect("run actual dm")
    };
    let clean = invoke(&["git", "stash"]);
    assert_eq!(clean.status.code(), Some(0), "{clean:?}");
    assert!(String::from_utf8_lossy(&clean.stdout).contains("2/2"));
    assert_eq!(snapshot(), before);

    let invalid = invoke(&["git", "branch", "invalid..name"]);
    let stdout = String::from_utf8_lossy(&invalid.stdout);
    assert!(
        stdout.contains("0/2") && stdout.matches('✗').count() == 2,
        "{invalid:?}"
    );
    assert_eq!(snapshot(), before);
    assert_eq!(fs::read(f.0.join("dm.yaml")).unwrap(), config);
    assert_eq!(invalid.status.code(), Some(1), "{invalid:?}");
}
