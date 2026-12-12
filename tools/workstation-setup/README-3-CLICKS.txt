DEV-MAN + DEV-OPS Workstation Setup (v1.3.0) — 3 Clicks, Zero Terminal
======================================================================
Official 3-Machine Fleet Profiles:
  - DEV-DAD  : ASUS RTX 5080 Kubuntu (x86_64, ~16 GB VRAM) — Primary Drive publisher, 12B-20B CUDA Ollama tier
  - DEV-SON  : ASUS RTX 3070 Ti Kubuntu (x86_64, 8 GB VRAM) — Pull-Only Replica, 7B-9B 8 GB CUDA Ollama tier
               + Tailscale private access to DEV-DAD :11434 RTX 5080 models & DEV-NODE :18443 8-radio stream
  - DEV-NODE : Raspberry Pi 5 (aarch64, 8 GB RAM, NVMe) — LAN/Off-Grid 8-radio workbench, Pull-Only Replica

Click 1 — DOWNLOAD
  Open your DEV-CLOUD Nextcloud portal (or synced `DEV-MAN Workstation/` folder)
  and download `devman-workstation-setup_1.3.0_all.deb`.

Click 2 — INSTALL (1 Polkit OK)
  Double-click `devman-workstation-setup_1.3.0_all.deb` in Dolphin/Discover
  and click Install. Enter your PC password once when prompted.
  This adds `DEV-MAN Workstation Setup` to your Desktop & Application Menu
  and automatically opens the graphical setup window.

Click 3 — START ONE-CLICK SETUP
  Click `Start One-Click Setup` in the window:
  - Auto-detects CPU architecture, GPU VRAM via `nvidia-smi` (preserving the
    DEV-SON RTX 3070 Ti 8 GB CUDA Ollama tier), and the largest ext4 drive.
  - Configures the system default browser (`google-chrome.desktop` on x86_64,
    `waterfox` on arm64) and sets Nextcloud auto-sync folder threshold to 10 GiB.
  - Installs verified `DEV-OPS-x86_64.AppImage` + trusted KDE desktop launcher
    and bootstraps full DEV-OPS SDR, ADS-B, LoRa, Packet, GPS & ESP32 MCU
    toolchain parity via `scripts/install-dev-ops-deps.sh` (`gqrx`, `cubicsdr`,
    `inspectrum`, `rtl-sdr`, `rtl-433`, `readsb`, `direwolf`, `esptool`,
    `meshtastic`, `arduino-cli` + `esp32:esp32`, `99-devops-rf-lab.rules`).
  - Wires private Tailscale endpoints dynamically (`DEV-NODE :18443` 8-radio
    stream & `DEV-DAD :11434` RTX 5080 models) in `~/.config/dev-node/fleet-endpoints.env`.
  - Installs `~/.local/bin/agy-unattended`, verified `Lumo Code`, and registers
    `development-library`, `dev-man-workspace`, and `dev-node-telemetry` MCPs
    across `agy`, `lumo`, `codex`, and `copilot`.
  - Enforces Google Drive Pull-Only Replica Mode (`scope = drive.readonly`,
    zero duplicate Drive snapshot timers), verifies SHA-256 backups, restores
    SQLite catalogs (`0700`/`0600`), builds `Open DEV-MAN` (with all 5 native
    `DEV-OPS` tabs embedded inside), and launches it on screen.
