# DEV-MAN v0.1.0

Universal Development Manager.

## Foundation

Rust + Tauri 2 + Svelte 5 + TypeScript + Vite.

The desktop application has a local SQLite-backed project catalog and a
read-only Development Tools dashboard. Other module pages are previews.

## Launch on Linux

From the repository root, build with the already-installed dependencies and
start the desktop application:

```sh
bash scripts/devman.sh
```

For a fast relaunch of the existing build, use `bash scripts/devman.sh run`.
After changing source, run the first command again. The script can also be
invoked from another directory using its absolute path. It does not install
dependencies or start a development server. A graphical session, Node.js,
pnpm, Rust/Cargo, the pinned `node_modules`, GTK 3 and WebKitGTK 4.1 development
files are required.

To create a per-user KDE application entry, first build once, then run:

```sh
python3 scripts/setup-desktop-launcher.py
```

The entry invokes the fast-relaunch script in this checkout, regardless of the
launcher's working directory. Keep this checkout in place; if it moves, remove
or update the old entry yourself before creating another. The setup refuses to
replace an existing entry and does not require root.

Projects normally live at `$XDG_DATA_HOME/devman/projects.sqlite3`, or
`~/.local/share/devman/projects.sqlite3` if `XDG_DATA_HOME` is unset. Launching
normally uses that location; tests use separate private data. If storage
cannot open safely, Projects displays the reason and does not create records.
Do not delete an existing catalog to resolve an error.

If the default data path has untrusted or group-writable ancestors, choose a
separate location with trusted ancestors, for example:

```sh
XDG_DATA_HOME="$HOME/.devman-alpha-data" bash scripts/devman.sh
```

This opens a **separate persistent catalog**; it does not migrate existing
projects. To use the same location from a new KDE entry, run
`python3 scripts/setup-desktop-launcher.py --data-home "$HOME/.devman-alpha-data"`.
The setup creates only the desktop entry, not the data directory.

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
implemented. npm global installation may require administrator access; the
preview does not inspect the user's npm prefix.

Detection runs a fixed, read-only version query (with a 5-second limit and a
minimal environment) on tools found on `PATH` and in standard directories, and
only when the file is a regular executable owned by you or root and not writable
by other users or groups. Tools in excluded locations are reported as not
detected, which does not prove they are absent. It adds three read-only
commands, granted to the local main webview only, in
`capabilities/main-devtools.json`; project commands are unchanged.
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

## Unified DEV-OPS Workspace & Hardware Lab (`tools/dev-ops/`)

DEV-MAN embeds the full 5-tab **DEV-OPS** wireless, SDR, 915 MHz LoRa Meshtastic, OpenWrt router, and RTX 5080 AI workbench natively inside `Open DEV-MAN` (`apps/desktop/src/RfLab.svelte` + `apps/desktop/src-tauri/src/rflab.rs`), alongside the unified source tree under `tools/dev-ops/`:

- `tools/dev-ops/backend/` — Passive Wi-Fi/BLE/Zigbee guardian, exclusive RTL-SDR Blog V4 arbiter, 915 MHz Meshtastic mux client, loopback HTTP/WebAudio/`rtl_tcp` bridge (`127.0.0.1:18443` / `:1234`), and standalone GTK3 GUI (`dev-ops`, `dev-ops-gui`).
- `tools/dev-ops/firmware/` — Clean ESP32-C5 dual-band/Zigbee scout, Heltec LoRa 32 V4 monitor, and LILYGO T-Dongle-S3 pocket HUD firmware sources + GPIO pinouts.
- `tools/dev-ops/packaging/` — Portable `DEV-OPS-x86_64.AppImage`, `DEV-OPS-aarch64.AppImage`, and `DEV-OPS-NetHunter.apk` builders (`scripts/build-dev-ops.sh`).
- `tools/dev-ops/mcp/telemetry_mcp.py` — Read-only stdio JSON-RPC MCP server (`dev-node-telemetry`).

### One-Command DEV-OPS Toolchain & Workstation Setup

To bootstrap all `DEV-OPS` SDR, ADS-B, Packet, GPS, udev (`99-devops-rf-lab.rules`), Python MCU (`esptool`, `meshtastic`, `mpremote`), and `arduino-cli` (`esp32:esp32`) dependencies on Kubuntu/Ubuntu (`x86_64`) or Raspberry Pi OS (`aarch64`):

```sh
bash scripts/install-dev-ops-deps.sh
bash scripts/build-dev-ops.sh
```

Or install the click-only graphical workstation kit `devman-workstation-setup_1.3.0_all.deb` (built with `bash tools/workstation-setup/build-deb.sh`).

## Development and verification

Use the existing pinned dependencies; do not install or download packages as
part of a normal build. From the repository root:

```sh
python3 tests/run_catalog_tests.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -p 'test_*.py'
node --test tests/plan-requirements.test.mjs
cd apps/desktop && COREPACK_ENABLE_NETWORK=0 npm_config_offline=true pnpm run check
```

The catalog runner executes locked offline domain, core, storage and desktop
tests with fresh isolated databases. It uses a private `target` beneath a
trusted `XDG_RUNTIME_DIR` when the worktree's ancestry is group-writable.
`python3 tests/run_catalog_tests.py --json` sends a concise machine-readable
summary to stdout and test output to stderr. See [tests/README.md](tests/README.md).

Keep milestones usable: implement a coherent feature, run relevant checks,
and report results and limitations concisely. Consult architecture, security,
or integration reviewers when their expertise is needed, especially for
privileged operations, downloads, untrusted execution, firmware, or permanent
data changes. Routine in-scope edits do not need repeated handoffs. Preserve
work in isolated branches and obtain explicit approval before committing,
pushing, merging, or releasing.

Copilot's supported app/CLI tools and GitHub pull-request reviews can carry
implementation and review handoffs; `gh pr view <number>` and
`gh pr checks <number>` provide read-only PR status. A Codex CLI is present on the
current workstation, while a standalone `copilot` executable was not on this
session's PATH. Availability and authentication must be checked by the user.
Use providers' documented interfaces rather than scraping sessions, sharing
credentials, or building a custom bridge. Reusable agent instructions are in
`AGENTS.md` and `.github/copilot-instructions.md`.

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

## Fleet names

DEV-BRAIN publishes the master backup and runs the primary GPU. DEV-HEART builds and tests on the paired workstation. The Fleet registry reads both current and legacy host keys in local overrides. Current fields take precedence and older evidence remains available until replaced. Keep network addresses, signing material and private device data in local configuration.
