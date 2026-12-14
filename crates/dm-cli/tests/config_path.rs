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
    for args in [&["config", "path"][..], &["config", "path", "--json"][..]] {
        let result = p.run(&p.0, args);
        assert_eq!(result.status.code(), Some(1));
        assert!(result.stdout.is_empty(), "{result:?}");
        assert!(!result.stderr.is_empty());
    }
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

#[test]
fn json_is_one_exact_path_and_never_config_or_overlay_contents() {
    let p = Project::new();
    let escaped = if cfg!(unix) {
        "quote\"\nкаталог"
    } else {
        "путь с пробелом"
    };
    let root = p.0.join(escaped);
    let child = root.join("service");
    fs::create_dir_all(&child).unwrap();
    let file = root.join("dm.yml");
    fs::write(&file, "[unparseable synthetic content").unwrap();
    fs::write(root.join("dm.fixture.yaml"), "synthetic: overlay").unwrap();
    let result = p.run(&child, &["config", "path", "--json"]);
    assert!(result.status.success(), "{result:?}");
    assert!(result.stderr.is_empty(), "{result:?}");
    let raw = std::str::from_utf8(&result.stdout).unwrap();
    assert_eq!(raw.lines().count(), 1);
    assert!(raw.ends_with('\n'));
    let parsed: serde_json::Value = serde_json::from_str(raw).unwrap();
    assert_eq!(parsed.as_object().unwrap().len(), 1);
    let path = Path::new(parsed["path"].as_str().unwrap());
    assert!(path.is_absolute());
    assert_eq!(path.canonicalize().unwrap(), file.canonicalize().unwrap());
}

#[test]
fn json_flag_is_scoped_to_path_and_listed_in_completion() {
    let p = Project::new();
    let help = p.run(&p.0, &["config", "path", "--help"]);
    assert!(help.status.success(), "{help:?}");
    assert!(String::from_utf8_lossy(&help.stdout).contains("--json"));
    let completion = p.run(&p.0, &["completions", "bash"]);
    assert!(completion.status.success(), "{completion:?}");
    let bash = String::from_utf8(completion.stdout).unwrap();
    assert!(
        bash.split("dm__subcmd__config__subcmd__path)")
            .nth(1)
            .unwrap()
            .split(";;")
            .next()
            .unwrap()
            .contains("--json")
    );
    let wrong_action = p.run(&p.0, &["config", "list", "--json"]);
    assert_eq!(wrong_action.status.code(), Some(2));
    assert!(wrong_action.stdout.is_empty());
}

#[cfg(unix)]
#[test]
fn json_refuses_non_utf8_path_without_an_ambiguous_lossy_value() {
    use std::os::unix::ffi::OsStrExt;

    let p = Project::new();
    let root = p.0.join(std::ffi::OsStr::from_bytes(b"bad-\xff"));
    fs::create_dir(&root).unwrap();
    fs::write(root.join("dm.yaml"), "fixture: data").unwrap();
    let plain = p.run(&root, &["config", "path"]);
    assert!(plain.status.success(), "{plain:?}");
    let json = p.run(&root, &["config", "path", "--json"]);
    assert_eq!(json.status.code(), Some(1));
    assert!(json.stdout.is_empty());
    assert!(String::from_utf8_lossy(&json.stderr).contains("configuration path is not UTF-8"));
}

#[test]
fn from_selects_an_explicit_directory_in_relative_and_absolute_forms() {
    let p = Project::new();
    let nested = p.0.join("другой проект").join("service");
    fs::create_dir_all(&nested).unwrap();
    let target = nested.parent().unwrap().join("dm.yml");
    let current = p.0.join("dm.yaml");
    fs::write(&current, "fixture: current").unwrap();
    fs::write(&target, "[must not be parsed").unwrap();

    assert_exact_path(p.run(&p.0, &["config", "path"]), &current);
    assert_exact_path(
        p.run(&p.0, &["config", "path", "--from", "другой проект/service"]),
        &target,
    );
    let json = p.run(
        &p.0,
        &[
            "config",
            "path",
            "--json",
            "--from",
            nested.to_str().unwrap(),
        ],
    );
    assert!(json.status.success(), "{json:?}");
    assert!(json.stderr.is_empty(), "{json:?}");
    let value: serde_json::Value = serde_json::from_slice(&json.stdout).unwrap();
    assert_eq!(
        Path::new(value["path"].as_str().unwrap())
            .canonicalize()
            .unwrap(),
        target.canonicalize().unwrap()
    );
}

#[test]
fn invalid_from_does_not_fall_back_to_the_current_project() {
    let p = Project::new();
    fs::write(p.0.join("dm.yaml"), "fixture: current").unwrap();
    for invalid in ["missing directory", "dm.yaml"] {
        let result = p.run(&p.0, &["config", "path", "--json", "--from", invalid]);
        assert_eq!(result.status.code(), Some(1), "{result:?}");
        assert!(result.stdout.is_empty(), "{result:?}");
        assert!(!result.stderr.is_empty(), "{result:?}");
    }
    let missing = p.run(&p.0, &["config", "path", "--from"]);
    assert_eq!(missing.status.code(), Some(2), "{missing:?}");
    assert!(missing.stdout.is_empty());
    let help = p.run(&p.0, &["config", "path", "--help"]);
    assert!(help.status.success(), "{help:?}");
    assert!(String::from_utf8_lossy(&help.stdout).contains("--from <DIR>"));
    for shell in ["bash", "powershell"] {
        let completions = p.run(&p.0, &["completions", shell]);
        assert!(completions.status.success(), "{completions:?}");
        assert!(String::from_utf8_lossy(&completions.stdout).contains("--from"));
    }
}

#[test]
fn validate_checks_only_the_selected_project_and_does_not_write() {
    let p = Project::new();
    let nested = p.0.join("другой проект").join("service");
    fs::create_dir_all(&nested).unwrap();
    let target = nested.parent().unwrap().join("dm.yml");
    let current = p.0.join("dm.yaml");
    let valid = b"version: 1\r\nservices:\r\n  api:\r\n    path: ./api\r\n";
    let invalid = b"version: 99\r\nservices: {}\r\n";
    fs::write(&current, valid).unwrap();
    fs::write(&target, invalid).unwrap();
    let legacy = p.run(&p.0, &["config", "validate"]);
    assert!(legacy.status.success(), "{legacy:?}");
    let selected = p.run(
        &p.0,
        &["config", "validate", "--from", "другой проект/service"],
    );
    assert_eq!(selected.status.code(), Some(1), "{selected:?}");
    assert!(selected.stdout.is_empty(), "{selected:?}");
    assert!(!selected.stderr.is_empty());
    assert_eq!(fs::read(&current).unwrap(), valid);
    assert_eq!(fs::read(&target).unwrap(), invalid);
    for bad in ["missing directory", "dm.yaml"] {
        let result = p.run(&p.0, &["config", "validate", "--from", bad]);
        assert_eq!(result.status.code(), Some(1), "{result:?}");
        assert!(result.stdout.is_empty(), "{result:?}");
    }

    fs::write(&current, invalid).unwrap();
    fs::write(&target, valid).unwrap();
    let selected = p.run(
        &p.0,
        &["config", "validate", "--from", nested.to_str().unwrap()],
    );
    assert!(selected.status.success(), "{selected:?}");
    assert_eq!(selected.stdout, legacy.stdout);
    assert_eq!(fs::read(&current).unwrap(), invalid);
    assert_eq!(fs::read(&target).unwrap(), valid);
}

#[test]
fn validate_from_is_visible_in_help_and_shell_completions() {
    let p = Project::new();
    let help = p.run(&p.0, &["config", "validate", "--help"]);
    assert!(help.status.success(), "{help:?}");
    assert!(String::from_utf8_lossy(&help.stdout).contains("--from <DIR>"));
    let bash = p.run(&p.0, &["completions", "bash"]);
    assert!(bash.status.success(), "{bash:?}");
    let bash = String::from_utf8(bash.stdout).unwrap();
    let completion = bash
        .split("dm__subcmd__config__subcmd__validate)")
        .nth(1)
        .unwrap()
        .split(";;")
        .next()
        .unwrap();
    assert!(completion.contains("--from"), "{completion}");
    let powershell = p.run(&p.0, &["completions", "powershell"]);
    assert!(powershell.status.success(), "{powershell:?}");
    let powershell = String::from_utf8(powershell.stdout).unwrap();
    let completion = powershell
        .split("dm;config;validate")
        .nth(1)
        .unwrap()
        .split("break")
        .next()
        .unwrap();
    assert!(completion.contains("--from"), "{completion}");
}

#[test]
fn validate_quiet_suppresses_only_success_output() {
    let p = Project::new();
    let nested = p.0.join("отдельный проект").join("nested");
    fs::create_dir_all(&nested).unwrap();
    let target = nested.parent().unwrap().join("dm.yml");
    let current = p.0.join("dm.yaml");
    let valid = b"version: 1\r\nservices:\r\n  api:\r\n    path: ./api\r\n";
    let invalid = b"version: 99\r\nservices: {}\r\n";
    fs::write(&current, invalid).unwrap();
    fs::write(&target, valid).unwrap();
    let source = nested.to_str().unwrap();

    let verbose = p.run(&p.0, &["config", "validate", "--from", source]);
    assert!(verbose.status.success(), "{verbose:?}");
    assert!(!verbose.stdout.is_empty(), "{verbose:?}");
    for switch in ["--quiet", "-q"] {
        let quiet = p.run(&p.0, &["config", "validate", "--from", source, switch]);
        assert!(quiet.status.success(), "{quiet:?}");
        assert!(quiet.stdout.is_empty(), "{quiet:?}");
        assert!(quiet.stderr.is_empty(), "{quiet:?}");
        let failed = p.run(&p.0, &["config", "validate", switch]);
        assert_eq!(failed.status.code(), Some(1), "{failed:?}");
        assert!(failed.stdout.is_empty(), "{failed:?}");
        assert!(!failed.stderr.is_empty(), "{failed:?}");
    }
    assert_eq!(fs::read(&current).unwrap(), invalid);
    assert_eq!(fs::read(&target).unwrap(), valid);
}

#[test]
fn validate_quiet_help_completion_and_scope() {
    let p = Project::new();
    let help = p.run(&p.0, &["config", "validate", "--help"]);
    assert!(help.status.success(), "{help:?}");
    assert!(String::from_utf8_lossy(&help.stdout).contains("-q, --quiet"));
    for shell in ["bash", "powershell"] {
        let result = p.run(&p.0, &["completions", shell]);
        assert!(result.status.success(), "{result:?}");
        let completion = String::from_utf8(result.stdout).unwrap();
        let (action, end) = if shell == "bash" {
            ("dm__subcmd__config__subcmd__validate)", ";;")
        } else {
            ("dm;config;validate", "break")
        };
        let body = completion
            .split(action)
            .nth(1)
            .unwrap()
            .split(end)
            .next()
            .unwrap();
        assert!(body.contains("--quiet"), "{body}");
    }
    let invalid = p.run(&p.0, &["config", "path", "--quiet"]);
    assert_eq!(invalid.status.code(), Some(2), "{invalid:?}");
    assert!(invalid.stdout.is_empty());
}

#[test]
fn list_from_prints_nearest_raw_file_without_expanding_or_reading_overlays() {
    let p = Project::new();
    let selected = p.0.join("другой проект");
    let nested = selected.join("nested");
    fs::create_dir_all(&nested).unwrap();
    let local = b"local: current-project\n";
    fs::write(p.0.join("dm.yaml"), local).unwrap();
    let raw = b"# intentionally malformed: list is not validation\nversion: [\nvalue: ${FIXTURE}\n";
    fs::write(selected.join("dm.yml"), b"extension: loses\n").unwrap();
    fs::write(selected.join("dm.yaml"), raw).unwrap();
    fs::write(selected.join(".env"), b"FIXTURE=unexpanded-fixture\n").unwrap();

    let default = p.run(&p.0, &["config", "list"]);
    assert!(default.status.success());
    assert_eq!(default.stdout, [local.as_slice(), b"\n"].concat());

    let from = p.run(&p.0, &["config", "list", "--from", "другой проект/nested"]);
    assert!(from.status.success(), "{from:?}");
    assert_eq!(from.stdout, [raw.as_slice(), b"\n"].concat());
    assert!(from.stderr.is_empty());
    assert_eq!(fs::read(selected.join("dm.yaml")).unwrap(), raw);

    for invalid in ["missing", "dm.yaml"] {
        let bad = p.run(&p.0, &["config", "list", "--from", invalid]);
        assert!(!bad.status.success(), "{bad:?}");
        assert!(bad.stdout.is_empty());
        assert!(!bad.stderr.is_empty());
    }
}

#[test]
fn list_from_appears_in_help_and_both_generated_completions() {
    let p = Project::new();
    let help = p.run(&p.0, &["config", "list", "--help"]);
    assert!(help.status.success());
    assert!(String::from_utf8_lossy(&help.stdout).contains("--from <DIR>"));

    for (shell, section, end) in [
        ("bash", "dm__subcmd__config__subcmd__list)", ";;"),
        ("powershell", "dm;config;list", "break"),
    ] {
        let match_text = p.run(&p.0, &["completions", shell]);
        assert!(match_text.status.success());
        let completions = String::from_utf8(match_text.stdout).unwrap();
        let flags = completions
            .split(section)
            .nth(1)
            .unwrap()
            .split(end)
            .next()
            .unwrap();
        assert!(flags.contains("--from"), "{shell}: {flags}");
    }
}
