# DEV-MAN

Local engineering workspace for software, hardware, projects, tools and AI collaboration.

- Work under SAM within WILKO's authorized scope. Deliver usable increments, reuse code, run relevant checks, and report concisely. Do not repeatedly seek approval for ordinary non-destructive edits already in scope.
- Accepted CP003A domain/core/storage and SQLite behavior are the Alpha 1A foundation. Preserve validation, pagination, integrity checks and non-destructive persistence.
- Projects supports local create/list/get; Development Tools offers read-only detection and installation-plan previews. Other modules are previews. See PROJECT-STATE.md for verification status.
- Launch with `bash scripts/devman.sh`; fast relaunch with `bash scripts/devman.sh run`. Run the catalog suite with `python3 tests/run_catalog_tests.py` (`--json` for a machine-readable summary), frontend checks from `apps/desktop`, and Rust with `--locked --offline`.
- Never use real user databases for tests. Use fresh private XDG directories under a trusted `target`; the catalog runner can create one under a private `XDG_RUNTIME_DIR` when worktree ancestry is unsafe. No credentials in source or memory.
- Work on isolated feature branches; do not commit, push, merge, or release without explicit authorization. Never rewrite accepted history.
- Preserve existing local-main-webview restrictions and read-only tool previews. No new IPC grants, remote origins, arbitrary filesystem access, shell/network plugins, or installation execution without separate approval.
- Apply risk-based review: involve architecture, security, and integration reviewers when their expertise is needed, especially for privileged operations, downloads, untrusted execution, firmware, or permanent data changes.
- WILKO and SAM approved bounded Alpha 1A frontend checks/build, locked offline desktop build, and isolated local testing on 2026-11-16, accepting the recorded ADV-3 residual risk. Reuse pinned local dependencies; no downloads or upgrades. Any necessary local installation must be frozen, offline and disable lifecycle scripts. Rust checks/builds use --locked --offline.
- STEP 44C is suspended. Do not resume it or add bespoke tracing/cgroup infrastructure.
- Future: project inventory, universal project builder, Gemini and Codex integration, and user-selectable AI models.

## Multi-agent coordination & repository synchronization

- **Muse** is the primary local coding agent, coordinating with **Google Antigravity** and **GitHub Copilot CLI** within WILKO's authorized scope.
- This is a **Public** repository under `@wedreampossible` using its HTTPS GitHub remote with authentication managed by `gh`. Maintain strict zero-secret, zero-credential hygiene (never commit tokens, keys, `.env` files, SQLite databases, or local credentials).
- Preserve this checkout's branch workflow: work on `devman/interactive-desktop`; do not replace it with `main` or another repository's default branch.
- Muse (`muse-bin-1.4.28-R10562.1`) runs alongside `devman-drive-backup.service` with `rclone` against Google Drive from `~/DEV-MAN`. Do not create transient temporary files inside tracked directories, and do not run overlapping Git index operations while an `rclone` copy or check cycle is active.
