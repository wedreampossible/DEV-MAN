# DEV-MAN project state

## Distribution roadmap

- [ ] Once DEV-MAN is stable, ship an all-in-one installer. A new user should be able to install the app and its required runtime, launch it, and create their first project from a blank Home. Each user supplies their own accounts and project data. Verify this on a clean machine before distributing the installer.

## DEV-MAN DEVELOPMENT PAUSED — NOVEMBER 19, 2026

**Completed:**
- Alpha 0.3D — GPU Discovery
- Project Genesis — Readiness Engine
- Alpha 0.4 — Inventory Integration
- Alpha 0.5 — Project Command Center
- Alpha 0.5.1 — Integration Corrections

**Acceptance:**
WILKO completed GUI testing and confirmed the application looks good.

**Reported automated verification:**
- 59 Rust core tests passed.
- 43 Rust desktop tests passed.
- Frontend checks and build passed.
- 22 catalog/security test groups passed.
- Git whitespace checks passed.

**Current implementation model:**
Google Gemini API — Gemini 3.5 Flash.

**Next milestone:**
**ALPHA 0.6 — PROJECT EXECUTION & WORKSHOP INTELLIGENCE**

**Planned capabilities:**
1. Equipment allocation across projects.
2. Quantity and resource conflict detection.
3. Reversible engineering changes.
4. Change-impact analysis.
5. Specialized Android ROM, Local AI, electronics, 3D printing and Podcast Studio workflows.
6. Improved project milestone tracking.

**Deferred pending separate authorization:**
- Expanded hardware discovery.
- New executable scanner allowlists.
- Rust readiness IPC exposure.
- Automated inventory imports.

---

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

Alpha 0.2 Project Builder (committed at HEAD `9210739`): a working Project Builder replaces the placeholder. Users browse and search starter templates (Android ROM/kernel, autonomous boats/rovers, local AI workstations, game development, 3D printing/electronics, custom software), view required hardware and software, create projects from templates, and track persistent task checklists. A persistent component inventory records hardware and software with manufacturer/model, quantity, capabilities, notes and verification status, including unknown/unidentified components. Requirements matching compares project needs against inventory and reports four outcomes: confirmed compatible, possibly compatible (verification required), missing, or known incompatible; compatibility is never auto-confirmed from similar names alone and manual verification is supported. Projects created from templates connect to the existing Projects module. Progress persists across restarts.

Alpha 0.3 System Intelligence (uncommitted on this branch): read-only OS, CPU, memory and storage discovery providers in `crates/devman-domain/src/system.rs` and `crates/devman-core/src/system/`, exposed through exactly one new Tauri IPC command `get_system_discovery`, granted only to the local main webview via `main-system.json`. The System Intelligence dashboard (`apps/desktop/src/SystemIntelligence.svelte`) runs discovery only when the user clicks Discover My System; nothing scans at startup or on navigation. Results are ephemeral: they are not persisted to SQLite or merged into Project Builder inventory, and they are lost when DEV-MAN closes. No root access, shell execution or network scanning is involved. The desktop IPC-surface security test pins the reviewed command set.

AI Collaboration (uncommitted, frontend-only): the former AI Engineering Council preview is renamed AI Collaboration in the sidebar, with the page heading "AI Collaboration Workspace" and a universal subtitle. Eight universal PLANNED capability cards (task planning, research, creation, review, security/privacy, models and providers, shared context, workflow automation) replace the personalized development-team cards; no AI provider or team identity is assigned to a fixed role. No backend, database or provider connections exist for this module.

Navigation (uncommitted, frontend-only): Development Tools ("SDKs, compilers and utilities") and Firmware & Source ("Upstream releases and tracking") are distinct entries again after an accidental duplicate label, and navigation icons are unique.

Alpha 0.3 automated verification: locked offline Rust checks and tests passed; the catalog runner passed (`ok: true`); `pnpm check` reported 0 errors/0 warnings; `pnpm build` succeeded; `git diff --check` was clean. A manual source audit found 21 changed files, no secrets, no machine-specific paths, no database files and no unexpected changes.

Not yet verified: interactive GUI acceptance of the final navigation changes (AI Collaboration Workspace heading, distinct Development Tools and Firmware & Source entries, System Intelligence discovery flow) has not been performed by the implementation agent; it remains WILKO's manual acceptance. Alpha 0.3 must not be treated as fully accepted until that confirmation.

Future: Alpha 1B descriptions/editing; deeper project inventory; Gemini and Codex integration; user-selectable AI models and provider connections. STEP 44C custom supervisor research remains suspended; R3, R4 and G1-FINAL remain unauthorized.

## Approved future product requirements

These are approved product directions, not implemented features or authorization to begin Alpha 1B:

- Public Knowledge Commons website and community engineering contributions.
- Firmware and source-code libraries, a hardware and component database, and shared engineering project templates.
- Contribution verification and revision history.
- GitHub integration, self-hosted synchronization servers, and live synchronization.
- Separation of private and public knowledge, with offline-first desktop operation.

## Checkpoint status

The initial checkpoint attempt exited 128 with `Author identity unknown`; no identity was invented or configured during that failed attempt. This was resolved: local checkpoint commit `aba9b230af51dd367ec9456041a41879f42653d1` on `alpha1a-projects` has parent `115d50e973c30b46297161591e832993d079d76b` and contains 32 files. The coordinator observed four generated schema JSON files still modified and unstaged in the original `alpha1a-projects` worktree after the commit; those changes are absent from this separate documentation worktree. No remote push was reported.

## Alpha 0.3D — GPU discovery (uncommitted; manual GUI verification pending)

- Implemented: read-only GPU provider (`crates/devman-core/src/system/gpu.rs`) reading `/sys/class/drm/cardN/device` (vendor/device IDs, PCI class, kernel driver from `uevent`, module version where exported). Connectors and render nodes are skipped; multiple GPUs are separate observations. No serials, PCI slots or subsystem IDs are collected.
- Integrated/dedicated type is never inferred from vendor alone; it is reported as Unknown.
- System Intelligence now runs five providers (OS, CPU, memory, storage, GPU) through the existing `get_system_discovery` command; a failed GPU provider does not discard other results. No new IPC command or permission.
- Dashboard: "GRAPHICS & GPU" section with one card per GPU; capabilities (CUDA, Vulkan, OpenGL, encoding, compute) are shown as "Not tested". Results remain temporary and click-initiated.
- Automated: devman-core, devman-desktop tests, desktop build, `pnpm check`/`pnpm build`, catalog runner and `git diff --check` passed.
- Limitations: driver versions unavailable for drivers that export none (e.g. i915); no capability validation; not visually accepted.
- Error handling: a provider failure is reported as a sanitized warning naming the provider (no raw errors or filesystem paths); successful results are preserved and one failure never aborts the scan. Failed GPU discovery is distinct from detecting zero GPUs.

## Project Genesis — Project Readiness & Capability Engine (uncommitted; manual GUI verification pending)

- Implemented: Pure Rust Capability & Readiness Engine (`crates/devman-core/src/readiness.rs`) evaluating project requirement rules against collected evidence.
  - Strict 6-state assessment: SUPPORTED_BY_EVIDENCE, POSSIBLY_SUPPORTED, NEEDS_VALIDATION, UNKNOWN, MISSING_OR_NOT_DETECTED, INCOMPATIBLE.
  - Alternatives, minimum numeric/version values, conflict detection, related capability hints (downgraded to possible, never confirmed).
  - Summary verdicts: ALL_ESSENTIALS_SUPPORTED_BY_EVIDENCE, GAPS_FOUND, NOT_VERIFIED (never a generic "Ready").
- Implemented: Flagship starter template "Podcast and streaming studio" (`podcast-streaming-studio`, version 1) in `crates/devman-core/src/builder/templates.rs`.
  - Comprehensive hardware and software requirements (computer, microphone, headphones, recording storage, audio interface, camera, recording software, media tools, hardware encoding).
  - 10 milestone tasks from format definition to final recording test.
  - Universal terminology, no personal references, no hardware compatibility claims without validation.
- Implemented: TypeScript readiness evaluator mirror (`apps/desktop/src/readiness.ts`) mapping template requirements to capability rules and extracting evidence from existing read-only IPC outputs (`get_system_discovery` and `scan_tools`).
- Implemented: User-facing "Project Readiness" dashboard (`apps/desktop/src/ProjectReadiness.svelte`) in desktop frontend, registered in `App.svelte`.
  - Workflow: Select Template -> Discover Capabilities -> Evaluate Requirements -> Identify Gaps -> Recommended Next Steps.
  - Read-only, user-initiated analysis; no auto-scan on open; no automatic persistence.
  - Optional read-only alignment with Builder project plans.
  - Scoped dark theme with teal accents; accessible and responsive.
- Security: No new Tauri permissions, no new dependencies, no DB migrations, no shell commands, no root, no automatic inventory writes.
- Verification: All devman-core (56 unit tests including 10 readiness tests), devman-desktop, and catalog tests passed; `pnpm check` and `pnpm build` clean; `git diff --check` clean.
- Manual GUI verification: PENDING WILKO acceptance.
## Alpha 0.4 — Complete Project Readiness Integration (uncommitted; manual GUI verification pending)

- Implemented: Component inventory integration in Project Readiness (`ProjectReadiness.svelte` & `readiness.ts`).
  - Active and verified inventory loaded via authorized read-only IPC `builder_list_inventory`.
  - Unidentified or retired components are never treated as verified available hardware.
  - Verified items contribute evidence with quantity thresholds matching project requirements.
- Implemented: Unified Requirement Matrix in Project Readiness:
  - Format: REQUIREMENT | DETECTED SYSTEM EVIDENCE | OWNED INVENTORY | ASSESSMENT | NEXT ACTION.
  - Clear separation between system hardware evidence, tool scan evidence, owned inventory, and authoritative manual Builder decisions.
- Implemented: Active Builder Project integration:
  - Allows selecting existing Builder project instances with tasks progress (`tasks_done` / `tasks_total`).
  - Interactive project checklist with real-time task toggling using validated `builder_set_task` IPC.
  - Optimistic concurrency and explicit-only database mutations preserved.
- Implemented: Podcast Studio Workflow:
  - Working evaluation of computer capabilities, storage, software, audio equipment (microphones, headphones, audio interfaces), and cameras.
  - Unknown equipment correctly flagged as UNKNOWN or NEEDS VALIDATION without hardcoded user hardware.
  - Beginner-friendly sections: WHAT I HAVE, WHAT I NEED, WHAT IS UNKNOWN, WHAT TO DO NEXT.
- Testing & Verification:
  - Rust core tests: 57 passed (including `inventory_evidence_and_quantity_rules`).
  - Rust desktop tests: 43 passed (2 ignored).
  - Desktop frontend: `pnpm check` and `pnpm build` passed without errors or warnings.
  - Catalog test suite: all 21 checks passed (`ok: true`).
  - `git diff --check`: clean.
- Manual GUI verification: PENDING WILKO acceptance.

## Alpha 0.5 — Project Command Center & Intelligent Action Plan Engine (uncommitted; manual GUI verification pending)

- Implemented: Project Command Center in `apps/desktop/src/ProjectReadiness.svelte` & `App.svelte`.
  - Upgraded module from passive readiness analysis into a guided preparation, validation, and execution center.
  - 6-step unified workflow: 1. Select Project & Instance -> 2. Discover Capabilities & Inventory -> 3. Readiness Verdict & Mission Overview -> 4. What I Have / Need / Unknown -> 5. Intelligent Action Plan -> 6. Guided Validation Checklist -> 7. Unified Requirement Matrix -> 8. Active Project Checklist.
- Implemented: Intelligent Action Plan Engine (`crates/devman-core/src/readiness.rs` & `apps/desktop/src/readiness.ts`).
  - Pure, deterministic action generation from requirement assessments and inventory status.
  - 7 standard action categories: READY_TO_CONTINUE, VERIFY, IDENTIFY, ACQUIRE, CONFIGURE, TEST, BLOCKED.
  - 4 priority tiers: CRITICAL (missing essential), HIGH (unverified essential), MEDIUM (optional/configuration), LOW (ready to continue).
  - Explicit action metadata: Action ID, requirement ID, title, plain-English explanation, category, priority, missing evidence, validation procedure, expected completion result, and linked Builder task key.
  - Spotlight feature for the most relevant next recommended action.
  - Interactive category filtering: All, Critical, High, Verify/Test, Acquire.
- Implemented: Guided Validation Workflow.
  - Interactive validation procedure checklists for hardware (microphones, cameras, GPUs, platform tools/ADB) and software (toolchain, OBS, media tools).
  - Clear breakdown: Requirement -> Current Automated Evidence -> Validation Procedure Steps -> Expected Result -> Current Status.
  - Zero command execution: clear instructions for manual functional verification without automated flashing, driver modifications, or command execution.
- Implemented: Equipment & Inventory Intelligence.
  - Distinct handling for Owned & Verified, Owned but Unverified, Possible Substitute, Unknown Component, Retired/Unavailable, and Not Found.
  - Guided identification checklists for unknown components.
  - Quantity shortfalls accurately highlighted; retired components strictly excluded.
- Implemented: Software Preparation Planner.
  - Evaluates system PATH and tool detection without package-manager downloads, installs, or environment modifications.
  - Recommendation-only guidance for developer toolchains, OBS Studio, and media utilities.
- Implemented: Podcast & Streaming Studio Reference Workflow.
  - Full end-to-end preparation across Computer, Audio, Video, and Production.
- Multi-project Reusability:
  - Universal engine architecture supporting Android ROM & Kernel, Autonomous Boat & Rover, Local AI Lab, 3D Printing & Electronics, Game Dev, and Custom Software.
- Security:
  - Zero new IPC commands, zero new Tauri permissions, zero new dependencies, zero database migrations.
  - Strictly read-only analysis and user-initiated explicit updates via existing authorized Builder task commands (`builder_set_task`).
- Verification:
  - Rust core tests: 59 passed (including `test_action_item_generation_deterministic` and `test_validation_procedures_for_standard_requirements`).
  - Rust desktop tests: 43 passed (2 ignored).
  - Desktop frontend: `pnpm check` (0 errors, 0 warnings) and `pnpm build` clean.
  - Catalog test runner: all 21 checks passed (`ok: true`).
  - `git diff --check`: clean.
- Manual GUI verification: PENDING WILKO acceptance.
