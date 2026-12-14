# Tests

Run `python3 tests/run_catalog_tests.py` from the repository root with the
existing toolchain. It runs locked offline domain, core, storage and desktop
tests with fresh private XDG data directories under `target`, never the owner
database. If the worktree's ancestry is group-writable, it creates an isolated
`target` under a verified private `XDG_RUNTIME_DIR`; it never chmods shared
directories. If neither location is safe, it fails with an explanation.

Use `--json` for a single JSON summary on stdout (test output goes to stderr).
The runner includes the separate-process, crash, concurrency, and unsafe-path
fixtures, plus frontend unit tests.

For the Rust workspace alone, run `cargo test --locked --offline --workspace`
as a non-root user. Leave the runner's `DMN_*` fixture variables unset. Storage
tests launch isolated children with fresh private XDG roots under a trusted
`target`, using the same private runtime fallback when needed. All nine
unsafe-path cases run in separate children. Never point a test at a user
database or relax permissions on a shared directory to make a fixture pass.

Run launcher and fixture-selection checks with
`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'`.
The historical Alpha 1A evidence is in
[verification evidence](../docs/ALPHA1A-VERIFICATION.md).
Check plan requirement labels with `node --test tests/plan-requirements.test.mjs`
using the pinned Node and installed TypeScript package.
