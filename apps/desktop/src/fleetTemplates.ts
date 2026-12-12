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
    id: 'dev-dad',
    name: 'DEV-DAD',
    hardware: 'ASUS ROG Strix G16 G615LW · Intel Core Ultra 9 275HX · 62 GiB RAM · RTX 5080 Mobile (16 GB VRAM)',
    os: 'Kubuntu 26.04.1 LTS (x86_64, KDE Plasma Wayland)',
    role: 'Primary studio workstation, DEV-CLOUD host, local RTX 5080 Ollama host (127.0.0.1:11434 + tailnet-only), and full DEV-OPS / ESP32 / Android workbench.',
    syncRule: 'Sole Google Drive snapshot publisher (devman-drive-backup.timer). Never syncs ~/ESP32-Backups (0700), phone backups, keys, or tokens.',
    defaultStatus: 'DONE',
  },
  {
    id: 'dev-node',
    name: 'DEV-NODE',
    hardware: 'Raspberry Pi 5 (8 GB RAM, 512 GB NVMe, 2712 EEPROM) + 8 USB RF/SDR/LoRa/ESP32 radios',
    os: 'Debian 13 trixie (aarch64, Wayland labwc)',
    role: 'Portable 8-radio RF workbench, live :18443 sensor/WebAudio stream + rtl_tcp :1234 IQ server, 24/7 Home Guardian & OpenWrt router monitor.',
    syncRule: 'Pull-Only Drive replica (scope = drive.readonly, 0 devman-drive-backup.* units). Factory MCU dumps stay strictly local in ~/DEV-NODE/Backups/MCU-Flash/.',
    defaultStatus: 'DONE',
  },
  {
    id: 'dev-son',
    name: 'DEV-SON',
    hardware: 'ASUS ROG Zephyrus M16 GU603ZW · RTX 3070 Ti (8 GB VRAM)',
    os: 'Kubuntu LTS (x86_64)',
    role: 'Secondary workstation enrolled in 3 clicks via devman-workstation-setup .deb (8 GB VRAM local Ollama tier + tailnet access to DEV-DAD :11434 & DEV-NODE :18443).',
    syncRule: 'Pull-Only Drive replica (scope = drive.readonly, 0 duplicate Drive snapshot timers).',
    defaultStatus: 'PENDING',
  },
  {
    id: 'oneplus-7-pro',
    name: 'OnePlus 7 Pro NetHunter',
    hardware: 'OnePlus 7 Pro (GM1911 / guacamole · Android 16 · physical A/B slot B)',
    os: 'Kali NetHunter + Magisk + official Tailscale VPN',
    role: 'Mobile USB-C OTG & pure-Tailscale DEV-OPS companion streaming all 8 DEV-NODE radios (:18443) and DEV-DAD RTX 5080 AI (:11434).',
    syncRule: 'Phone data, EFS/partition dumps, and NetHunter chroot backups stay strictly local and NEVER sync to cloud or Git. Play Integrity spoofing permanently excluded.',
    defaultStatus: 'IN PROGRESS',
  },
];

export const FLEET_TOOLS: FleetToolEntry[] = [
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
    name: 'DEV-OPS Workbench & Mobile Stream',
    category: 'RF / SDR / LoRa Lab',
    summary: 'Unified 5-tab RF/SDR/LoRa/Guardian workbench embedded in Open DEV-MAN (--release), standalone x86_64 + aarch64 AppImages, :18443/ui Web Command, and Android NetHunter APK.',
    safetyNote: 'Strictly passive receive-only Wi-Fi/BLE/SDR monitoring + standard US 915 MHz Meshtastic LoRa; tailnet-only :18443/:11434 (0 public Funnel).',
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
    summary: 'GM1911 (guacamole) running OpenELA NetHunter kernel, Magisk, clean Kali ARM64 chroot, and pure-Tailscale DEV-OPS streaming. Local tool, external monitor, HID & KeX sweep still in progress.',
    safetyNote: 'Play Integrity spoofing (PIF, keybox, TrickyStore, denylist/root-hiding) is permanently excluded.',
    defaultStatus: 'IN PROGRESS',
  },
  {
    id: 'dev-restore',
    name: 'DEV-RESTORE (~/DEV-RESTORE)',
    category: 'Phone Backup & Recovery',
    summary: 'Planned local-only phone backup, stock payload extraction, and verified recovery studio for OnePlus 7 Pro (GM1911), OnePlus 9 Pro 5G, and Samsung Galaxy Tab S8 Ultra 5G.',
    safetyNote: 'Approved safety gates: read-only first backups, SHA-256 verification, A/B slot awareness, dry-run preview before any flash, strict local-only 0700 storage (never synced), Play Integrity spoofing permanently excluded.',
    defaultStatus: 'PENDING',
    detectKey: 'dev_restore',
    details: [
      'Supported targets: OnePlus 7 Pro (GM1911), OnePlus 9 Pro 5G, Galaxy Tab S8 Ultra 5G',
      'Mandatory gates: read-only backup + SHA-256 verify first; dry-run preview; explicit double-confirmation before any write; mode 0700 local-only backup storage with DO-NOT-SYNC guard',
      'Permanent exclusion: zero Play Integrity spoofing (PIF, keybox, TrickyStore, denylist/root-hiding)',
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
    device: 'DEV-DAD (x86_64) + DEV-NODE (Pi 5 arm64) + OnePlus 7 Pro (GM1911)',
    app: 'DEV-OPS + Google Drive Backup + Tailscale',
    folder: '~/DEV-MAN and ~/DEV-NODE-Field-Data',
    pasteTarget: 'Antigravity CLI or Muse CLI on DEV-DAD',
    body: `Person: Owner
Device: DEV-DAD (x86_64) + DEV-NODE (Pi 5 arm64) + OnePlus 7 Pro (GM1911)
App: DEV-OPS + Google Drive Backup + Tailscale
Folder: ~/DEV-MAN and ~/DEV-NODE-Field-Data
Paste Target: Antigravity CLI or Muse CLI on DEV-DAD

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone|devman-drive-backup' first (one mutating agent per repo; wait if rclone is uploading).
- Scan before installing anything; official sources + SHA-256 verification only.
- Never sync secrets, tokens, keys, ~/ESP32-Backups (0700), ~/DEV-NODE/Backups/MCU-Flash, or phone backups.
- Keep Play Integrity spoofing permanently excluded. Never flash, wipe, format, erase, or sideload any device.
- Use literal statuses only: DONE, IN PROGRESS, PENDING, UNCONFIRMED, ON HOLD.

Verification Loop (Watch -> Fix/Retry -> Confirm):
1. Verify devman-drive-backup.service (Result=success), devman-drive-status, verify_backups.py across all 7 groups (0 errors, 0 omissions), and rclone lsf on Google Drive.
2. Verify DEV-DAD and DEV-NODE share the identical clean origin/main commit, DEV-OPS-aarch64.AppImage SHA-256 matches SHA256SUMS.txt on both hosts, and --smoke-test exits 0 on DEV-NODE.
3. Remove all adb reverse rules (adb reverse --remove-all) on OnePlus 7 Pro, confirm tailscale serve on DEV-NODE is tailnet-only (0 Funnel), verify phone-side ping + curl to DEV-NODE :18443/health and DEV-DAD :11434/api/tags over pure Tailscale, capture a phone screenshot showing 8/8 live radios with 0 logcat crashes.
4. Report in plain words with exact evidence and explicitly confirm: "Nothing flashed, wiped, formatted, or deleted."`,
  },
  {
    id: 'nethunter-final-sweep',
    number: 2,
    title: 'Finish OnePlus 7 Pro Kali NetHunter Local Tool, External Monitor, HID & KeX Test Sweep',
    person: 'Owner',
    device: 'OnePlus 7 Pro (GM1911 / guacamole) connected to DEV-DAD',
    app: 'Kali NetHunter + KeX + USB HID + External Display',
    folder: '/data/local/nhsystem/kali-arm64 (on phone) and ~/Development Library',
    pasteTarget: 'Muse CLI or Antigravity CLI on DEV-DAD',
    body: `Person: Owner
Device: OnePlus 7 Pro (GM1911 / guacamole) connected to DEV-DAD
App: Kali NetHunter + KeX + USB HID + External Display
Folder: /data/local/nhsystem/kali-arm64 (on phone) and ~/Development Library
Paste Target: Muse CLI or Antigravity CLI on DEV-DAD

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone' first (one mutating agent per repo).
- Scan existing tools and chroot state before installing anything; use official Kali/NetHunter repos + SHA-256 verification only.
- NEVER flash, wipe, format, erase partitions, or sync phone/chroot/EFS backups to cloud or Git.
- Permanently exclude Play Integrity spoofing (PIF, keybox, TrickyStore, denylist/root-hiding).
- Use literal statuses only: DONE, IN PROGRESS, PENDING, UNCONFIRMED, ON HOLD.

Test & Fix Loop (Watch -> Fix/Retry -> Verify):
1. Verify kernel version, Magisk status, active A/B slot, and clean dpkg --audit inside /data/local/nhsystem/kali-arm64.
2. Run a non-destructive read-only local tool sweep (nmap --version, tshark --version, aircrack-ng --help, python3, rtl_test/meshtastic CLI check) and repair any broken symlinks/permissions cleanly.
3. Test KeX server startup & loopback port readiness, USB HID gadget descriptor presence (read-only check; do not inject keystrokes into host), and external HDMI/USB-C monitor readiness with scrcpy preview check.
4. Record verified PASS/FAIL evidence into ~/Development Library/DEV-MAN-Fleet-and-App-Registry.md and report in plain words with explicit confirmation: "Nothing flashed, wiped, formatted, or deleted."`,
  },
  {
    id: 'build-dev-restore',
    number: 3,
    title: 'Finish Android Prep & Build DEV-RESTORE (~/DEV-RESTORE) + First Complete Read-Only Phone Backup',
    person: 'Owner',
    device: 'DEV-DAD (x86_64) + OnePlus 7 Pro (GM1911)',
    app: 'DEV-RESTORE (Desktop GUI + CLI)',
    folder: '~/DEV-RESTORE (source) and ~/DEV-RESTORE-Backups (0700 DO-NOT-SYNC)',
    pasteTarget: 'Muse CLI or Antigravity CLI on DEV-DAD',
    body: `Person: Owner
Device: DEV-DAD (x86_64) + OnePlus 7 Pro (GM1911)
App: DEV-RESTORE (Desktop GUI + CLI)
Folder: ~/DEV-RESTORE (source) and ~/DEV-RESTORE-Backups (0700 DO-NOT-SYNC)
Paste Target: Muse CLI or Antigravity CLI on DEV-DAD

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone' first (one mutating agent per repo).
- Scan existing adb, fastboot, scrcpy, payload-dumper-go, Android Studio, JDK, and udev rules before installing anything; official sources + SHA-256 verify only.
- Strict safety gates: READ-ONLY backup first, SHA-256 verification on every image, A/B slot awareness, dry-run preview before any write, mode 0700 local-only backup folder with DO-NOT-SYNC guard (NEVER sync phone backups, EFS, persist, or keys to Git/Drive/DEV-CLOUD).
- Permanently exclude Play Integrity spoofing (PIF, keybox, TrickyStore, denylist/root-hiding).
- Do NOT flash, wipe, format, or erase the phone.

Build, Test & Verify Loop:
1. Confirm Android prep (adb, fastboot, scrcpy, payload-dumper-go, udev rules 18d1/2a70/22d9, plugdev) is 100% DONE.
2. Build ~/DEV-RESTORE with PySide6 GUI + CLI supporting OnePlus 7 Pro (GM1911), OnePlus 9 Pro 5G, and Galaxy Tab S8 Ultra 5G, plus desktop icon and labelled folder link on ~/Desktop.
3. Run full automated pytest suite (watcher + fix/retry until 100% green) and build verified portable AppImage + SHA256SUMS.
4. Run the first complete READ-ONLY inventory + verified backup of OnePlus 7 Pro into ~/DEV-RESTORE-Backups (mode 0700, DO-NOT-SYNC) and verify every SHA-256 checksum.
5. Report in plain words with exact evidence and confirm: "Nothing flashed, wiped, formatted, or deleted."`,
  },
  {
    id: 'first-ventoy-usb',
    number: 4,
    title: 'First Ventoy Multi-ISO USB Stick Setup (After Owner Selects Target USB Stick)',
    person: 'Owner',
    device: 'DEV-DAD (x86_64) + Owner-Selected Removable USB Flash Drive',
    app: 'Ventoy 1.1.19 (~/Applications/Ventoy)',
    folder: '~/Applications/Ventoy and mounted removable USB partition',
    pasteTarget: 'Antigravity CLI or Muse CLI on DEV-DAD (ONLY after USB stick is plugged in)',
    body: `Person: Owner
Device: DEV-DAD (x86_64) + Owner-Selected Removable USB Flash Drive
App: Ventoy 1.1.19 (~/Applications/Ventoy)
Folder: ~/Applications/Ventoy and mounted removable USB partition
Paste Target: Antigravity CLI or Muse CLI on DEV-DAD (ONLY after USB stick is plugged in)

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone' first.
- Scan lsblk -o NAME,MODEL,SERIAL,SIZE,TRAN,RM,MOUNTPOINT first and STOP to ask the owner to confirm the EXACT removable /dev/sdX device name, model, and capacity BEFORE any write!
- NEVER touch internal NVMe disks (nvme0n1, nvme1n1) or any unconfirmed disk.
- Verify every ISO and Ventoy 1.1.19 SHA-256 checksum before copying; copy clean portable tools only (NEVER copy ~/ESP32-Backups or private keys/tokens).

Setup & Verification Loop:
1. List all removable USB drives (TRAN=usb, RM=1) and pause for explicit owner confirmation of the target stick.
2. After explicit confirmation, initialize Ventoy on the chosen stick (GPT + Secure Boot support), verify partition table and Ventoy mount cleanly.
3. Copy owner-approved ISOs (and optionally DEV-MAN-OFF-GRID-MASTER) onto the Ventoy data partition and verify SHA-256 checksums on the USB stick after sync.
4. Safely unmount/eject and report exact verified device, partitions, and SHA-256 receipts in plain words.`,
  },
  {
    id: 'first-esp32-backups',
    number: 5,
    title: 'First ESP32 Backup & Recovery (esp32br) Backups for ESP32-S3 & ESP32-C5 Boards',
    person: 'Owner',
    device: 'DEV-DAD (x86_64) + Plugged-In ESP32-S3 / ESP32-C5 Boards',
    app: 'ESP32 Backup & Recovery (esp32br + Portable AppImage)',
    folder: '~/esp32-dev/ESP32-Backup-Recovery and ~/ESP32-Backups (0700 DO-NOT-SYNC)',
    pasteTarget: 'Muse CLI or Antigravity CLI on DEV-DAD (when boards are plugged into DEV-DAD)',
    body: `Person: Owner
Device: DEV-DAD (x86_64) + Plugged-In ESP32-S3 / ESP32-C5 Boards
App: ESP32 Backup & Recovery (esp32br + Portable AppImage)
Folder: ~/esp32-dev/ESP32-Backup-Recovery and ~/ESP32-Backups (0700 DO-NOT-SYNC)
Paste Target: Muse CLI or Antigravity CLI on DEV-DAD (when boards are plugged into DEV-DAD)

Mandatory Operating Rules:
- Check pgrep -af 'muse|agy|rclone' first.
- Confirm ~/ESP32-Backups is mode 0700 with DO-NOT-SYNC.txt present; NEVER sync, stage, archive, or upload any .bin flash dump to Git, DEV-CLOUD, or Google Drive.
- Strictly READ-ONLY flash reads — NEVER erase, write, or flash any ESP32 board during backup.

Backup & Verification Loop (Watch -> Retry -> Verify):
1. Detect connected ESP32-S3 / ESP32-C5 boards via /dev/serial/by-id/* and esp32br probe (recording chip type, MAC, and flash size).
2. Run read-only full-flash backups via esp32br into ~/ESP32-Backups/<label>-<mac>-<timestamp>/ with automatic partition table detection and SHA-256 verification.
3. Verify each saved backup folder with esp32br verify (100% SHA-256 pass) and re-check that ~/esp32-dev/ESP32-Backup-Recovery and ~/ESP32-Backup-Recovery-Portable contain 0 flash dumps.
4. Report exact chip, flash size, folder path, and SHA-256 receipt in plain words, and explicitly confirm: "Nothing flashed, wiped, formatted, or deleted."`,
  },
];
