export type EvidenceStatus = 'DONE' | 'IN PROGRESS' | 'PENDING' | 'UNCONFIRMED' | 'ON HOLD';

export interface FleetHostProfile {
  id: string;
  name: string;
  hardware: string;
  os: string;
  role: string;
  syncRule: string;
  defaultStatus: EvidenceStatus;
}

export interface FleetToolEntry {
  id: string;
  name: string;
  category: string;
  summary: string;
  safetyNote: string;
  defaultStatus: EvidenceStatus;
  detectKey?: string;
  launchKey?: string;
  launchLabel?: string;
  folderKey?: string;
  folderLabel?: string;
  details?: string[];
}

export interface CliPromptTemplate {
  id: string;
  number: number;
  title: string;
  person: string;
  device: string;
  app: string;
  folder: string;
  pasteTarget: string;
  body: string;
}

export const FLEET_HOSTS: FleetHostProfile[] = [
  {
    id: 'dev-brain',
    name: 'DEV-BRAIN',
    hardware: 'ASUS ROG Strix G16 G615LW · Intel Core Ultra 9 275HX · 62 GiB RAM · RTX 5080 Mobile (16 GB VRAM)',
    os: 'Kubuntu 26.04.1 LTS (x86_64, KDE Plasma Wayland)',
    role: 'Primary studio workstation, DEV-CLOUD host, local RTX 5080 Ollama host (5 models, 127.0.0.1:11434 + tailnet-only), Muse + Antigravity Desktop/CLI + Lumo + Copilot + Codex workbench, and full DEV-OPS / ESP32 / Android workbench. Machine disk and mount details stay in local overrides.',
    syncRule: 'Sole Google Drive snapshot publisher (devman-drive-backup.timer). Never syncs ~/ESP32-Backups (0700), phone backups, keys, or tokens.',
    defaultStatus: 'DONE',
  },
  {
    id: 'dev-nas',
    name: 'DEV-NAS',
    hardware: 'Intel NUC11PAHi5 · 11th Gen Core i5-1135G7 · Intel Iris Xe Graphics · 16 GB DDR4 RAM · 256 GB PCIe NVMe SSD + 1 TB SATA-III SSD (/srv/dev-nas) · 2.5GbE',
    os: 'Kubuntu 26.04.1 LTS (x86_64, KDE Plasma Wayland · Always-On Performance Mode)',
    role: 'Always-on 24/7 NVMe-Buffered Media & Download Center, Pull-Only Google Drive replica, 1 TB /srv/dev-nas vault (Photos, Videos (Recorded), Movies, Shows, Downloads), 256 GB NVMe Turbo Buffer -> 1 TB SSD sequential offloader, 16 GB RAM zram lz4 + 4 GiB tmpfs HLS transcode disk, 2.5GbE (EEE=off, TCP BBR) SMB3/NFSv4.2/SFTP/FileBrowser/WebDAV shares (:8088), Jellyfin QuickSync streamer (:8096), MiniDLNA (:8200), Aria2/AriaNg + qBittorrent (:6800/:6880/:8085), Nextcloud Hub (:8444), automated daily & pre-reboot apt upgrade + live Reboot Needed alerts, and :18445 v2.0 control bridge.',
    syncRule: 'Pull-Only Drive replica (scope = drive.readonly, 0 devman-drive-backup.* upload timers). Vault drives are never formatted or repartitioned; endpoints and secrets live strictly in local 0600 config files.',
    defaultStatus: 'DONE',
  },
  {
    id: 'dev-node',
    name: 'DEV-NODE',
    hardware: 'Raspberry Pi 5 (8 GB RAM, 512 GB NVMe, 2712 EEPROM) + 8 USB RF/SDR/LoRa/ESP32 radios + Dual-HDMI 0,0 1080p60 AURGA KVM Mirror',
    os: 'Debian 13 trixie (aarch64, Wayland labwc)',
    role: 'Portable 8-radio RF workbench, live :18443 sensor/WebAudio stream + rtl_tcp :1234 IQ server, Self-Hosted AURGA Private Cloud (:18480 LAN / :8448 5G-LTE Tailscale Serve), DEV-ROUTER Self-Update & Release Hub (:18488 LAN / :8488 5G-LTE), :36459 LTE KVM stream relay + authenticated WayVNC/Browser KVM fallback, and 24/7 Home Guardian.',
    syncRule: 'Pull-Only Drive replica (scope = drive.readonly, 0 devman-drive-backup.* units). Private Cloud SQLite DB (0700) and factory MCU dumps stay strictly local.',
    defaultStatus: 'DONE',
  },
  {
    id: 'dev-heart',
    name: 'DEV-HEART',
    hardware: 'ASUS ROG Zephyrus M16 GU603ZW · Intel Core i9-12900H (20 threads) · 39 GiB RAM · RTX 3070 Ti (8 GB VRAM)',
    os: 'Kubuntu 26.04.1 LTS (x86_64, KDE Plasma 6.6.7 Wayland)',
    role: 'Enrolled secondary AI & Android build workstation on 2.5G Switch + 40G Thunderbolt 4 USB-C fabric to DEV-BRAIN, local RTX 3070 Ti Ollama (:11436 peer bridge, qwen2.5-coder:7b), signed-in AURGA Viewer Private Cloud KVM client, and dual-phone ADB build station.',
    syncRule: 'Pull-Only Drive replica (scope = drive.readonly, 0 duplicate Drive snapshot timers). Protects Little Guy projects and local 0600/0700 private vaults.',
    defaultStatus: 'DONE',
  },
  {
    id: 'oneplus-7-pro',
    name: 'OnePlus 7 Pro NetHunter',
    hardware: 'OnePlus 7 Pro (GM1911 / guacamole · Android 16 · physical A/B slot B)',
    os: 'Kali NetHunter + Tailscale VPN + Nextcloud + DEV-APP v2.5.2 + DEV-NET Mobile v0.3.2 + AURGA Viewer v2.3.1.45',
    role: 'Mobile USB-C OTG & Tailscale companion running DEV-APP v2.5.2 (DEV-NAS NVMe Turbo Buffer downloader + live Reboot Needed telemetry + AURGA Anywhere KVM + DEV-ROUTER SHA-256 self-updater), DEV-NET Mobile v0.3.2, AURGA Viewer, and full companion app parity with OnePlus 15. Advanced custom-kernel checks are safely held on standby.',
    syncRule: 'Phone data, EFS/partition dumps, and NetHunter chroot backups stay strictly local and NEVER sync to cloud or Git. Custom-kernel probes ON HOLD; Play Integrity spoofing permanently excluded.',
    defaultStatus: 'IN PROGRESS',
  },
  {
    id: 'oneplus-15',
    name: 'OnePlus 15 (LTE + Tailscale Fleet Companion)',
    hardware: 'OnePlus 15 (CPH2749 / OP611FL1 · Android 16 · Kernel 6.12 GKI · Active Slot A)',
    os: 'Android 16 + official Tailscale VPN + Nextcloud + DEV-APP v2.5.2 + DEV-NET Mobile v0.3.2 + AURGA Viewer v2.3.1.45',
    role: 'Verified cellular 5G/LTE + Tailscale and DEV-ROUTER-5ghz Wi-Fi flagship phone proven end-to-end (0 Wi-Fi / 0 adb reverse over 5G/LTE) against DEV-NAS :18445 NVMe Turbo Buffer & Nextcloud Hub, Self-Hosted AURGA Private Cloud (:8448), AURGA Anywhere KVM Stream Relay (:36459), DEV-ROUTER SHA-256 Self-Update Hub (:8488), DEV-NODE :18443, and DEV-BRAIN RTX 5080 :11434.',
    syncRule: 'Read-only preflight metadata and phone backups stay strictly local in ~/.config/devman/ (0600) and ~/Phone-Backups (0700, DO-NOT-SYNC) and NEVER sync to Git, Drive, or DEV-CLOUD. Play Integrity spoofing permanently excluded.',
    defaultStatus: 'DONE',
  },
];

export const FLEET_TOOLS: FleetToolEntry[] = [
  {
    id: 'aurga-kvm-update-hub',
    name: 'AURGA Anywhere KVM & DEV-ROUTER Self-Update Hub',
    category: 'Self-Hosted KVM & OTA Hub',
    summary: 'Universal Plug-Anywhere AURGA KVM locator + Self-Hosted AURGA Private Cloud (aurgatech/webserver native ARM64 on DEV-NODE :18480 LAN / :8448 5G-LTE Tailscale Serve), multi-port LAN/LTE stream relay (:36459), AURGA Hardware Lab (devman-aurga-lab), and 1-tap OTA self-updates inside DEV-APP v2.5.2 & DEV-NET Mobile v0.3.2.',
    safetyNote: 'Strictly private LAN + tailnet-only HTTPS (0 public Tailscale Funnel, 0 external SMTP/cloud dependency). Local SQLite database (0700) and 0600 login cards never sync to Git or Drive.',
    defaultStatus: 'DONE',
    detectKey: 'aurga_viewer',
    launchKey: 'aurga_viewer',
    launchLabel: 'Control via AURGA Viewer',
    folderKey: 'aurga_hardware_lab',
    folderLabel: 'Open AURGA Hardware Lab',
    details: [
      'Universal Plug-Anywhere Locator (/api/aurga/status.json): auto-detects which host QiSi-AUGRA + USB 5153:0168 is plugged into, routes PipeWire 48 kHz HDMI stereo audio (100%), and relays :36459 across Ethernet, Wi-Fi, and 5G/LTE',
      'DEV-ROUTER Self-Update Hub (:18488 LAN / :8488 5G-LTE): cryptographic SHA-256 manifest & multi-path OTA delivery for DEV-APP.apk (v2.5.2), DEV-NET-Mobile.apk (v0.3.2), AURGA-Viewer-Android.apk (v2.3.1.45), DEV-MAN.bundle, and DEV-NET.bundle',
      'Live Touch Browser Remote KVM (/kvm?touch=1) + Dual-HDMI 0,0 1080p60 Mirror on DEV-NODE',
    ],
  },
  {
    id: 'dev-nas-hub',
    name: 'DEV-NAS 24/7 NVMe-Buffered Media & Download Center',
    category: 'Fleet NAS & Media Tunnel',
    summary: 'Always-on 2.5GbE /srv/dev-nas 1 TB SSD media & download vault (Photos, Videos (Recorded), Movies, Shows, Downloads) accelerated by a 256 GB PCIe NVMe Turbo Download Buffer -> 1 TB SATA-III SSD sequential offloader, 16 GB RAM zram lz4 + 4 GiB tmpfs HLS transcode disk, Jellyfin QuickSync (:8096), Nextcloud Hub (:8444), Aria2/AriaNg (:6880), qBittorrent (:8085), FileBrowser (:8088), automated daily/pre-reboot apt upgrades, and :18445 v2.0 bridge.',
    safetyNote: 'Non-destructive storage vault with 35 GiB NVMe free-space safety valve; Tailscale serve is tailnet-only by default (0 public Funnel); credentials and personal IPs stay strictly in local 0600 files.',
    defaultStatus: 'DONE',
    detectKey: 'dev_nas_bridge',
    launchKey: 'dev_nas_hub',
    launchLabel: 'Open DEV-NAS Hub',
    folderKey: 'dev_nas_shared_folders',
    folderLabel: 'Open 2.5G Shared Folders',
    details: [
      'Always-On Performance & Auto-Upgrade: CPU performance governor, SATA max_performance (<5 ms wake), 2.5GbE EEE=off + 4096 rings + TCP BBR, daily + pre-reboot apt upgrade timers, and live Reboot Needed alerts',
      '256 GB NVMe Turbo Buffer -> 1 TB SSD Offloader: Aria2 (512 MiB RAM cache, 16-split falloc) + qBittorrent stage active writes on PCIe NVMe, then fallocate-stream sequentially to /srv/dev-nas/{Photos, Videos (Recorded), Movies, Shows, Downloads} with automatic 35 GiB NVMe safety valve',
      '16 GB RAM & Iris Xe Media Stack: zram lz4 (50% RAM @ prio 100), vfs_cache_pressure=40, 4 GiB /mnt/ram-transcodes tmpfs for zero-wear Jellyfin VA-API HLS transcoding (:8096) + MiniDLNA (:8200)',
      '2.5GbE Multi-Protocol Sharing & LTE Tunnels: SMB3 multi-channel ([Photos], [Videos (Recorded)], [Movies], [Shows], [Downloads], [DEV-MAN-Builds], [Fleet-Shared]), NFSv4.2, SFTP, FileBrowser/WebDAV (:8088), Nextcloud Hub (:8444), and 5 tailnet-only Tailscale Serve HTTPS tunnels',
    ],
  },
  {
    id: 'esp32-backup-recovery',
    name: 'ESP32 Backup & Recovery (esp32br)',
    category: 'Microcontroller Safety',
    summary: 'PySide6 GUI + CLI + portable x86_64 AppImage for verified full-flash ESP32 / ESP32-S3 / ESP32-C5 backups and recovery with SHA-256 verification.',
    safetyNote: 'Device backups live exclusively in ~/ESP32-Backups (mode 0700, DO-NOT-SYNC guard) and NEVER sync to Git, DEV-CLOUD, or Google Drive.',
    defaultStatus: 'DONE',
    detectKey: 'esp32_backup_recovery',
    launchKey: 'esp32_backup_recovery',
    launchLabel: 'Launch App',
    folderKey: 'esp32_portable_folder',
    folderLabel: 'Open Portable Folder',
    details: [
      'DONE on DEV-BRAIN: 68 tests passing; first real CYD "LITTLE GUY" verified full backup stored only in ~/ESP32-Backups (0700, DO-NOT-SYNC)',
      'DONE: native ARM64 install on DEV-NODE (esp32br 1.0.0, esptool 5.7.0, 68/68 tests, local ~/ESP32-Backups 0700). PENDING: first ESP32-S3 / ESP32-C5 board backups',
      'Clean source archive only (no device .bin dumps) may be staged in the private Google Drive backup',
    ],
  },
  {
    id: 'esp32-devcloud-sync',
    name: 'ESP32-to-DEV-CLOUD Sync',
    category: 'Paused / Parked',
    summary: 'PENDING / BLOCKED-BY-ON-HOLD: ESP32 Backup & Recovery portable/source sync into DEV-CLOUD Nextcloud is not DONE because collaborator (Guy) setup is paused by the owner. The local portable folder on DEV-BRAIN stays intact; only the clean source archive belongs in the private Google Drive backup.',
    safetyNote: 'ON HOLD - do not advance Guy setup, do not touch ~/DEV-CLOUD local doc edits, and never place device flash dumps in DEV-CLOUD, Git, or Drive project folders.',
    defaultStatus: 'ON HOLD',
  },
  {
    id: 'ventoy',
    name: 'Ventoy - ISO to USB',
    category: 'Bootable USB Media',
    summary: 'Multi-boot USB creator: install Ventoy once to a chosen stick, then copy Linux/recovery ISOs straight onto it. First USB stick setup remains PENDING owner stick selection.',
    safetyNote: 'Never format or partition any USB drive until the owner explicitly identifies the exact target stick by model and size.',
    defaultStatus: 'DONE',
    detectKey: 'ventoy',
    launchKey: 'ventoy',
    launchLabel: 'Launch Ventoy',
  },
  {
    id: 'etcher',
    name: 'Etcher - Burn ISO to USB',
    category: 'Bootable USB Media',
    summary: 'Single-image verified writer for burning one OS or recovery image onto a removable USB stick or microSD card.',
    safetyNote: 'Read-only until the owner selects a removable target disk inside the GUI.',
    defaultStatus: 'DONE',
    detectKey: 'etcher',
    launchKey: 'etcher',
    launchLabel: 'Launch Etcher',
  },
  {
    id: 'woeusb',
    name: 'WoeUSB - Windows USB Maker',
    category: 'Bootable USB Media',
    summary: 'Creates bootable Windows installer USB media from official Windows ISOs using WoeUSB-ng + 7zip.',
    safetyNote: 'Requires explicit target USB selection by the owner before writing.',
    defaultStatus: 'DONE',
    detectKey: 'woeusb',
    launchKey: 'woeusb',
    launchLabel: 'Launch WoeUSB',
  },
  {
    id: 'dev-ops',
    name: 'DEV-APP v2.5.2 & DEV-OPS Workbench',
    category: 'RF / SDR / LoRa / KVM Lab',
    summary: 'Unified RF/SDR/LoRa/Guardian/DEV-NAS/AURGA-Anywhere-KVM workbench embedded in Open DEV-MAN (--release), standalone x86_64 + aarch64 AppImages, :18443/ui Web Command, and Android DEV-APP v2.5.2 APK with 1-tap DEV-NAS NVMe Turbo Buffer URL/Magnet queuing, live Reboot Needed alerts, AURGA Plug-Anywhere status, Touch Browser KVM, and 1-tap DEV-ROUTER SHA-256 self-updates across Ethernet, Wi-Fi, and 5G/LTE.',
    safetyNote: 'Strictly passive receive-only Wi-Fi/BLE/SDR monitoring + standard US 915 MHz Meshtastic LoRa; tailnet-only :18443/:11434/:8448/:8488 (0 public Funnel). OnePlus 7 Pro custom-kernel probes held on standby.',
    defaultStatus: 'DONE',
    detectKey: 'dev_ops',
    launchKey: 'dev_ops',
    launchLabel: 'Launch DEV-OPS',
    folderKey: 'dev_ops_web',
    folderLabel: 'Open :18443/ui',
  },
  {
    id: 'android-prep',
    name: 'Android Studio & Phone Recovery Prep',
    category: 'Mobile & NetHunter',
    summary: 'Local Android SDK (platform-tools + cmdline-tools), Android Studio IDE, scrcpy, payload-dumper-go, OpenJDK 21, and Google/OnePlus/Oppo udev rules (18d1, 2a70, 22d9).',
    safetyNote: 'Zero unsolicited flashing or sideloading; all phone operations require explicit owner confirmation.',
    defaultStatus: 'DONE',
    detectKey: 'android_studio',
    launchKey: 'android_studio',
    launchLabel: 'Launch Android Studio',
  },
  {
    id: 'oneplus-nethunter',
    name: 'OnePlus 7 Pro Kali NetHunter',
    category: 'Mobile & NetHunter',
    summary: 'GM1911 (guacamole) running OpenELA NetHunter kernel, Magisk, repaired Kali ARM64 chroot, and pure-Tailscale DEV-OPS streaming. Final local sweep completed 2026-12-12 with an exact DONE/BLOCKED split (see details); overall stays IN PROGRESS only for kernel/external-hardware limits.',
    safetyNote: 'Play Integrity spoofing (PIF, keybox, TrickyStore, denylist/root-hiding) is permanently excluded. Localhost-only tests; no flashing or package removal in the sweep.',
    defaultStatus: 'IN PROGRESS',
    details: [
      'DONE: Metasploit 6.5.12-dev launches (Bootsnap ignores the LLVM symlink-loop tree), searchsploit, localhost dirb/nmap/ncat/Impacket/tshark/aircrack-ng/sox probes, SSH + Apache start/verify/stop, KeX XFCE desktop over localhost VNC (server stopped after test), 39/39 NetHunter Store apps + Termux add-ons, DEV-OPS 8/8 over pure Tailscale with 0 crashes',
      'BLOCKED by kernel: PostgreSQL cannot start (CONFIG_SYSVIPC is not set, shmget Function not implemented) - Metasploit runs without its database service',
      'BLOCKED by internal hardware: wlan0 monitor mode (driver returns EOPNOTSUPP and creates managed/EN10MB only, no radiotap) and Kali-side Bluetooth HCI (Android Bluetooth is ON but no HCI controller is exposed to the chroot) - use a supported external USB OTG adapter; kernel drivers + firmware for ATH9K-HTC, RT2800USB, MT7601U, RTL8187 and RTL8XXXU are present',
      'USB HID: kernel/configfs support compiled in and mass-storage/RNDIS functions present, but no hid gadget is enabled by default - enabling it in NetHunter USB Arsenal remains an owner action (not tested with keystrokes)',
    ],
  },
  {
    id: 'dev-restore',
    name: 'DEV-RESTORE (~/DEV-RESTORE)',
    category: 'Phone Backup & Recovery',
    summary: 'DONE: PySide6 GUI + devrestore CLI (1.0.0) for complete 4-tier rooted-phone backup/restore, firmware payload.bin/factory unpacking, boot-image patch proofs on PC copies, and dry-run-proven fastboot/fastbootd routing.',
    safetyNote: 'Backups live exclusively in ~/Phone-Backups (symlinked as ~/Android-Backups, mode 0700 + DO-NOT-SYNC guard) and firmware in ~/Android-Firmware; never Git, Drive, or DEV-CLOUD. Play Integrity spoofing permanently excluded.',
    defaultStatus: 'DONE',
    detectKey: 'dev_restore',
    launchKey: 'dev_restore',
    launchLabel: 'Launch DEV-RESTORE',
    folderKey: 'dev_restore_folder',
    folderLabel: 'Open DEV-RESTORE Folder',
    details: [
      'DONE: 86/86 pytest tests passing (Play Integrity spoofing permanent exclusion test green, 4.14 non-GKI kernel adapter refusals, remote stderr tar-stream isolation, and vault path boundary refusals)',
      'DONE: First complete 4-tier verified read-only OnePlus 7 Pro (guacamole) backup verified ([good], 0 hash mismatches: Tier 1 EFS/persist/modem identity, Tier 2 dual-slot boot chain, Tier 3 dual-hashed zstd OS partitions, Tier 4 Magisk + user APKs + sdcard + Kali arm64 chroot) in local 0700 vault',
      'Approved 5-target profiles present: (1) Pixel 11 Pro XL (runtime codename discovery, factory/OTA, init_boot), (2) OnePlus 7 Pro guacamole (physical A/B, no super, boot), (3) OnePlus 9 Pro lemonadep (dynamic/super), (4) OnePlus 15 (init_boot, my_* partitions, anti-rollback), (5) Generic A/B fallback',
      'Clean application source archive only (DEV-RESTORE-source.tar.gz, 0 .img/.bin/.zst/.apk device dumps) staged in private Google Drive backup',
    ],
  },
  {
    id: 'dev-cloud-collab',
    name: 'DEV-CLOUD Local Edits & Collaborator Setup',
    category: 'Paused / Parked',
    summary: 'DEV-CLOUD local documentation edits and external collaborator Drive sharing are explicitly parked by the owner.',
    safetyNote: 'ON HOLD — do not commit/push/revert ~/DEV-CLOUD or share any Google Drive folders without explicit owner instruction.',
    defaultStatus: 'ON HOLD',
  },
];

export const CLI_PROMPT_TEMPLATES: CliPromptTemplate[] = [
  {
    id: 'verify-devops-drive-tailscale',
    number: 1,
    title: 'Verify DEV-OPS Drive Backup, aarch64 Sync & Phone Tailscale Connection',
    person: 'Owner',
    device: 'DEV-BRAIN (x86_64) + DEV-NODE (Pi 5 arm64) + OnePlus 7 Pro (GM1911)',
    app: 'DEV-OPS + Google Drive Backup + Tailscale',
    folder: '~/DEV-MAN and ~/DEV-NODE-Field-Data',
    pasteTarget: 'Antigravity CLI or Muse CLI on DEV-BRAIN',
    body: `Person: Owner
Device: DEV-BRAIN (x86_64) + DEV-NODE (Pi 5 arm64) + OnePlus 7 Pro (GM1911)
App: DEV-OPS + Google Drive Backup + Tailscale
Folder: ~/DEV-MAN and ~/DEV-NODE-Field-Data
Paste Target: Antigravity CLI or Muse CLI on DEV-BRAIN

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone|devman-drive-backup' first (one mutating agent per repo; wait if rclone is uploading).
- Scan before installing anything; official sources + SHA-256 verification only.
- Never sync secrets, tokens, keys, ~/ESP32-Backups (0700), ~/DEV-NODE/Backups/MCU-Flash, or phone backups.
- Keep Play Integrity spoofing permanently excluded. Never flash, wipe, format, erase, or sideload any device.
- Use literal statuses only: DONE, IN PROGRESS, PENDING, UNCONFIRMED, ON HOLD.

Verification Loop (Watch -> Fix/Retry -> Confirm):
1. Verify devman-drive-backup.service (Result=success), devman-drive-status, verify_backups.py across all 7 groups (0 errors, 0 omissions), and rclone lsf on Google Drive.
2. Verify DEV-BRAIN and DEV-NODE share the identical clean origin/main commit, DEV-OPS-aarch64.AppImage SHA-256 matches SHA256SUMS.txt on both hosts, and --smoke-test exits 0 on DEV-NODE.
3. Remove all adb reverse rules (adb reverse --remove-all) on OnePlus 7 Pro, confirm tailscale serve on DEV-NODE is tailnet-only (0 Funnel), verify phone-side ping + curl to DEV-NODE :18443/health and DEV-BRAIN :11434/api/tags over pure Tailscale, force-stop + relaunch DEV-OPS to prove saved Tailscale endpoint fields survive (v2.3.2+), capture a phone screenshot showing 8/8 live radios with 0 logcat crashes.
4. Report in plain words with exact evidence and explicitly confirm: "Nothing flashed, wiped, formatted, or deleted."`,
  },
  {
    id: 'nethunter-final-sweep',
    number: 2,
    title: 'Finish OnePlus 7 Pro Kali NetHunter Final Local Sweep (Tools, Services, Wi-Fi, Bluetooth, HID, Apps & KeX)',
    person: 'Owner',
    device: 'OnePlus 7 Pro (GM1911 / guacamole) connected to DEV-BRAIN',
    app: 'Kali NetHunter + KeX + USB HID + External Display',
    folder: '/data/local/nhsystem/kali-arm64 (on phone) and ~/Development Library',
    pasteTarget: 'Muse CLI or Antigravity CLI on DEV-BRAIN',
    body: `Person: Owner
Device: OnePlus 7 Pro (GM1911 / guacamole) connected to DEV-BRAIN
App: Kali NetHunter + KeX + USB HID + External Display
Folder: /data/local/nhsystem/kali-arm64 (on phone) and ~/Development Library
Paste Target: Muse CLI or Antigravity CLI on DEV-BRAIN

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone' first (one mutating agent per repo).
- Scan existing tools and chroot state before installing anything; use official Kali/NetHunter repos + SHA-256 verification only.
- NEVER flash, wipe, format, erase partitions, or sync phone/chroot/EFS backups to cloud or Git.
- Permanently exclude Play Integrity spoofing (PIF, keybox, TrickyStore, denylist/root-hiding).
- Use literal statuses only: DONE, IN PROGRESS, PENDING, UNCONFIRMED, ON HOLD.

Test & Fix Loop (background watcher + Watch -> Fix/Retry -> Verify; safe local tests only: own phone, own network, localhost):
1. Verify kernel, Magisk + NetHunter module, active slot B, battery, and clean dpkg --audit / no pending upgrades inside /data/local/nhsystem/kali-arm64. Preserve the kernel-4.14 systemd shims and backed-up postinst scripts.
2. Prove Kali tools run: nmap (localhost + own gateway only), tcpdump + tshark loopback capture, aircrack-ng suite, hashcat, john, hydra, msfconsole -q -x "version; exit", sqlmap, gobuster/dirb, ncat + socat loopback transfer, bettercap, responder, Impacket, python3 + pip, git, ssh client + sshd -t.
3. Services: start SSH and Apache/nginx (and PostgreSQL for Metasploit if present) in the chroot, prove local listening + a localhost request, then stop cleanly.
4. Wi-Fi/Bluetooth/USB: managed wlan0 on the owner network; strict monitor test (iw set type monitor, prove type is really monitor or record the clean EOPNOTSUPP verdict + external-adapter requirement); Bluetooth adapter + scan; HID /dev/hidg0 via NetHunter USB Arsenal with one harmless test keystroke and clean disable, ADB still working after.
5. Apps/KeX via scrcpy: NetHunter, NetHunter Terminal, KeX VNC session, Termux + add-ons, PCAPdroid, WiGLE, Hacker's Keyboard launch with 0 crashes. Fix from evidence; Magisk ZIP only if a test proves a module fault (back up the current boot image first).
6. Record PASS/FAIL evidence into ~/Development Library/DEV-MAN-Fleet-and-App-Registry.md, end with the phone in Android on slot B over ADB, and report in plain words with explicit confirmation: "Nothing flashed, wiped, formatted, or deleted."`,
  },
  {
    id: 'build-dev-restore',
    number: 3,
    title: 'Finish Android Prep & Build DEV-RESTORE (~/DEV-RESTORE) + First Complete Read-Only Phone Backup',
    person: 'Owner',
    device: 'DEV-BRAIN (x86_64) + OnePlus 7 Pro (GM1911 / guacamole)',
    app: 'DEV-RESTORE (PySide6 GUI + devrestore CLI)',
    folder: '~/DEV-RESTORE (source), ~/Android-Backups (0700, never sync), ~/Android-Firmware',
    pasteTarget: 'Muse CLI or Antigravity CLI on DEV-BRAIN',
    body: `Person: Owner
Device: DEV-BRAIN (x86_64) + OnePlus 7 Pro (GM1911 / guacamole)
App: DEV-RESTORE (PySide6 GUI + devrestore CLI)
Folder: ~/DEV-RESTORE (source), ~/Android-Backups (0700, never sync), ~/Android-Firmware
Paste Target: Muse CLI or Antigravity CLI on DEV-BRAIN

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone' first (one mutating agent per repo).
- Scan existing adb, fastboot, scrcpy, payload-dumper-go, Android Studio, JDK, and udev rules before installing anything; official sources + SHA-256 verify only.
- Strict safety gates: READ-ONLY backup first, SHA-256 verification on every image, A/B slot awareness, dry-run preview before any write, mode 0700 local-only backup folder with DO-NOT-SYNC guard (NEVER sync phone backups, EFS, persist, or keys to Git/Drive/DEV-CLOUD).
- Permanently exclude Play Integrity spoofing (PIF, keybox, TrickyStore, denylist/root-hiding).
- Do NOT flash, wipe, format, or erase the phone.

Approved 5-Target List (use literally, no other phones):
(1) Pixel 11 Pro XL (generic Pixel profile, runtime codename discovery, factory/OTA, init_boot)
(2) OnePlus 7 Pro guacamole (physical A/B, no super, boot patching)
(3) OnePlus 9 Pro lemonadep (dynamic/super, vendor_boot)
(4) OnePlus 15 (init_boot, my_* partitions, anti-rollback)
(5) Generic A/B fallback

Build, Test & Verify Loop (background watcher + fix/retry up to 10 cycles, regression test per fix):
1. Confirm Android prep scan table first (adb/fastboot winning copies, SDK platform/build-tools, Studio, JDK, scrcpy, payload-dumper-go, 7zip/xz, udev 18d1/2a70/22d9, plugdev, disk space); install only missing official tools.
2. Build ~/DEV-RESTORE: PySide6 GUI + devrestore CLI, basic/expert modes, desktop icon "DEV-RESTORE" + "DEV-RESTORE Folder" link. Centrepiece complete rooted-phone backup/restore: EFS/persist/modem identity, dual-slot boot chain, streamed + hashed raw partitions, userdata/apps/APKs/Magisk modules/NetHunter chroot archives, one verified manifest + backup browser, restore tiers with honest FBE device-bound limits shown in-app.
3. Firmware unpacker (Pixel factory zip, Pixel/OnePlus OTA payload.bin via payload-dumper-go, custom ROM, super.img), boot image lab, and patch adapters Magisk/KernelSU/KernelSU-Next/APatch/SukiSU/Wild_KSU on PC copies only with kernel/KMI compatibility refusals (this 4.14 non-GKI kernel: Magisk only unless another adapter proves support). Flashing engine + SOS panel are dry-run proven with correct bootloader-vs-fastbootd routing.
4. Live loop on this phone: identify with fingerprint-mismatch warning, estimate then run the one-button COMPLETE BACKUP read-only into ~/Android-Backups (0700) and verify manifest/hashes [good], offline Magisk patch proof + KernelSU/APatch refusal verdicts, reboot bootloader -> fastboot detect -> fastbootd if supported -> Android slot B on ADB, dry-run restore/flash plans touch nothing. Full unit suite green.
5. Report in plain words with exact evidence and confirm: "Nothing flashed, wiped, formatted, or deleted."`,
  },
  {
    id: 'first-ventoy-usb',
    number: 4,
    title: 'First Ventoy Multi-ISO USB Stick Setup (After Owner Selects Target USB Stick)',
    person: 'Owner',
    device: 'DEV-BRAIN (x86_64) + Owner-Selected Removable USB Flash Drive',
    app: 'Ventoy 1.1.19 (~/Applications/Ventoy)',
    folder: '~/Applications/Ventoy and mounted removable USB partition',
    pasteTarget: 'Antigravity CLI or Muse CLI on DEV-BRAIN (ONLY after USB stick is plugged in)',
    body: `Person: Owner
Device: DEV-BRAIN (x86_64) + Owner-Selected Removable USB Flash Drive
App: Ventoy 1.1.19 (~/Applications/Ventoy)
Folder: ~/Applications/Ventoy and mounted removable USB partition
Paste Target: Antigravity CLI or Muse CLI on DEV-BRAIN (ONLY after USB stick is plugged in)

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone' first.
- Scan lsblk -o NAME,MODEL,SERIAL,SIZE,TRAN,RM,MOUNTPOINT first and STOP to ask the owner to confirm the EXACT removable /dev/sdX device name, model, and capacity BEFORE any write!
- NEVER touch internal NVMe disks (nvme0n1, nvme1n1) or any unconfirmed disk.
- Verify every ISO and Ventoy 1.1.19 SHA-256 checksum before copying; copy clean portable tools only (NEVER copy ~/ESP32-Backups or private keys/tokens).

Setup & Verification Loop:
1. List all removable USB drives (TRAN=usb, RM=1) and pause for explicit owner confirmation of the target stick.
2. After explicit confirmation, initialize Ventoy on the chosen stick (GPT + Secure Boot support), verify partition table and Ventoy mount cleanly.
3. Copy owner-approved ISOs (and optionally DEV-MAN-OFF-GRID-MASTER) onto the Ventoy data partition and verify SHA-256 checksums on the USB stick after sync.
4. Safely unmount/eject and report exact verified device, partitions, and SHA-256 receipts in plain words, explicitly confirming: "Nothing flashed, wiped, formatted, or deleted except the owner-confirmed target USB stick named above."`,
  },
  {
    id: 'first-esp32-backups',
    number: 5,
    title: 'First ESP32 Backup & Recovery (esp32br) Backups for ESP32-S3 & ESP32-C5 Boards',
    person: 'Owner',
    device: 'DEV-BRAIN (x86_64) + Plugged-In ESP32-S3 / ESP32-C5 Boards',
    app: 'ESP32 Backup & Recovery (esp32br + Portable AppImage)',
    folder: '~/esp32-dev/ESP32-Backup-Recovery and ~/ESP32-Backups (0700 DO-NOT-SYNC)',
    pasteTarget: 'Muse CLI or Antigravity CLI on DEV-BRAIN (when boards are plugged into DEV-BRAIN)',
    body: `Person: Owner
Device: DEV-BRAIN (x86_64) + Plugged-In ESP32-S3 / ESP32-C5 Boards
App: ESP32 Backup & Recovery (esp32br + Portable AppImage)
Folder: ~/esp32-dev/ESP32-Backup-Recovery and ~/ESP32-Backups (0700 DO-NOT-SYNC)
Paste Target: Muse CLI or Antigravity CLI on DEV-BRAIN (when boards are plugged into DEV-BRAIN)

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone' first.
- Confirm ~/ESP32-Backups is mode 0700 with DO-NOT-SYNC.txt present; NEVER sync, stage, archive, or upload any .bin flash dump to Git, DEV-CLOUD, or Google Drive.
- Strictly READ-ONLY flash reads — NEVER erase, write, or flash any ESP32 board during backup.

Backup & Verification Loop (Watch -> Retry -> Verify):
1. Detect connected ESP32-S3 / ESP32-C5 boards via esp32br detect + esp32br identify (recording chip type, MAC, and flash size).
2. Run read-only full-flash backups via esp32br into ~/ESP32-Backups/<label>-<mac>-<timestamp>/ with automatic partition table detection and SHA-256 verification.
3. Verify each saved backup folder with esp32br verify (100% SHA-256 pass) and re-check that ~/esp32-dev/ESP32-Backup-Recovery and ~/ESP32-Backup-Recovery-Portable contain 0 flash dumps.
4. Report exact chip, flash size, folder path, and SHA-256 receipt in plain words, and explicitly confirm: "Nothing flashed, wiped, formatted, or deleted."`,
  },
  {
    id: 'enroll-sync-dev-nas-nuc11',
    number: 6,
    title: 'Enroll & Sync DEV-NAS Intel NUC11PAHi5 Replica & Storage Node',
    person: '<OWNER_NAME>',
    device: '<DEV_NAS_DEVICE>',
    app: 'Antigravity CLI in Konsole',
    folder: '<DEV_NAS_HOME>',
    pasteTarget: 'Antigravity CLI in Konsole on DEV-NAS',
    body: `Person: <OWNER_NAME>
Device: <DEV_NAS_DEVICE>
App: Antigravity CLI in Konsole
Folder: <DEV_NAS_HOME>
Paste Target: Antigravity CLI in Konsole on DEV-NAS

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone|devman-drive-backup' first (one mutating agent per repo).
- Scan hardware, OS, mounts, and installed tools BEFORE installing anything; use official Kubuntu/upstream sources + SHA-256 verification only.
- STRICT PULL-ONLY REPLICA RULE: Configure Google Drive rclone strictly with scope = drive.readonly and 0 devman-drive-backup.* systemd units (DEV-BRAIN is the sole Google Drive publisher).
- NEVER format, wipe, repartition, erase, or delete anything on the internal 233 GiB ext4 SSD or external storage drives (<DEV_NAS_MEDIA>/... or /srv/dev-nas).
- NEVER sync secrets, tokens, keys, ~/Phone-Backups (0700), ~/ESP32-Backups (0700), or MCU-Flash dumps. Keep Play Integrity spoofing permanently excluded.
- Use literal statuses only: DONE, IN PROGRESS, PENDING, UNCONFIRMED, ON HOLD.

Enrollment & Verification Loop (Background Watcher + Watch -> Fix/Retry -> Confirm):
1. Scan & Record Baseline First: Verify Intel NUC11PAHi5 (Core i5-1135G7, Intel Iris Xe integrated GPU — skip NVIDIA CUDA cleanly), 16 GB RAM, internal SSD free space (df -h /), read-only external disk status (lsblk -f, <DEV_NAS_MEDIA>/... and /srv/dev-nas without modifying partitions), OpenSSH server, and Tailscale status.
2. Tailscale & Pull-Only Google Drive Replica: Verify Tailscale connection (tailnet-only, 0 public Funnel) and Pull-Only Google Drive mirror (rclone copy gdrive:DEV-MAN ~/Development\\ Library/Cloud\\ Backup with scope=drive.readonly; verify_backups.py 0 errors across all 7 groups; confirm 0 devman-drive-backup.* units).
3. Intel Iris Xe Workstation Bootstrap (v1.3.3): Pull latest origin/main in ~/DEV-MAN (or install verified devman-workstation-setup_1.3.3_all.deb), skip CUDA requirements cleanly, and pre-wire Lumo Code + DEV-OPS to reach DEV-BRAIN's private Tailscale RTX 5080 (:11434) and DEV-NODE's private Tailscale 8-radio stream (:18443).
4. Build & Install Clean Fleet Apps + Local-Only 0700 Vaults:
   - Build & launch production Open DEV-MAN (--release) with embedded DEV-OPS, DEV-NAS, and Fleet & Tools Registry + validated "Open DEV-MAN" desktop icon.
   - Install standalone DEV-OPS (DEV-OPS-x86_64.AppImage, SHA-256 verified, --smoke-test RC=0) + "DEV-OPS" desktop icon.
   - Install clean ESP32 Backup & Recovery (esp32br 1.0.0 from verified source/AppImage, 68/68 pytest green, local-only ~/ESP32-Backups mode 0700 + DO-NOT-SYNC.txt, desktop icon + folder link).
   - Install clean DEV-RESTORE (~/DEV-RESTORE from verified DEV-RESTORE-source.tar.gz, 86/86 pytest green incl. Play Integrity exclusion, local-only ~/Phone-Backups mode 0700 + DO-NOT-SYNC.txt, "DEV-RESTORE" desktop icon + "DEV-RESTORE Folder" link).
5. End-to-End Verification Gate: Prove svelte-check (0 errors/warnings), cargo test, 22/22 catalog tests, esp32br + devrestore pytest suites, live curl to DEV-NODE :18443/health (8/8 radios), DEV-BRAIN :11434/api/tags (5 RTX 5080 models), and local :18445/health NAS bridge all pass.
6. Report in plain words with exact versions, hashes, and mount space, and explicitly confirm: "Nothing flashed, wiped, formatted, or deleted."`,
  },
];
