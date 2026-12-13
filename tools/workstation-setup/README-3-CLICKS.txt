DEV-MAN + DEV-OPS Workstation Setup (v1.3.3) — 3 Clicks, Zero Terminal
======================================================================
Official 4-Machine Fleet Profiles:
  - DEV-BRAIN  : ASUS RTX 5080 Kubuntu (x86_64, ~16 GB VRAM) — Primary Drive publisher, 12B-20B CUDA Ollama tier
  - DEV-NAS  : Intel NUC11PAHi5 Kubuntu (x86_64, Core i5-1135G7, Intel Iris Xe iGPU, 16 GB RAM) — Pull-Only Replica,
               skips NVIDIA CUDA cleanly & pre-wires Lumo Code + DEV-OPS to DEV-BRAIN :11434 RTX 5080 & DEV-NODE :18443
  - DEV-HEART  : ASUS RTX 3070 Ti Kubuntu (x86_64, 8 GB VRAM) — Pull-Only Replica, 7B-9B 8 GB CUDA Ollama tier
               + Tailscale private access to DEV-BRAIN :11434 RTX 5080 models & DEV-NODE :18443 8-radio stream
  - DEV-NODE : Raspberry Pi 5 (aarch64, 8 GB RAM, NVMe) — LAN/Off-Grid 8-radio workbench, Pull-Only Replica

Click 1 — DOWNLOAD
  Grab `devman-workstation-setup_1.3.3_all.deb` from your verified Google Drive
  `DEV-MAN/Builds/` backup (or synced `DEV-MAN Workstation/` folder) and check
  `devman-workstation-setup_1.3.3_all.deb.sha256`.

Click 2 — INSTALL (1 Polkit OK)
  Double-click `devman-workstation-setup_1.3.3_all.deb` in Dolphin/Discover
  and click Install. Enter your PC password once when prompted.
  This adds `DEV-MAN Workstation Setup` to your Desktop & Application Menu
  and automatically opens the graphical setup window.

Click 3 — START ONE-CLICK SETUP
  Click `Start One-Click Setup` in the window:
  - Auto-detects CPU architecture, NVIDIA VRAM via `nvidia-smi` OR Intel Iris Xe
    integrated graphics via PCIe/DRM (skipping CUDA requirements cleanly on
    integrated-GPU Kubuntu hosts like `DEV-NAS` while preserving the `DEV-HEART`
    RTX 3070 Ti 8 GB CUDA tier), and the largest ext4 drive.
  - Configures the system default browser (`google-chrome.desktop` on x86_64,
    `waterfox` on arm64) and sets Nextcloud auto-sync folder threshold to 10 GiB.
  - Installs verified `DEV-OPS-x86_64.AppImage`, clean `DEV-RESTORE` source, and
    local-only mode-`0700` `~/Phone-Backups` & `~/ESP32-Backups` `DO-NOT-SYNC`
    guards (zero device backups are ever synced), plus full DEV-OPS SDR/LoRa/MCU
    parity via `scripts/install-dev-ops-deps.sh`.
  - Wires private Tailscale endpoints dynamically (`DEV-NODE :18443` 8-radio
    stream, `DEV-BRAIN :11434` RTX 5080 models, and `DEV-NAS :18445` vault bridge)
    across `~/.config/dev-node/fleet-endpoints.env`, `DEV-OPS`, and `Lumo Code`.
  - Installs `~/.local/bin/agy-unattended`, verified `Lumo Code`, and registers
    `development-library`, `dev-man-workspace`, and `dev-node-telemetry` MCPs
    across `agy`, `lumo`, `codex`, and `copilot`.
  - Enforces Google Drive Pull-Only Replica Mode (`scope = drive.readonly`,
    `0` `devman-drive-backup.*` upload timers), verifies SHA-256 backups, restores
    SQLite catalogs (`0700`/`0600`), builds `Open DEV-MAN` (`--release`), and
    launches it on screen.
