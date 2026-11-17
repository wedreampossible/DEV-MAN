# DEV-MAN v0.1.0

Universal Development Manager.

## Foundation

Rust + Tauri 2 + Svelte 5 + TypeScript + Vite.

This is the limited Alpha 1A foundation. The desktop application implements a
local SQLite-backed project catalog with project creation, listing and
retrieval. Other module pages are interface previews.

### Development Tools (read-only)

The Development Tools page detects which of 17 programming tools are installed
on this computer (Git, GitHub CLI, Python, pip, Node.js, npm, pnpm, Rust, Cargo,
GCC, G++, CMake, Ninja, Java, Gradle, Codex CLI, Gemini CLI), shows each version,
and lets you select tools and profiles to preview an installation plan. The plan
lists what is installed, what is missing, prerequisites, administrator and
internet requirements, and unavailable items.

It is detection and preview only. **DEV-MAN cannot install anything**: there is
no installation engine, no sudo, no downloads, and no installation button.
Offline availability is not verified. Package names are Ubuntu conventions and
are not checked against a package index. Installation planning is supported on
Ubuntu/Debian-family systems only. Android SDK and offline-AI support are not
implemented.

Detection runs a fixed, read-only version query (with a 5-second limit and a
minimal environment) on tools found on `PATH` and in standard directories, and
only when the file is a regular executable owned by you or root and not writable
by others. It adds three read-only commands, granted to the local main webview
only, in `capabilities/main-devtools.json`; project commands are unchanged.
Detection logic is in `crates/devman-core/src/devtools.rs` and
`apps/desktop/src-tauri/src/devtools.rs`.

Database-free tests:
`cargo test --locked --offline -p devman-core` and
`cargo test --locked --offline -p devman-desktop devtools`.
To print this computer's real inventory:
`cargo test --locked --offline -p devman-desktop real_host_inventory_report -- --ignored --nocapture`.

The standalone `devman_core::tool_versions` module separately parses Rust and
Cargo semantic versions. It is not connected to the desktop interface.
Run its tests with `cargo test --locked --offline -p devman-core --test tool_versions`.

No provider connections, execution workers, device controls, or privileged capabilities are implemented.

## Toolchain

Rust/Cargo 1.93.1
Node.js 22.22.1
pnpm 10.33.4

Use the verified workstation toolchain.
Do not automatically install alternative toolchains.

## Application

apps/desktop/

## Authorization

FOUNDATION-BUILD-001

Formal M0 security acceptance remains pending.
