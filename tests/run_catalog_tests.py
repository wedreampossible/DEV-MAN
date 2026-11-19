"""Run catalog and desktop tests using fresh, private XDG data directories."""
import argparse
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile


REPO = Path(__file__).resolve().parents[1]


def trusted_directory(path: Path, *, private: bool = False) -> bool:
    if not path.is_absolute() or ".." in path.parts:
        return False
    try:
        for directory in (path, *path.parents):
            info = directory.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.geteuid()) or info.st_mode & 0o022:
                return False
        info = path.lstat()
        return not private or (info.st_uid == os.geteuid() and info.st_mode & 0o077 == 0)
    except OSError:
        return False


def fixture_parent() -> Path:
    target = REPO / "target"
    if trusted_directory(target):
        return target
    if not target.exists() and trusted_directory(REPO):
        try:
            target.mkdir(mode=0o700)
        except FileExistsError:
            pass
        except OSError as error:
            print(f"Cannot create {target}: {error}; trying XDG_RUNTIME_DIR", file=sys.stderr)
        if trusted_directory(target):
            return target
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and trusted_directory(Path(runtime), private=True):
        return Path(runtime)
    raise RuntimeError(
        "No safe fixture parent: the repository target has unsafe ancestry and "
        "XDG_RUNTIME_DIR is not a private, trusted directory owned by this user."
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="write a machine-readable summary to stdout")
    args = parser.parse_args()
    os.umask(0o077)
    results = []
    failure = None

    def run(name, *cargo_args, extra=None):
        command = ["cargo", "test", "--locked", "--offline", *cargo_args]
        completed = subprocess.run(
            command, cwd=REPO, env=env | (extra or {}),
            stdout=sys.stderr if args.json else None,
            check=False,
        )
        results.append({"name": name, "exit_code": completed.returncode})
        if completed.returncode:
            raise RuntimeError(f"{name} failed with exit code {completed.returncode}")

    try:
        with tempfile.TemporaryDirectory(prefix="devman-catalog-tests-", dir=fixture_parent()) as directory:
            target = Path(directory) / "target"
            target.mkdir(mode=0o700)
            fixtures = target / "synthetic-xdg-fixtures"
            fixtures.mkdir(mode=0o700)
            unused_data = target / "unused-data"
            unused_data.mkdir(mode=0o700)
            env = os.environ.copy()
            env.update({
                "CARGO_NET_OFFLINE": "true",
                "RUSTUP_AUTO_INSTALL": "0",
                "DMN_TEST_TARGET": str(target),
                "DMN_STORAGE_TEST_BASE": str(fixtures),
                "XDG_DATA_HOME": str(unused_data),
            })

            run("domain and core", "-p", "devman-domain", "-p", "devman-core")
            run("storage integration", "-p", "devman-storage", "--test", "sqlite_catalog")
            run("builder storage integration", "-p", "devman-storage", "--test", "builder_store")
            groups = {
                "transaction-fixtures": [
                    "transaction_fixtures::c1_t08_real_mid_transaction_constraint",
                    "transaction_fixtures::c1_t09a_real_deferred_fk_commit_failure",
                    "transaction_fixtures::c1_t15_effective_production_configuration",
                ],
                "crash-fixtures": [
                    "crash_fixtures::c1_t09b_kill_before_commit",
                    "crash_fixtures::c1_t09c_kill_after_commit",
                    "crash_fixtures::c1_t09d_lost_commit_observation",
                ],
                "remaining-fixtures": [
                    "remaining_fixtures::c1_t10_concurrent_callers",
                    "remaining_fixtures::c1_t11_failed_fresh_schema_transaction",
                ],
            }
            for group, tests in groups.items():
                parent = target / group
                parent.mkdir(mode=0o700)
                for index, test in enumerate(tests):
                    root = parent / str(index)
                    root.mkdir(mode=0o700)
                    run(test, "-p", "devman-storage", "--lib", test, "--", "--exact",
                        extra={"XDG_DATA_HOME": str(root)})

            parent = target / "remaining-fixtures"
            cases = [
                "ancestor", "lock_collision", "lock_symlink", "lock_hardlink",
                "sidecar_symlink", "sidecar_hardlink", "sidecar_mode", "sidecar_directory",
                "root_symlink",
            ]
            for case in cases:
                root = parent / case
                if case == "root_symlink":
                    real_root = parent / "root_symlink_target"
                    real_root.mkdir(mode=0o700)
                    (real_root / "outside").write_bytes(b"outside sentinel")
                    root.symlink_to(real_root, target_is_directory=True)
                else:
                    root.mkdir(mode=0o700)
                test = "remaining_fixtures::c1_t13_remaining_unsafe_paths"
                run(f"{test}:{case}", "-p", "devman-storage", "--lib", test, "--", "--exact",
                    extra={"XDG_DATA_HOME": str(root), "DMN_REMAINING_CASE": case})

            run("desktop", "-p", "devman-desktop")

            node_cmd = ["node", "--test", "tests/plan-requirements.test.mjs", "tests/alpha-0-5-1.test.mjs"]
            node_res = subprocess.run(
                node_cmd, cwd=REPO, env=env,
                stdout=sys.stderr if args.json else None,
                check=False,
            )
            results.append({"name": "frontend unit tests", "exit_code": node_res.returncode})
            if node_res.returncode:
                raise RuntimeError(f"frontend unit tests failed with exit code {node_res.returncode}")
    except (OSError, RuntimeError) as error:
        failure = str(error)
        print(f"Catalog tests failed: {failure}", file=sys.stderr)

    if args.json:
        print(json.dumps({"ok": failure is None, "checks": results, "error": failure}))
    elif failure is None:
        print("Catalog and desktop tests passed; private fixtures were removed.")
    return 0 if failure is None else 1


if __name__ == "__main__":
    sys.exit(main())
