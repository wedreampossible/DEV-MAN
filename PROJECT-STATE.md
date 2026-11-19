# DEV-MAN project state

Purpose: a local engineering workspace for software, hardware, projects, tools and AI collaboration. Product-first: build useful functionality, reuse code, test what matters, keep infrastructure and documentation small.

Foundation: accepted CP003A domain/core/storage and SQLite behavior. Preserve validation, cursor pagination, ownership locking, integrity checks, WAL/FULL synchronization and uncertainty handling. Database: $XDG_DATA_HOME/devman/projects.sqlite3, falling back to ~/.local/share/devman/projects.sqlite3. No destructive migrations; tests use fresh private directories under a trusted target (CP003A rejects writable /tmp ancestors).

Current Alpha: create/list/get commands use one mutex-owned catalog, Rust-generated IDs/timestamps and structured errors. Projects is the initial page with creation, persistent listing/pagination, details and loading/error/empty states. Development Tools provides read-only detection and installation-plan previews; the other module pages are previews.

Alpha recovery (2026-11-17): `bash scripts/devman.sh` builds offline and launches, while `bash scripts/devman.sh run` relaunches an existing build. `python3 scripts/setup-desktop-launcher.py` optionally creates a per-user launcher without replacing an existing entry. Storage initialization errors are explained in Projects and prevent creation; storage checks and the data format are unchanged. The catalog runner uses a private target under XDG_RUNTIME_DIR when worktree ancestry is unsafe, with no shared-directory chmod. Tool previews keep selection changes from overlapping an in-flight scan, describe unverified npm administrator requirements as uncertain, and make clear that untrusted locations can cause tools to be not detected.

On the current workstation `~/.local` is group-writable, so the default data path is rejected. `XDG_DATA_HOME="$HOME/.devman-alpha-data" bash scripts/devman.sh` opts into a separate persistent catalog; it does not migrate existing projects. The optional KDE setup accepts `--data-home` to use that same location.

Alpha recovery verification: the locked offline catalog runner passed all 20 test groups, including the storage fixtures and 31 desktop tests; launcher/fixture and plan-label tests passed. Svelte checks, the frontend build, and the desktop build passed. An isolated XWayland GUI test created and reopened a project, checked unsafe-storage errors, and exercised tool/profile previews and concurrent selection changes; the real-host scan found nine tools. pnpm and Codex were excluded because their directories are group-writable. `rustfmt` was unavailable.

Latest runtime correction (2026-11-16): WILKO confirmed the prior release opened correctly on Kubuntu, but Projects received a native forbidden error. Tauri 2.12.5 prepare_webview deliberately maps App("index.html") to the bare Linux URL tauri://localhost; its parsed path is empty. The earlier validator required / or /index.html. A regression reproduced that exact rejection before the fix. The corrected shared navigation/IPC document predicate accepts the empty root path too, while requiring scheme tauri, exact host localhost, no port/credentials, and only empty, / or /index.html paths. Both native caller labels must remain main; the window builder now shares that label constant. No diagnostic logging was necessary.

Security: project access remains create/list/get; existing read-only development-tool commands are also limited to the local main webview. No new IPC permissions were added in Alpha recovery. There are no window-wide grants, remote origins, wildcard permissions, shell plugins or arbitrary filesystem access. CSP remains restrictive and permits only local IPC connections. Inputs reject unknown fields; names are bounded to 512 raw bytes/128 normalized bytes, IDs to 32 lowercase hex digits, page sizes to 1–100. Raw IPC JSON allocation before command validation remains an acknowledged prototype limitation.

Authorization and ADV-3: WILKO/SAM authorized bounded local Alpha 1A checks/build/testing on 2026-11-16. Node 22.22.1, pnpm 10.33.4 and existing pinned dependencies are reused; no installation, downloads, upgrades or lockfile changes. deepmerge 4.3.1 remains affected per SAM's GHSA-gcqx-w48m-w2h4 / CVE-2026-93753 recheck, with no patch. The @sveltejs/vite-plugin-svelte 7.3.1 mergeConfigs pathway consumes trusted local default/Svelte/inline/derived build configuration, not external objects or project data. WILKO accepts the residual risk for this bounded build; the advisory is not cleared. Offline build settings remain enabled.

Verification after the caller fix: 35 tests passed (8 domain/core, 14 storage integration, 8 transaction/crash/concurrency/schema fixtures, 5 desktop adapter tests). Coverage includes actual parsed production root, canonical paths, sibling/other-window rejection, remote/lookalike origins, unexpected ports/credentials/documents, validation and isolated create/list/get/reopen. Child-entry fixtures run through their parents. The previously approved regression runner ran outside sandbox ownership remapping; accepted path checks were not relaxed. Frontend check passed with 0 errors/0 warnings; Vite production build passed (111 modules); cargo release build passed with --locked --offline (15.26s). git diff --check passed. Package manifest and both lockfiles match prior-session hashes.

Corrected executable: /home/box55/DEV-MAN/10_build/devman/target/release/devman-desktop. WILKO has confirmed successful Kubuntu launch, creation of ONEPLUS and DEV-MAN STUDIOS, catalog/details display and persistence after complete close/reopen. This is owner-supplied manual evidence, not independent Codex GUI verification. Owner records and the existing test database were not accessed or modified. Verification/checkpoint phase reran 35 tests, frontend check/build and the four-job locked offline release build successfully. See docs/ALPHA1A-VERIFICATION.md and docs/alpha1a/SHA256SUMS for results and checkpoint-era artifact/evidence hashes. The manifest's entries for PROJECT-STATE.md and the verification report describe the committed versions, not these edited working-tree copies. Generated gen/schemas JSON modifications were excluded from the checkpoint and observed unstaged in the original worktree, not in this separate documentation worktree.

Current commands and isolated test setup are documented in README.md and tests/README.md. Never reuse a personal database or another checkout's data for automated tests.

Future: Alpha 1B descriptions/editing; project inventory and universal project builder; Gemini and Codex integration; user-selectable AI models. STEP 44C custom supervisor research remains suspended; R3, R4 and G1-FINAL remain unauthorized.

## Approved future product requirements

These are approved product directions, not implemented features or authorization to begin Alpha 1B:

- Public Knowledge Commons website and community engineering contributions.
- Firmware and source-code libraries, a hardware and component database, and shared engineering project templates.
- Contribution verification and revision history.
- GitHub integration, self-hosted synchronization servers, and live synchronization.
- Separation of private and public knowledge, with offline-first desktop operation.

## Checkpoint status

The initial checkpoint attempt exited 128 with `Author identity unknown`; no identity was invented or configured during that failed attempt. This was resolved: local checkpoint commit `aba9b230af51dd367ec9456041a41879f42653d1` on `alpha1a-projects` has parent `115d50e973c30b46297161591e832993d079d76b` and contains 32 files. The coordinator observed four generated schema JSON files still modified and unstaged in the original `alpha1a-projects` worktree after the commit; those changes are absent from this separate documentation worktree. No remote push was reported.
