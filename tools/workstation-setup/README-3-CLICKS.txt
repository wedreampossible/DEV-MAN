DEV-MAN Workstation Setup (v1.2.0) — 3 Clicks, Zero Terminal
============================================================
Official 3-Machine Fleet Profiles:
  - DEV-DAD  : ASUS RTX 5080 Kubuntu (x86_64, ~16 GB VRAM) — Primary Drive publisher, 12B-20B CUDA Ollama tier
  - DEV-SON  : ASUS RTX 3070 Ti Kubuntu (x86_64, 8 GB VRAM) — Pull-Only Replica, 7B-9B 8 GB CUDA Ollama tier
               + Tailscale private access to DEV-DAD :11434 RTX 5080 models & DEV-NODE :18443 8-radio stream
  - DEV-NODE : Raspberry Pi 5 (aarch64, 8 GB RAM, NVMe) — LAN/Off-Grid 8-radio workbench, Pull-Only Replica

Click 1 — DOWNLOAD
  Open your DEV-CLOUD Nextcloud portal (or synced `DEV-MAN Workstation/` folder)
  and download `devman-workstation-setup_1.2.0_all.deb`.

Click 2 — INSTALL (1 Polkit OK)
  Double-click `devman-workstation-setup_1.2.0_all.deb` in Dolphin/Discover
  and click Install. Enter your PC password once when prompted.
  This adds `DEV-MAN Workstation Setup` to your Desktop & Application Menu
  and automatically opens the graphical setup window.

Click 3 — START ONE-CLICK SETUP
  Click `Start One-Click Setup` in the window:
  - Auto-detects CPU architecture, GPU VRAM via `nvidia-smi` (preserving the
    DEV-SON RTX 3070 Ti 8 GB CUDA Ollama tier), and the largest ext4 drive.
  - Configures the system default browser (`google-chrome.desktop` on x86_64,
    `waterfox` on arm64) and sets Nextcloud auto-sync folder threshold to 10 GiB.
  - Installs missing workstation tools (git, gh, rclone, tailscale, nextcloud-desktop,
    Node/pnpm, Rust/Tauri libs) in one graphical OK prompt if needed.
  - Installs verified `DEV-NODE-Field-Ops-x86_64.AppImage` + trusted KDE desktop
    launcher from synced `DEV-CLOUD` (`DEV-MAN Workstation/Field-Ops-v2.0/`),
    wiring private Tailscale endpoints dynamically (`DEV-NODE :18443` 8-radio
    stream & `DEV-DAD :11434` RTX 5080 models) in `~/.config/dev-node/fleet-endpoints.env`.
  - Installs `~/.local/bin/agy-unattended` + badged `Antigravity CLI (DEV-MAN)`
    shortcut, and installs official Ed25519 + SHA-256 verified `Lumo Code`
    + VRAM-tuned `~/.lumo/providers.json` (plus optional `dev-dad-rtx5080`
    tailnet provider on `DEV-SON`) + badged `Lumo Code (DEV-MAN)` shortcut.
  - Registers `development-library`, `dev-man-workspace`, and `dev-node-telemetry`
    MCP servers across `agy`, `lumo`, `codex`, and `copilot`.
  - Enforces Google Drive Pull-Only Replica Mode (`scope = drive.readonly`,
    zero duplicate Drive snapshot timers), verifies SHA-256 backups, restores
    SQLite catalogs (`0700`/`0600`), builds `Open DEV-MAN` (with the new
    `DEV-NODE & RF Lab` workspace), and launches it on screen.
