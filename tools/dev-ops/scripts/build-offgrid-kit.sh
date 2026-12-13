#!/usr/bin/env bash
# Assemble a self-contained, dual-SHA-256-verified offline DEV-MAN + DEV-OPS Master Recovery Kit.
# Zero personal secrets/credentials/tokens are copied into the portable kit.
set -euo pipefail

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/../../.." && pwd -P)"
OUT_DIR="${DEV_OPS_OFFGRID_KIT_DIR:-$HOME/DEV-NODE/Backups/USB/DEV-MAN-OFF-GRID-MASTER}"
PROJECTS_ROOT="${DEV_OPS_PROJECTS_ROOT:-$HOME/DEV-NODE/Projects}"
RELEASE_DIR="${DEV_OPS_RELEASE_DIR:-$HOME/DEV-NODE/DEV-OPS-Release}"
COMPAT_RELEASE_DIR="${DEV_OPS_COMPAT_DIR:-$HOME/DEV-NODE/Field-Ops-USB-Release}"
DOCS_DIR="${DEV_OPS_DOCS_DIR:-$HOME/DEV-NODE/Google-Docs-Local}"
if [ ! -d "$DOCS_DIR" ] && [ -d "$HOME/Development Library/Google-Docs-Local" ]; then
  DOCS_DIR="$HOME/Development Library/Google-Docs-Local"
fi
MCU_FLASH_DIR="${DEV_OPS_MCU_FLASH_DIR:-$HOME/DEV-NODE/Backups/MCU-Flash}"
SSH_CONF="${DEV_BRAIN_SSH_CONFIG:-$HOME/.ssh/devnode_dad.conf}"

STAGE="$(mktemp -d "${TMPDIR:-/tmp}/devman-offgrid-stage-XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p \
  "$STAGE/git-bundles" \
  "$STAGE/DEV-OPS-Release" \
  "$STAGE/firmware/esp32c5-multiprotocol-scout" \
  "$STAGE/firmware/heltec-v4-lora-gnss-monitor" \
  "$STAGE/firmware/tdongle-s3-pocket-hud" \
  "$STAGE/firmware/meshtastic-heltec-v4" \
  "$STAGE/docs"

echo "=== [1/6] Creating & Verifying Offline Git Bundles (Zero Private Runtime Secrets) ==="
bundle_from_snapshot_dir() {
  local name="$1"
  local src_dir="$2"
  local out_bundle="$STAGE/git-bundles/${name}.bundle"
  local tmp_repo="$STAGE/.tmp-repo-${name}"
  mkdir -p "$tmp_repo"
  rsync -a \
    --exclude '.git/' --exclude 'Images/' --exclude '*.img' --exclude '*.img.xz' \
    --exclude '*.bin' --exclude '*.iso' --exclude '*.sqlite3*' --exclude '.env*' \
    --exclude '*secret*' --exclude '*token*' --exclude '*credential*' \
    --exclude 'data/' --exclude 'nextcloud/' --exclude 'work/' --exclude 'build/' \
    "$src_dir/" "$tmp_repo/"
  git -C "$tmp_repo" init -q -b main
  git -C "$tmp_repo" config user.name "DEV-MAN Off-Grid Snapshot"
  git -C "$tmp_repo" config user.email "offgrid@dev-man.local"
  git -C "$tmp_repo" add -A
  git -C "$tmp_repo" commit -q -m "snapshot: offline recovery bundle for $name"
  git -C "$tmp_repo" bundle create "$out_bundle" --all >/dev/null
  git -C "$tmp_repo" bundle verify "$out_bundle" >/dev/null
  rm -rf "$tmp_repo"
  echo "  [VERIFIED SNAPSHOT BUNDLE] ${name}.bundle"
}

pick_peer_ssh_alias() {
  if [ ! -f "$SSH_CONF" ]; then
    return 1
  fi
  for alias in dev-brain-lan dev-brain-ts; do
    if ssh -F "$SSH_CONF" -o BatchMode=yes -o ConnectTimeout=2 "$alias" true 2>/dev/null; then
      printf '%s\n' "$alias"
      return 0
    fi
  done
  return 1
}

PEER_ALIAS="$(pick_peer_ssh_alias || true)"

for repo_name in DEV-MAN DEV-NET WilkoKoolbox DEV-CLOUD OpenWRT-ON-Pi; do
  out_bundle="$STAGE/git-bundles/${repo_name}.bundle"
  cand=""
  for c in "$PROJECTS_ROOT/$repo_name" "$HOME/$repo_name"; do
    if [ -d "$c/.git" ]; then
      cand="$c"
      break
    fi
  done

  if [ -n "$cand" ]; then
    if [ "$repo_name" = "DEV-MAN" ]; then
      git -C "$cand" bundle create "$out_bundle" refs/heads/main >/dev/null
    else
      git -C "$cand" bundle create "$out_bundle" --all >/dev/null
    fi
    git -C "$cand" bundle verify "$out_bundle" >/dev/null
    echo "  [VERIFIED GIT BUNDLE] ${repo_name}.bundle ($(git -C "$cand" rev-parse --short HEAD))"
  elif [ -n "$PEER_ALIAS" ] && ssh -F "$SSH_CONF" -o BatchMode=yes "$PEER_ALIAS" "[ -d \"\$HOME/$repo_name/.git\" ]" 2>/dev/null; then
    ssh -F "$SSH_CONF" -o BatchMode=yes "$PEER_ALIAS" \
      "git -C \"\$HOME/$repo_name\" bundle create /tmp/${repo_name}.bundle --all >/dev/null && cat /tmp/${repo_name}.bundle && rm -f /tmp/${repo_name}.bundle" \
      > "$out_bundle"
    git -C "$REPO_ROOT" bundle verify "$out_bundle" >/dev/null 2>&1 || git bundle verify "$out_bundle" >/dev/null
    echo "  [VERIFIED PEER GIT BUNDLE] ${repo_name}.bundle (from $PEER_ALIAS)"
  elif [ -d "$PROJECTS_ROOT/$repo_name" ]; then
    bundle_from_snapshot_dir "$repo_name" "$PROJECTS_ROOT/$repo_name"
  else
    echo "  [SKIP] $repo_name not found locally or on peer"
  fi
done

echo "=== [2/6] Staging DEV-OPS Portable Releases & Setup Kit .deb ==="
for f in DEV-OPS-x86_64.AppImage DEV-OPS-aarch64.AppImage DEV-OPS-NetHunter.apk SHA256SUMS.txt; do
  if [ -f "$RELEASE_DIR/$f" ]; then
    cp -L "$RELEASE_DIR/$f" "$STAGE/DEV-OPS-Release/$f"
  fi
done
if [ -f "$COMPAT_RELEASE_DIR/Install-on-Kubuntu.sh" ]; then
  cp -L "$COMPAT_RELEASE_DIR/Install-on-Kubuntu.sh" "$STAGE/DEV-OPS-Release/Install-on-Kubuntu.sh"
  chmod 0755 "$STAGE/DEV-OPS-Release/Install-on-Kubuntu.sh"
fi
if [ -f "$COMPAT_RELEASE_DIR/README-USB-AND-ONEPLUS-OTG.md" ]; then
  cp -L "$COMPAT_RELEASE_DIR/README-USB-AND-ONEPLUS-OTG.md" "$STAGE/DEV-OPS-Release/README-USB-AND-ONEPLUS-OTG.md"
fi

# Copy newest devman-workstation-setup_*.deb (prefer 1.3.1+)
DEB_FOUND=""
for deb_dir in \
  "$REPO_ROOT/dist/workstation-setup" \
  "$REPO_ROOT/tools/workstation-setup/dist" \
  "$HOME/Nextcloud/DEV-MAN Workstation"; do
  if [ -d "$deb_dir" ]; then
    cand_deb="$(ls -1v "$deb_dir"/devman-workstation-setup_*.deb 2>/dev/null | tail -n 1 || true)"
    if [ -n "$cand_deb" ] && [ -f "$cand_deb" ]; then
      DEB_FOUND="$cand_deb"
      break
    fi
  fi
done
if [ -n "$DEB_FOUND" ]; then
  cp -f "$DEB_FOUND" "$STAGE/DEV-OPS-Release/$(basename "$DEB_FOUND")"
  echo "  [STAGED DEB] $(basename "$DEB_FOUND")"
fi
ESP32_PORTABLE="$HOME/ESP32-Backup-Recovery-Portable/ESP32-Backup-Recovery-1.0.0-x86_64.AppImage"
if [ -f "$ESP32_PORTABLE" ]; then
  cp -f "$ESP32_PORTABLE" "$STAGE/DEV-OPS-Release/$(basename "$ESP32_PORTABLE")"
  echo "  [STAGED APPIMAGE] $(basename "$ESP32_PORTABLE")"
fi

echo "=== [3/6] Staging Compiled ESP32 / Heltec LoRa V4 / T-Dongle-S3 / Meshtastic Firmware ==="
ESP_ROOT="$PROJECTS_ROOT/esp32-dev"
[ -d "$ESP_ROOT" ] || ESP_ROOT="$HOME/esp32-dev"

if [ -d "$ESP_ROOT/devnode-rf-fleet/esp32c5-multiprotocol-scout/build" ]; then
  for rel in bootloader/bootloader.bin partition_table/partition-table.bin esp32c5_multiprotocol_scout.bin; do
    src="$ESP_ROOT/devnode-rf-fleet/esp32c5-multiprotocol-scout/build/$rel"
    [ -f "$src" ] && cp -f "$src" "$STAGE/firmware/esp32c5-multiprotocol-scout/$(basename "$src")"
  done
fi
if [ -d "$ESP_ROOT/devnode-rf-fleet/heltec-v4-lora-gnss-monitor/build" ]; then
  for src in "$ESP_ROOT/devnode-rf-fleet/heltec-v4-lora-gnss-monitor/build"/*.bin; do
    [ -f "$src" ] && cp -f "$src" "$STAGE/firmware/heltec-v4-lora-gnss-monitor/$(basename "$src")"
  done
fi
if [ -d "$ESP_ROOT/devnode-rf-fleet/tdongle-s3-pocket-hud/build" ]; then
  for src in "$ESP_ROOT/devnode-rf-fleet/tdongle-s3-pocket-hud/build"/*.bin; do
    [ -f "$src" ] && cp -f "$src" "$STAGE/firmware/tdongle-s3-pocket-hud/$(basename "$src")"
  done
fi
if [ -d "$ESP_ROOT/firmware-cache/heltec-v4" ]; then
  for src in \
    "$ESP_ROOT/firmware-cache/heltec-v4/firmware-heltec-v4-2.8.3.65961e2.factory.bin" \
    "$ESP_ROOT/firmware-cache/heltec-v4/littlefs-heltec-v4-2.8.3.65961e2.bin" \
    "$ESP_ROOT/firmware-cache/heltec-v4/firmware-heltec-v4-r8-oled-2.8.3.65961e2.factory.bin" \
    "$ESP_ROOT/firmware-cache/heltec-v4/littlefs-heltec-v4-r8-oled-2.8.3.65961e2.bin"; do
    [ -f "$src" ] && cp -f "$src" "$STAGE/firmware/meshtastic-heltec-v4/$(basename "$src")"
  done
fi
if [ -f "$REPO_ROOT/tools/dev-ops/firmware/BOARD-PINOUTS.md" ]; then
  cp -f "$REPO_ROOT/tools/dev-ops/firmware/BOARD-PINOUTS.md" "$STAGE/firmware/BOARD-PINOUTS.md"
fi

echo "=== [4/6] Staging Recovery Manuals & Writing 1-Command RESTORE-OFF-GRID.sh ==="
if [ -d "$DOCS_DIR" ]; then
  cp -f "$DOCS_DIR"/*.md "$STAGE/docs/" 2>/dev/null || true
fi
if [ -f "$HOME/Development Library/Lumo Code Guide.md" ]; then
  cp -f "$HOME/Development Library/Lumo Code Guide.md" "$STAGE/docs/Lumo Code Guide.md"
fi
cp -f "$REPO_ROOT/README.md" "$STAGE/docs/DEV-MAN-README.md" 2>/dev/null || true

cat <<'RESTORE_EOF' > "$STAGE/RESTORE-OFF-GRID.sh"
#!/usr/bin/env bash
# 1-Command Offline Restore from DEV-MAN-OFF-GRID-MASTER Kit
set -euo pipefail

KIT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
DEST_ROOT="${1:-$HOME/DEV-MAN-Restored}"

echo "=== [1/4] Verifying Kit Dual-SHA-256 Integrity ==="
(cd "$KIT_DIR" && sha256sum -c SHA256SUMS.txt --quiet)
echo "  SHA-256 verification: 100% PASS"

echo "=== [2/4] Restoring Git Repositories into $DEST_ROOT ==="
mkdir -p "$DEST_ROOT"
for b in "$KIT_DIR/git-bundles"/*.bundle; do
  [ -f "$b" ] || continue
  name="$(basename "$b" .bundle)"
  target="$DEST_ROOT/$name"
  if [ -d "$target/.git" ]; then
    echo "  [SKIP] $target already exists"
  else
    git clone "$b" "$target"
    echo "  [RESTORED] $target"
  fi
done

echo "=== [3/4] Copying Portable DEV-OPS Releases ==="
mkdir -p "$HOME/Applications"
ARCH="$(uname -m)"
if [ "$ARCH" = "x86_64" ] && [ -f "$KIT_DIR/DEV-OPS-Release/DEV-OPS-x86_64.AppImage" ]; then
  install -m 0755 "$KIT_DIR/DEV-OPS-Release/DEV-OPS-x86_64.AppImage" "$HOME/Applications/DEV-OPS-x86_64.AppImage"
  echo "  Installed $HOME/Applications/DEV-OPS-x86_64.AppImage"
elif [ "$ARCH" = "aarch64" ] && [ -f "$KIT_DIR/DEV-OPS-Release/DEV-OPS-aarch64.AppImage" ]; then
  install -m 0755 "$KIT_DIR/DEV-OPS-Release/DEV-OPS-aarch64.AppImage" "$HOME/Applications/DEV-OPS-aarch64.AppImage"
  echo "  Installed $HOME/Applications/DEV-OPS-aarch64.AppImage"
fi

echo "=== [4/4] Next Steps ==="
echo "  - Run: bash \"$DEST_ROOT/DEV-MAN/scripts/install-dev-ops-deps.sh\""
echo "  - Build Open DEV-MAN: cd \"$DEST_ROOT/DEV-MAN\" && bash scripts/devman.sh build --release && bash scripts/devman.sh run --desktop"
echo "  - Docs are in: $KIT_DIR/docs/"
RESTORE_EOF
chmod 0755 "$STAGE/RESTORE-OFF-GRID.sh"

echo "=== [5/6] Generating Dual-SHA-256 Kit Manifest & Verifying Private Local MCU-Flash Dumps ==="
(
  cd "$STAGE"
  find . -type f ! -name 'SHA256SUMS.txt' ! -name 'MANIFEST-SHA256.txt' | sed 's|^\./||' | LC_ALL=C sort | xargs -d '\n' -r sha256sum > SHA256SUMS.txt
  sha256sum SHA256SUMS.txt > MANIFEST-SHA256.txt
  sha256sum -c SHA256SUMS.txt --quiet
  sha256sum -c MANIFEST-SHA256.txt --quiet
)

mkdir -p "$(dirname "$OUT_DIR")"
rm -rf "$OUT_DIR"
mv "$STAGE" "$OUT_DIR"
chmod -R a+rX "$OUT_DIR"

# Private local-only MCU-Flash factory backup verification (stays strictly on local NVMe, never added to kit!)
MCU_VERIFIED=0
MCU_TOTAL=0
if [ -d "$MCU_FLASH_DIR" ]; then
  PRIVATE_REPORT="$MCU_FLASH_DIR/MCU-FLASH-INTEGRITY-RECEIPT.txt"
  {
    echo "# Private Local-Only MCU Factory Flash Verification ($(date -u +%Y-%m-%dT%H:%M:%SZ))"
    echo "# Stored strictly on local NVMe — never published publicly."
    for sf in "$MCU_FLASH_DIR"/*.sha256; do
      [ -f "$sf" ] || continue
      MCU_TOTAL=$((MCU_TOTAL + 1))
      if (cd "$MCU_FLASH_DIR" && sha256sum -c "$(basename "$sf")" >/dev/null 2>&1); then
        MCU_VERIFIED=$((MCU_VERIFIED + 1))
        echo "OK: $(cat "$sf")"
      else
        echo "FAIL: $(basename "$sf")"
      fi
    done
  } > "$PRIVATE_REPORT"
  chmod 0600 "$PRIVATE_REPORT"
  echo "  Private NVMe MCU-Flash dumps verified: $MCU_VERIFIED/$MCU_TOTAL OK ($PRIVATE_REPORT)"
fi

echo "=== [6/6] Checking for Mounted Removable USB Drives (Excluding NVMe) ==="
USB_SYNCED=0
while read -r dev tran rm_flag mnt; do
  if [ "$tran" = "usb" ] && [ -n "$mnt" ] && [ -d "$mnt" ] && [ -w "$mnt" ]; then
    echo "  Syncing DEV-MAN-OFF-GRID-MASTER to removable USB mount: $mnt ($dev)"
    mkdir -p "$mnt/DEV-MAN-OFF-GRID-MASTER"
    rsync -a --delete "$OUT_DIR/" "$mnt/DEV-MAN-OFF-GRID-MASTER/"
    (cd "$mnt/DEV-MAN-OFF-GRID-MASTER" && sha256sum -c SHA256SUMS.txt --quiet && sha256sum -c MANIFEST-SHA256.txt --quiet)
    USB_SYNCED=$((USB_SYNCED + 1))
  fi
done < <(lsblk -rnpo NAME,TRAN,RM,MOUNTPOINT 2>/dev/null | awk '$2=="usb" && $4!=""')

FILE_COUNT="$(wc -l < "$OUT_DIR/SHA256SUMS.txt")"
KIT_SIZE="$(du -sh "$OUT_DIR" | awk '{print $1}')"
MANIFEST_HASH="$(awk '{print $1}' "$OUT_DIR/MANIFEST-SHA256.txt")"
echo "OFFGRID_KIT_READY path=$OUT_DIR files=$FILE_COUNT size=$KIT_SIZE manifest_sha256=$MANIFEST_HASH mcu_flash_ok=${MCU_VERIFIED}/${MCU_TOTAL} usb_synced=$USB_SYNCED"
