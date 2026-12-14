//! Standalone Cargo runs need the same isolation as tests/run_catalog_tests.py.
//! A child process owns each XDG root. Never mutate the multithreaded harness's environment.
use std::{
    env, fs,
    os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, symlink},
    path::{Component, Path, PathBuf},
    process::Command,
    time::{SystemTime, UNIX_EPOCH},
};

fn trusted(path: &Path, uid: u32, private: bool) -> bool {
    path.is_absolute()
        && path.components().all(|c| matches!(c, Component::Normal(_) | Component::RootDir))
        && path.ancestors().all(|dir| {
            fs::symlink_metadata(dir).is_ok_and(|m| {
                m.is_dir() && (m.uid() == 0 || m.uid() == uid) && m.mode() & 0o022 == 0
                    && (!private || dir != path || (m.uid() == uid && m.mode() & 0o7777 == 0o700))
            })
        })
}

fn parent(uid: u32) -> PathBuf {
    if let Some(raw) = env::var_os("DMN_TEST_TARGET") {
        let target = PathBuf::from(raw);
        assert_eq!(target.file_name().unwrap(), "target");
        assert!(trusted(&target, uid, false), "unsafe DMN_TEST_TARGET");
        return target;
    }
    let target = Path::new(env!("CARGO_MANIFEST_DIR")).ancestors().nth(2).unwrap().join("target");
    if trusted(&target, uid, false) {
        return target;
    }
    let runtime = PathBuf::from(env::var_os("XDG_RUNTIME_DIR").expect("no trusted target or private XDG_RUNTIME_DIR"));
    assert!(trusted(&runtime, uid, true), "unsafe XDG_RUNTIME_DIR");
    runtime
}

struct Scratch(PathBuf);

impl Drop for Scratch {
    fn drop(&mut self) {
        if let Err(err) = fs::remove_dir_all(&self.0) {
            eprintln!("Could not remove private storage fixtures: {err}");
        }
    }
}

fn mkdir(path: PathBuf) -> PathBuf {
    fs::DirBuilder::new().mode(0o700).create(&path).expect("create fresh private fixture");
    path
}

/// Explicit permissions keep hard-link checks independent of the caller's umask.
pub fn write_private(path: impl AsRef<Path>, bytes: &[u8]) {
    use std::io::Write;
    fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(path)
        .unwrap()
        .write_all(bytes)
        .unwrap();
}

/// Return true only after the exact test has passed in each required child.
/// The catalog runner already prepares case-specific roots and runs those tests directly.
pub fn ran_in_child() -> bool {
    let uid = fs::read_to_string("/proc/self/status").unwrap().lines()
        .find_map(|line| line.strip_prefix("Uid:"))
        .and_then(|row| row.split_whitespace().nth(1))
        .and_then(|id| id.parse::<u32>().ok()).expect("effective uid");
    assert_ne!(uid, 0, "storage fixtures require a non-root user");
    let test = std::thread::current();
    let name = test.name().expect("named Rust test");
    let group = match name.split_once("::") {
        Some(("transaction_fixtures", _)) => "transaction-fixtures",
        Some(("crash_fixtures", _)) => "crash-fixtures",
        Some(("remaining_fixtures", _)) => "remaining-fixtures",
        None => "integration-fixtures",
        _ => panic!("unrecognized storage test module"),
    };
    if let Some(raw) = env::var_os("DMN_STORAGE_TEST_BASE") {
        let base = PathBuf::from(raw);
        let target = base.parent().expect("dedicated storage test target");
        assert_eq!(target.file_name().unwrap(), "target");
        assert_eq!(base.file_name().unwrap(), "synthetic-xdg-fixtures");
        assert!(trusted(&base, uid, true), "unsafe storage test base");
        if group == "integration-fixtures" {
            return false;
        }
        // A workspace run may supply the integration base without per-test fault roots.
        if let Some(root) = env::var_os("XDG_DATA_HOME").map(PathBuf::from) {
            let expected = target.join(group);
            if root.parent() == Some(expected.as_path()) {
                assert!(trusted(&expected, uid, true));
                if name == "remaining_fixtures::c1_t13_remaining_unsafe_paths"
                    && env::var("DMN_REMAINING_CASE").as_deref() == Ok("root_symlink")
                {
                    assert_eq!(root, expected.join("root_symlink"));
                    assert!(trusted(&expected.join("root_symlink_target"), uid, true));
                } else {
                    assert!(trusted(&root, uid, true));
                }
                return false;
            }
        }
    }

    let nonce = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
    let scratch = Scratch(mkdir(parent(uid).join(format!("devman-storage-{}-{nonce}", std::process::id()))));
    let target = mkdir(scratch.0.join("target"));
    let base = mkdir(target.join("synthetic-xdg-fixtures"));
    let roots = mkdir(target.join(group));
    let cases: &[&str] = if name == "remaining_fixtures::c1_t13_remaining_unsafe_paths" {
        &["ancestor","lock_collision","lock_symlink","lock_hardlink","sidecar_symlink",
          "sidecar_hardlink","sidecar_mode","sidecar_directory","root_symlink"]
    } else {
        &["data"]
    };
    for &case in cases {
        let root = roots.join(case);
        if case == "root_symlink" {
            let real = mkdir(roots.join("root_symlink_target"));
            write_private(real.join("outside"), b"outside sentinel");
            symlink(real, &root).unwrap();
        } else {
            mkdir(root.clone());
        }
        let mut cmd = Command::new(env::current_exe().unwrap());
        cmd.args(["--exact", name, "--nocapture", "--test-threads=1"])
            .env("DMN_TEST_TARGET", &target)
            .env("DMN_STORAGE_TEST_BASE", &base)
            .env("XDG_DATA_HOME", &root)
            .env_remove("DMN_REMAINING_CASE");
        if case != "data" {
            cmd.env("DMN_REMAINING_CASE", case);
        }
        let output = cmd.output().expect("launch isolated storage test");
        let log = String::from_utf8_lossy(&output.stdout);
        assert!(output.status.success() && log.contains("test result: ok. 1 passed;"),
                "isolated {name} ({case}) failed: {log}\n{}", String::from_utf8_lossy(&output.stderr));
    }
    true
}
