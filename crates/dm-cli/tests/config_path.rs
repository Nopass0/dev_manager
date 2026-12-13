//! Run real `dm` with disposable configs, including on Windows CI.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};
use std::sync::atomic::{AtomicUsize, Ordering};

static NEXT: AtomicUsize = AtomicUsize::new(0);

struct Project(PathBuf);

impl Project {
    fn new() -> Self {
        let seq = NEXT.fetch_add(1, Ordering::Relaxed);
        let path = std::env::temp_dir().join(format!("dm path тест {}-{seq}", std::process::id()));
        fs::create_dir(&path).unwrap();
        Self(path)
    }

    fn run(&self, cwd: &Path, args: &[&str]) -> Output {
        Command::new(env!("CARGO_BIN_EXE_dm"))
            .current_dir(cwd)
            .args(args)
            .env("DM_ENV", "fixture")
            .env("NO_COLOR", "1")
            .env("RUST_LOG", "off")
            .output()
            .unwrap()
    }
}

impl Drop for Project {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn assert_exact_path(output: Output, expected: &Path) {
    assert!(output.status.success(), "{output:?}");
    assert!(output.stderr.is_empty(), "{output:?}");
    let out = std::str::from_utf8(&output.stdout).unwrap();
    let mut lines = out.lines();
    let found = Path::new(lines.next().expect("one path on stdout"));
    assert!(lines.next().is_none(), "{out:?}");
    assert!(found.is_absolute(), "{found:?}");
    // The Windows working directory may include a short (8.3) component
    // without changing the file it names. Compare canonical forms of both.
    assert_eq!(
        found.canonicalize().unwrap(),
        expected.canonicalize().unwrap()
    );
}

#[test]
fn nearest_file_wins_before_testing_extension_precedence() {
    let p = Project::new();
    let nested = p.0.join("service").join("nested");
    fs::create_dir_all(&nested).unwrap();
    let parent = p.0.join("dm.yaml");
    let service = nested.parent().unwrap();
    let short = service.join("dm.yml");
    let long = service.join("dm.yaml");
    fs::write(&parent, "fixture: parent").unwrap();
    fs::write(&short, "[invalid YAML because path must not parse the file").unwrap();
    fs::write(service.join("dm.fixture.yaml"), "fixture: overlay").unwrap();
    assert_exact_path(p.run(&nested, &["config", "path"]), &short);
    fs::write(&long, "fixture: same level").unwrap();
    assert_exact_path(p.run(&nested, &["config", "path"]), &long);
    assert_eq!(fs::read_to_string(parent).unwrap(), "fixture: parent");
}

#[test]
fn missing_config_is_nonzero_with_no_path_on_stdout() {
    let p = Project::new();
    fs::write(p.0.join("dm.fixture.yaml"), "fixture: overlay only").unwrap();
    let result = p.run(&p.0, &["config", "path"]);
    assert_eq!(result.status.code(), Some(1));
    assert!(result.stdout.is_empty(), "{result:?}");
    assert!(!result.stderr.is_empty());
}

#[test]
fn help_and_bash_completion_list_path_and_reject_extra_arguments() {
    let p = Project::new();
    let help = p.run(&p.0, &["config", "--help"]);
    assert!(help.status.success());
    assert!(String::from_utf8_lossy(&help.stdout).contains("  path "));
    let completion = p.run(&p.0, &["completions", "bash"]);
    assert!(completion.status.success(), "{completion:?}");
    assert!(
        String::from_utf8_lossy(&completion.stdout)
            .lines()
            .any(|line| {
                let mut text = line.trim().trim_matches('"').split_whitespace();
                line.contains("opts=")
                    && text.any(|word| word == "path")
                    && line.contains(" validate")
            })
    );
    let extra = p.run(&p.0, &["config", "path", "ignored"]);
    assert_eq!(extra.status.code(), Some(2));
    assert!(extra.stdout.is_empty());
}
