"""Run accepted catalog fixtures with private, fresh XDG roots (no user DB access)."""
import os
from pathlib import Path
import subprocess
import tempfile

os.umask(0o077)
repo = Path(__file__).resolve().parents[1]
base = Path(tempfile.mkdtemp(prefix="alpha1a-tests-", dir=repo / "target"))
fixtures = base / "synthetic-xdg-fixtures"
fixtures.mkdir()
env = os.environ.copy()
env["DMN_STORAGE_TEST_BASE"] = str(fixtures)

def run(*args, extra=None):
    subprocess.run(["cargo", "test", "--locked", "--offline", *args],
                   cwd=repo, env=env | (extra or {}), check=True)

run("-p", "devman-domain", "-p", "devman-core")
run("-p", "devman-storage", "--test", "sqlite_catalog")
for group, tests in {
    "transaction-fixtures": ["transaction_fixtures::c1_t08_real_mid_transaction_constraint",
        "transaction_fixtures::c1_t09a_real_deferred_fk_commit_failure",
        "transaction_fixtures::c1_t15_effective_production_configuration"],
    "crash-fixtures": ["crash_fixtures::c1_t09b_kill_before_commit",
        "crash_fixtures::c1_t09c_kill_after_commit", "crash_fixtures::c1_t09d_lost_commit_observation"],
    "remaining-fixtures": ["remaining_fixtures::c1_t10_concurrent_callers",
        "remaining_fixtures::c1_t11_failed_fresh_schema_transaction"],
}.items():
    parent = base / group
    parent.mkdir()
    for i, test in enumerate(tests):
        root = parent / str(i)
        root.mkdir()
        run("-p", "devman-storage", "--lib", test, "--", "--exact",
            extra={"XDG_DATA_HOME": str(root)})
run("-p", "devman-desktop")
print(f"Isolated test data retained at {base}")
