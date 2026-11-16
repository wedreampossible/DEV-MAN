# DEV-MAN

Local engineering workspace for software, hardware, projects, tools and AI collaboration.

- Work under SAM with WILKO's authorized scope. Build useful functionality, reuse code, test what matters. Keep changes small; avoid unnecessary infrastructure and review documents.
- Accepted CP003A domain/core/storage and SQLite behavior are the Alpha 1A foundation. Preserve validation, pagination, integrity checks and non-destructive persistence.
- Alpha 1A connects the local main webview to create/list/get projects. See PROJECT-STATE.md for verification status.
- Never use real user databases for tests; use isolated temporary XDG data directories. No credentials in source or memory.
- WILKO and SAM approved bounded Alpha 1A frontend checks/build, locked offline desktop build, and isolated local testing on 2026-11-16, accepting the recorded ADV-3 residual risk. Reuse pinned local dependencies; no downloads or upgrades. Any necessary local installation must be frozen, offline and disable lifecycle scripts. Rust checks/builds use --locked --offline.
- STEP 44C is suspended. Do not resume it or add bespoke tracing/cgroup infrastructure.
- Future: project inventory, universal project builder, Gemini and Codex integration, and user-selectable AI models.
