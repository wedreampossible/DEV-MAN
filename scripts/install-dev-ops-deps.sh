#!/usr/bin/env bash
# Idempotent DEV-OPS Full Hardware, SDR, Packet, GPS & MCU Toolchain Installer
# Supports x86_64 Ubuntu/Kubuntu (DEV-BRAIN / DEV-HEART) and aarch64 Debian/Raspberry Pi OS (DEV-NODE).
set -euo pipefail

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd -P)"
ARCH="$(uname -m)"
TARGET_USER="${USER:-$(id -un)}"
UDEV_SRC="$REPO_ROOT/tools/dev-ops/packaging/android/assets/drivers/99-devnode-rf-lab.rules"
BLACKLIST_SRC="$REPO_ROOT/tools/dev-ops/packaging/android/assets/drivers/blacklist-rtlsdr-v4.conf"
SKIP_APT=0
SKIP_MCU=0

for arg in "$@"; do
  case "$arg" in
    --skip-apt) SKIP_APT=1 ;;
    --skip-mcu) SKIP_MCU=1 ;;
  esac
done

echo "=== [DEV-OPS] Starting toolchain parity setup for $TARGET_USER ($ARCH) ==="

# ------------------------------------------------------------------
# 1. Consolidated System Packages + udev Rules (at most 1 pkexec OK)
# ------------------------------------------------------------------
if [ "$SKIP_APT" = "0" ] && command -v apt-get >/dev/null 2>&1; then
  DESIRED_PKGS=(
    python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-venv python3-serial
    gqrx-sdr cubicsdr inspectrum rtl-sdr rtl-433 multimon-ng sox libsox-fmt-all
    readsb direwolf tshark tcpdump iw aircrack-ng gpsd gpsd-clients python3-gps
    bluez-tools espeak-ng speech-dispatcher squashfs-tools jq sqlite3
  )
  MISSING_PKGS=()
  for pkg in "${DESIRED_PKGS[@]}"; do
    st="$(dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null || true)"
    if [ "$st" != "install ok installed" ]; then
      cand="$(apt-cache policy "$pkg" 2>/dev/null | awk '/Candidate:/ {print $2}')"
      if [ -n "$cand" ] && [ "$cand" != "(none)" ]; then
        MISSING_PKGS+=("$pkg")
      fi
    fi
  done

  NEEDS_ROOT=0
  if [ "${#MISSING_PKGS[@]}" -gt 0 ]; then NEEDS_ROOT=1; fi
  if [ ! -f /etc/udev/rules.d/99-devops-rf-lab.rules ]; then NEEDS_ROOT=1; fi
  if [ ! -f /etc/modprobe.d/blacklist-rtlsdr-v4.conf ] && [ -f "$BLACKLIST_SRC" ]; then NEEDS_ROOT=1; fi
  if ! id -nG "$TARGET_USER" 2>/dev/null | tr ' ' '\n' | grep -qx dialout; then NEEDS_ROOT=1; fi

  if [ "$NEEDS_ROOT" = "1" ]; then
    ROOT_SCRIPT="$(mktemp /tmp/devops-root-setup-XXXXXX.sh)"
    trap 'rm -f "$ROOT_SCRIPT"' EXIT
    {
      echo '#!/usr/bin/env bash'
      echo 'set -euo pipefail'
      echo 'export DEBIAN_FRONTEND=noninteractive'
      if [ "${#MISSING_PKGS[@]}" -gt 0 ]; then
        echo 'echo "wireshark-common wireshark-common/install-setuid boolean true" | debconf-set-selections || true'
        echo 'apt-get update -qq || true'
        printf 'apt-get install -y --no-install-recommends'
        for p in "${MISSING_PKGS[@]}"; do printf ' %q' "$p"; done
        echo ''
        echo 'systemctl disable --now readsb.service 2>/dev/null || true'
      fi
      if [ -f "$UDEV_SRC" ]; then
        printf 'install -m 0644 %q /etc/udev/rules.d/99-devops-rf-lab.rules\n' "$UDEV_SRC"
      fi
      if [ -f "$BLACKLIST_SRC" ]; then
        printf 'install -m 0644 %q /etc/modprobe.d/blacklist-rtlsdr-v4.conf\n' "$BLACKLIST_SRC"
      fi
      printf 'usermod -aG dialout,plugdev,wireshark %q 2>/dev/null || true\n' "$TARGET_USER"
      echo 'udevadm control --reload-rules || true'
      echo 'udevadm trigger --subsystem-match=usb --subsystem-match=tty --subsystem-match=bluetooth || true'
      echo 'rfkill unblock bluetooth 2>/dev/null || true'
      echo 'echo "[DEV-OPS] System packages & 99-devops-rf-lab.rules installed."'
    } > "$ROOT_SCRIPT"
    chmod 0755 "$ROOT_SCRIPT"

    echo "[DEV-OPS] Installing ${#MISSING_PKGS[@]} missing system package(s) + 99-devops-rf-lab.rules..."
    if [ "$(id -u)" -eq 0 ]; then
      /bin/bash "$ROOT_SCRIPT"
    elif sudo -n true 2>/dev/null; then
      sudo -n /bin/bash "$ROOT_SCRIPT"
    elif command -v pkexec >/dev/null 2>&1; then
      XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" \
      DISPLAY="${DISPLAY:-:0}" \
      WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}" \
      DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}" \
        pkexec /bin/bash "$ROOT_SCRIPT"
    else
      echo "[DEV-OPS] Warning: no root helper (sudo -n / pkexec) available; skipping apt/udev step." >&2
    fi
  else
    echo "[DEV-OPS] All system RF/SDR/Packet/GPS packages & udev rules are already installed."
  fi
fi

# ------------------------------------------------------------------
# 2. Userspace Python MCU Venv (esptool, meshtastic, pyserial, mpremote)
# ------------------------------------------------------------------
if [ "$SKIP_MCU" = "0" ]; then
  VENV_DIR="$HOME/.local/share/dev-ops/rf-venv"
  mkdir -p "$HOME/.local/share/dev-ops" "$HOME/.local/bin"

  WAN_OK=0
  if curl -fsSI --max-time 5 https://pypi.org >/dev/null 2>&1; then
    WAN_OK=1
  fi

  if [ ! -x "$VENV_DIR/bin/python3" ]; then
    python3 -m venv "$VENV_DIR"
  fi
  if [ "$WAN_OK" = "1" ]; then
    if [ ! -x "$VENV_DIR/bin/esptool" ] && [ ! -x "$VENV_DIR/bin/esptool.py" ] || [ ! -x "$VENV_DIR/bin/meshtastic" ] || [ ! -x "$VENV_DIR/bin/mpremote" ]; then
      echo "[DEV-OPS] Installing esptool, meshtastic, pyserial, mpremote into $VENV_DIR..."
      "$VENV_DIR/bin/pip" install --quiet --upgrade pip
      "$VENV_DIR/bin/pip" install --quiet esptool meshtastic pyserial mpremote
    fi
  else
    echo "[DEV-OPS] WAN offline — preserving existing Python MCU venv at $VENV_DIR."
  fi

  for tool in esptool esptool.py meshtastic mpremote; do
    if [ -x "$VENV_DIR/bin/$tool" ]; then
      ln -sfn "$VENV_DIR/bin/$tool" "$HOME/.local/bin/$tool"
    fi
  done
  if [ ! -e "$HOME/.local/bin/esptool" ] && [ -x "$VENV_DIR/bin/esptool.py" ]; then
    ln -sfn "$VENV_DIR/bin/esptool.py" "$HOME/.local/bin/esptool"
  fi

  # ------------------------------------------------------------------
  # 3. Native arduino-cli + Espressif esp32:esp32 3.x Core & Libraries
  # ------------------------------------------------------------------
  ARDUINO_CLI="$HOME/.local/bin/arduino-cli"
  if [ ! -x "$ARDUINO_CLI" ] && [ "$WAN_OK" = "1" ]; then
    case "$ARCH" in
      x86_64|amd64) A_ARCH="Linux_64bit" ;;
      aarch64|arm64) A_ARCH="Linux_ARM64" ;;
      *) A_ARCH="" ;;
    esac
    if [ -n "$A_ARCH" ]; then
      echo "[DEV-OPS] Installing native arduino-cli ($A_ARCH) into $ARDUINO_CLI..."
      TMP_A="$(mktemp -d)"
      curl -fsSL "https://downloads.arduino.cc/arduino-cli/arduino-cli_latest_${A_ARCH}.tar.gz" -o "$TMP_A/acli.tar.gz"
      tar -xzf "$TMP_A/acli.tar.gz" -C "$TMP_A" arduino-cli
      install -m 0755 "$TMP_A/arduino-cli" "$ARDUINO_CLI"
      rm -rf "$TMP_A"
    fi
  fi

  if [ -x "$ARDUINO_CLI" ] && [ "$WAN_OK" = "1" ]; then
    "$ARDUINO_CLI" config init --overwrite >/dev/null 2>&1 || true
    "$ARDUINO_CLI" config add board_manager.additional_urls \
      https://espressif.github.io/arduino-esp32/package_esp32_index.json >/dev/null 2>&1 || true
    if ! "$ARDUINO_CLI" core list 2>/dev/null | grep -q '^esp32:esp32'; then
      echo "[DEV-OPS] Installing Espressif esp32:esp32 core via arduino-cli..."
      "$ARDUINO_CLI" core update-index
      "$ARDUINO_CLI" core install esp32:esp32
    fi
    INSTALLED_LIBS="$("$ARDUINO_CLI" lib list 2>/dev/null || true)"
    for lib in "RadioLib" "U8g2" "Adafruit SSD1306" "LovyanGFX" "TFT_eSPI" "TinyGPSPlus" "ArduinoJson"; do
      if ! printf '%s\n' "$INSTALLED_LIBS" | grep -qi "^${lib}"; then
        echo "[DEV-OPS] Installing Arduino library: $lib..."
        "$ARDUINO_CLI" lib install "$lib" >/dev/null 2>&1 || true
      fi
    done
  fi
fi

# ------------------------------------------------------------------
# 4. Wire DEV-OPS CLI Symlinks & Standalone Desktop Launcher
# ------------------------------------------------------------------
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.config/dev-node"
ln -sfn "$REPO_ROOT/tools/dev-ops/backend/field_ops.py" "$HOME/.local/bin/dev-ops"
ln -sfn "$REPO_ROOT/tools/dev-ops/backend/field_ops_gui.py" "$HOME/.local/bin/dev-ops-gui"
ln -sfn "$REPO_ROOT/tools/dev-ops/backend/field_ops.py" "$HOME/.local/bin/devnode-field"
ln -sfn "$REPO_ROOT/tools/dev-ops/backend/field_ops_gui.py" "$HOME/.local/bin/devnode-field-gui"
if [ -f "$REPO_ROOT/tools/dev-ops/scripts/build-offgrid-kit.sh" ]; then
  chmod 0755 "$REPO_ROOT/tools/dev-ops/scripts/build-offgrid-kit.sh"
  ln -sfn "$REPO_ROOT/tools/dev-ops/scripts/build-offgrid-kit.sh" "$HOME/.local/bin/dev-ops-offgrid-kit"
fi

echo "=== [DEV-OPS] Toolchain parity setup complete! ==="
