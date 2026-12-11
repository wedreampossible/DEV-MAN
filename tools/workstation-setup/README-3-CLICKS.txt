DEV-MAN Workstation Setup (v1.1.0) — 3 Clicks, Zero Terminal
============================================================
Official 3-Machine Fleet Profiles:
  - DEV-DAD  : ASUS RTX 5080 Kubuntu (x86_64, ~16 GB VRAM) — Primary Drive publisher, 12B-14B CUDA Ollama tier
  - DEV-SON  : ASUS RTX 3070 Ti Kubuntu (x86_64, 8 GB VRAM) — Pull-Only Replica, 7B-9B 8 GB CUDA Ollama tier
  - DEV-NODE : Raspberry Pi 5 (aarch64, 8 GB RAM, NVMe) — LAN/Off-Grid workbench, Pull-Only Replica

Click 1 — DOWNLOAD
  Open your DEV-CLOUD Nextcloud portal (or synced `DEV-MAN Workstation/` folder)
  and download `devman-workstation-setup_1.1.0_all.deb`.

Click 2 — INSTALL (1 Polkit OK)
  Double-click `devman-workstation-setup_1.1.0_all.deb` in Dolphin/Discover
  and click Install. Enter your PC password once when prompted.
  This adds `DEV-MAN Workstation Setup` to your Desktop & Application Menu
  and automatically opens the graphical setup window.

Click 3 — START ONE-CLICK SETUP
  Click `Start One-Click Setup` in the window:
  - Auto-detects CPU architecture, GPU VRAM via `nvidia-smi` (selecting the
    DEV-DAD 16 GB, DEV-SON RTX 3070 Ti 8 GB, or DEV-NODE arm64 Ollama profile),
    and the largest ext4 drive.
  - Configures the system default browser (`google-chrome.desktop` on x86_64,
    `waterfox` on arm64) and sets Nextcloud auto-sync folder threshold to 10 GiB.
  - Installs missing workstation tools (git, gh, rclone, tailscale, nextcloud-desktop,
    Node/pnpm, Rust/Tauri libs) in one graphical OK prompt if needed.
  - Installs `~/.local/bin/agy-unattended` + badged `Antigravity CLI (DEV-MAN)`
    shortcut, and installs official Ed25519 + SHA-256 verified `Lumo Code 0.6.4`
    (`https://lumo.protondownload.com/code/latest/install.sh`) + `~/.lumo/mcp.json`
    + VRAM-tuned `~/.lumo/providers.json` + badged `Lumo Code (DEV-MAN)` shortcut.
  - Opens browser Login tabs ONLY for accounts not yet signed in (GitHub, Nextcloud,
    Tailscale, and Google Drive strictly in safe Pull-Only Replica Mode:
    `scope = drive.readonly`, zero duplicate Drive snapshot timers).
  - Pulls `gdrive:DEV-MAN`, verifies every SHA-256 manifest, maps project paths
    dynamically to `$HOME`, restores SQLite databases safely (`0700`/`0600`),
    registers `development-library` + `dev-man-workspace` MCPs, builds `Open DEV-MAN`,
    and launches it on screen.
