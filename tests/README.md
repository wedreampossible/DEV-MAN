# Tests

Run `python3 tests/run_catalog_tests.py` from the repository root with the existing toolchain. It runs locked offline Rust tests with fresh private fixture directories under target, never the owner database. CP003A rejects writable /tmp ancestors. The previously approved runner executes outside sandbox UID remapping when needed.

The documented Alpha 1A suite has 35 parent tests; helper child tests run through their parents. See [verification evidence](../docs/ALPHA1A-VERIFICATION.md) for exact commands, coverage and limits.
