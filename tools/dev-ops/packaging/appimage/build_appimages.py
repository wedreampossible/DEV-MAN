#!/usr/bin/env python3
"""Build portable, host-GLIBC/GTK-unbundled Type-2 AppImages for DEV-OPS:
  1. DEV-OPS-x86_64.AppImage   (built remotely on DEV-BRAIN x86_64 over SSH paired x86_64 host
                                           using official appimagetool-x86_64, pulled back into USB folder)
  2. DEV-OPS-aarch64.AppImage  (built natively on DEV-NODE arm64)

Unbundles host GLIBC / libgtk-3 / libwayland / Mesa / NVIDIA libraries and cleans LD_LIBRARY_PATH
so the AppImage runs cleanly on both Kubuntu 24.04 LTS and Kubuntu 26.04 LTS Wayland & X11.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

HOME = Path.home()
TOOLS_SRC = Path(__file__).resolve().parents[2] / "backend"
if not (TOOLS_SRC / "field_ops_gui.py").is_file():
    TOOLS_SRC = HOME / "DEV-NODE" / "Tools"
RUNTIME_DIR = HOME / "DEV-NODE" / "Toolchains" / "appimage"
BUILD_WORK = HOME / "DEV-NODE" / "Packaging" / "appimage" / "work"
RELEASE_DIR = Path(os.environ.get("DEV_OPS_RELEASE_DIR", str(HOME / "DEV-NODE" / "DEV-OPS-Release")))
COMPAT_DIR = Path(os.environ.get("DEV_OPS_COMPAT_DIR", str(HOME / "DEV-NODE" / "Field-Ops-USB-Release")))
SSH_CONF = HOME / ".ssh" / "devnode_dad.conf"

SVG_ICON = """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect width="256" height="256" rx="44" fill="#0d131c"/>
  <rect x="14" y="14" width="228" height="228" rx="34" fill="#121d2b" stroke="#2b7a71" stroke-width="6"/>
  <circle cx="128" cy="132" r="74" fill="none" stroke="#1f4e4b" stroke-width="5" stroke-dasharray="10 7"/>
  <circle cx="128" cy="132" r="46" fill="none" stroke="#36a895" stroke-width="5"/>
  <circle cx="128" cy="132" r="14" fill="#52e5c7"/>
  <path d="M128 132 L182 82" stroke="#52e5c7" stroke-width="7" stroke-linecap="round"/>
  <circle cx="176" cy="88" r="8" fill="#f6b950"/>
  <text x="128" y="46" text-anchor="middle" font-family="monospace" font-weight="bold" font-size="22" fill="#7df3da">DEV-OPS</text>
  <text x="128" y="228" text-anchor="middle" font-family="monospace" font-weight="bold" font-size="16" fill="#9bb0ca">SDR · LORA · BT5.3</text>
</svg>
"""

DESKTOP_ENTRY = """[Desktop Entry]
Type=Application
Name=DEV-OPS
GenericName=Full-Spectrum RF, SDR, LoRa & Defensive Security Workbench
Comment=RTL-SDR Blog V4, 915 MHz LoRa Meshtastic, Bluetooth 5.3, Monitor Mode & ESP32 Lab
Exec=devnode-field-ops %U
Icon=dev-node-field-ops
Terminal=false
Categories=Network;System;Security;HamRadio;
StartupWMClass=org.devman.DevNodeFieldOps
Keywords=SDR;LoRa;Meshtastic;Bluetooth;WiFi;RTL-SDR;ESP32;
"""

APPRUN_SCRIPT = r"""#!/usr/bin/env bash
set -euo pipefail

HERE="$(dirname "$(readlink -f "${0}")")"
APP_SHARE="$HERE/usr/share/devnode-field-ops"

# Critical for Kubuntu 24.04 & 26.04 KDE Plasma Wayland compatibility:
# Do NOT ship or force bundled GLIBC/GTK/Mesa/Wayland .so libraries; let host /usr/bin/python3
# load native distro GLIBC, GTK3, GObject Introspection, and Wayland/EGL drivers cleanly.
unset LD_LIBRARY_PATH PYTHONHOME GTK_PATH GTK_EXE_PREFIX GDK_PIXBUF_MODULE_FILE GDK_PIXBUF_MODULEDIR GI_TYPELIB_PATH || true
export GDK_BACKEND="${GDK_BACKEND:-wayland,x11}"
export PYTHONPATH="$APP_SHARE/tools"
export PATH="$HERE/usr/bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"

install_kubuntu_integration() {
  echo "[DEV-OPS] Installing Kubuntu desktop launcher, icon, udev drivers & RF tools..."
  mkdir -p "$HOME/Applications" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps" "$HOME/.config/dev-node"

  SRC_IMAGE="${APPIMAGE:-}"
  TARGET_BIN="$HOME/Applications/DEV-NODE-Field-Ops.AppImage"
  if [ -n "$SRC_IMAGE" ] && [ -f "$SRC_IMAGE" ]; then
    cp -f "$SRC_IMAGE" "$TARGET_BIN"
    chmod 0755 "$TARGET_BIN"
  else
    TARGET_BIN="$HERE/AppRun"
  fi

  cp -f "$HERE/dev-node-field-ops.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/dev-node-field-ops.svg"
  if [ -f "$HERE/dev-node-field-ops.png" ]; then
    mkdir -p "$HOME/.local/share/icons"
    cp -f "$HERE/dev-node-field-ops.png" "$HOME/.local/share/icons/dev-node-field-ops.png"
  fi

  cat <<EOF > "$HOME/.local/share/applications/dev-node-field-ops.desktop"
[Desktop Entry]
Type=Application
Name=DEV-OPS
Comment=Full-Spectrum RF, RTL-SDR Blog V4, LoRa Meshtastic, BT 5.3 & ESP32 Workbench
Exec="$TARGET_BIN" --appimage-extract-and-run
Icon=dev-node-field-ops
Terminal=false
Categories=Network;Security;System;HamRadio;
StartupWMClass=org.devman.DevNodeFieldOps
EOF
  chmod 0755 "$HOME/.local/share/applications/dev-node-field-ops.desktop"
  if [ -d "$HOME/Desktop" ]; then
    cp -f "$HOME/.local/share/applications/dev-node-field-ops.desktop" "$HOME/Desktop/dev-node-field-ops.desktop"
    chmod 0755 "$HOME/Desktop/dev-node-field-ops.desktop"
  fi

  if [ "${1:-}" = "--with-drivers" ] || [ "${1:-}" = "--udev-only" ]; then
    DRIVER_SCRIPT="$APP_SHARE/drivers/install-kubuntu-drivers.sh"
    EXTRA_FLAG=""
    if [ "${1:-}" = "--udev-only" ]; then
      EXTRA_FLAG="--udev-only"
    fi
    if command -v pkexec >/dev/null 2>&1; then
      pkexec /bin/bash "$DRIVER_SCRIPT" "$USER" $EXTRA_FLAG
    else
      sudo /bin/bash "$DRIVER_SCRIPT" "$USER" $EXTRA_FLAG
    fi
  fi
  echo "[DEV-OPS] Installed to $TARGET_BIN and Kubuntu Application Menu!"
}

check_first_run_dialout_and_udev() {
  local need_dialout=0
  local need_udev=0
  if ! id -nG 2>/dev/null | tr ' ' '\n' | grep -qx "dialout"; then
    need_dialout=1
  fi
  if [ ! -f /etc/udev/rules.d/99-devnode-rf-lab.rules ]; then
    need_udev=1
  fi
  if [ "$need_dialout" -eq 0 ] && [ "$need_udev" -eq 0 ]; then
    echo "[DEV-OPS] Environment check OK: dialout group active & 99-devnode-rf-lab.rules installed."
    return 0
  fi

  echo "[DEV-OPS] First-run hardware permission check: dialout_missing=$need_dialout udev_rules_missing=$need_udev" >&2
  echo "[DEV-OPS] Tip: Run '$0 --install-udev' or '$0 --install-with-drivers' to grant non-root USB Serial/SDR/LoRa access." >&2

  if [ "${1:-}" = "--check-only" ]; then
    return 0
  fi

  mkdir -p "$HOME/.config/dev-node"
  local stamp="$HOME/.config/dev-node/.appimage_udev_checked"
  if [ ! -f "$stamp" ] && { [ -n "${WAYLAND_DISPLAY:-}" ] || [ -n "${DISPLAY:-}" ]; }; then
    touch "$stamp"
    local umsg="DEV-OPS detected that USB RF udev rules or 'dialout' serial permissions are not yet configured on this Kubuntu PC.\n\nConfigure udev rules & dialout group now (1-click Authorize)?"
    if command -v kdialog >/dev/null 2>&1 && kdialog --yesno "$umsg"; then
      install_kubuntu_integration "--udev-only" || true
    elif command -v zenity >/dev/null 2>&1 && zenity --question --text="$umsg"; then
      install_kubuntu_integration "--udev-only" || true
    fi
  fi
}

case "${1:-}" in
  --install)
    install_kubuntu_integration ""
    exit 0
    ;;
  --install-udev)
    install_kubuntu_integration "--udev-only"
    exit 0
    ;;
  --install-with-drivers|--setup-kubuntu)
    install_kubuntu_integration "--with-drivers"
    exit 0
    ;;
  --check-env)
    check_first_run_dialout_and_udev "--check-only"
    exit 0
    ;;
  --field-cli)
    shift
    exec /usr/bin/python3 "$APP_SHARE/tools/field_ops.py" "$@"
    ;;
  --sdr-cli)
    shift
    exec /usr/bin/python3 "$APP_SHARE/tools/sdr_ops.py" "$@"
    ;;
  --lora-cli)
    shift
    exec /usr/bin/python3 "$APP_SHARE/tools/lora_setup.py" "$@"
    ;;
esac

if [ "${1:-}" != "--smoke-test" ]; then
  check_first_run_dialout_and_udev ""
else
  check_first_run_dialout_and_udev "--check-only"
fi

if ! /usr/bin/python3 -c "import gi; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk" >/dev/null 2>&1; then
  MSG="DEV-OPS requires python3-gi & gir1.2-gtk-3.0 on this Kubuntu system. Install drivers & GTK3 bindings now?"
  if command -v kdialog >/dev/null 2>&1 && kdialog --yesno "$MSG"; then
    install_kubuntu_integration "--with-drivers"
  elif command -v zenity >/dev/null 2>&1 && zenity --question --text="$MSG"; then
    install_kubuntu_integration "--with-drivers"
  else
    echo "$MSG" >&2
    echo "Run: $0 --install-with-drivers" >&2
    exit 1
  fi
fi

exec /usr/bin/python3 "$APP_SHARE/tools/field_ops_gui.py" "$@"
"""

KUBUNTU_DRIVERS_SH = r"""#!/usr/bin/env bash
set -euo pipefail
TARGET_USER="${1:-${SUDO_USER:-$USER}}"
MODE_FLAG="${2:-}"
HERE_DIR="$(dirname "$(readlink -f "$0")")"

if [ "$MODE_FLAG" != "--udev-only" ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q
  apt-get install -y \
    python3-gi python3-gi-cairo gir1.2-gtk-3.0 python3-serial python3-venv \
    rtl-sdr rtl-433 gqrx-sdr cubicsdr inspectrum multimon-ng direwolf sox libsox-fmt-all \
    wireshark tshark iw wireless-tools aircrack-ng gpsd gpsd-clients \
    bluez bluez-tools rfkill firmware-ath9k-htc firmware-atheros firmware-realtek \
    usbutils sqlite3 picocom || true
fi

if [ -d "$HERE_DIR/firmware" ]; then
  mkdir -p /lib/firmware/ath9k_htc /lib/firmware/rtl_bt
  [ -f "$HERE_DIR/firmware/htc_9271-1.4.0.fw" ] && [ ! -f /lib/firmware/ath9k_htc/htc_9271-1.4.0.fw ] && install -m 0644 "$HERE_DIR/firmware/htc_9271-1.4.0.fw" /lib/firmware/ath9k_htc/htc_9271-1.4.0.fw || true
  [ -f "$HERE_DIR/firmware/rtl8761bu_fw.bin" ] && [ ! -f /lib/firmware/rtl_bt/rtl8761bu_fw.bin ] && install -m 0644 "$HERE_DIR/firmware/rtl8761bu_fw.bin" /lib/firmware/rtl_bt/rtl8761bu_fw.bin || true
  [ -f "$HERE_DIR/firmware/rtl8761bu_config.bin" ] && [ ! -f /lib/firmware/rtl_bt/rtl8761bu_config.bin ] && install -m 0644 "$HERE_DIR/firmware/rtl8761bu_config.bin" /lib/firmware/rtl_bt/rtl8761bu_config.bin || true
fi

install -m 0644 "$HERE_DIR/99-devnode-rf-lab.rules" /etc/udev/rules.d/99-devnode-rf-lab.rules
install -m 0644 "$HERE_DIR/blacklist-rtlsdr-v4.conf" /etc/modprobe.d/blacklist-rtlsdr-v4.conf
mkdir -p /etc/NetworkManager/conf.d
install -m 0644 "$HERE_DIR/90-devnode-ar9271-unmanaged.conf" /etc/NetworkManager/conf.d/90-devnode-ar9271-unmanaged.conf
if [ -f "$HERE_DIR/devnode-ar9271-monitor" ]; then
  install -m 0755 "$HERE_DIR/devnode-ar9271-monitor" /usr/local/sbin/devnode-ar9271-monitor
  printf "%s ALL=(root) NOPASSWD: /usr/local/sbin/devnode-ar9271-monitor\n" "$TARGET_USER" > /etc/sudoers.d/90-devnode-ar9271
  chmod 0440 /etc/sudoers.d/90-devnode-ar9271
fi

usermod -aG dialout,plugdev,wireshark "$TARGET_USER" 2>/dev/null || true
udevadm control --reload-rules || true
udevadm trigger --subsystem-match=usb --subsystem-match=tty --subsystem-match=bluetooth || true
rfkill unblock bluetooth || true
echo "[DEV-OPS] Kubuntu drivers, udev rules, RTL-SDR V4 blacklist & AR9271 monitor helper installed!"
"""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def populate_appdir(appdir: Path, arch: str) -> None:
    if appdir.exists():
        shutil.rmtree(appdir)
    tools_dst = appdir / "usr" / "share" / "devnode-field-ops" / "tools"
    drv_dst = appdir / "usr" / "share" / "devnode-field-ops" / "drivers"
    bin_dst = appdir / "usr" / "bin"
    meta_dst = appdir / "usr" / "share" / "metainfo"
    apps_dst = appdir / "usr" / "share" / "applications"
    icon_dst = appdir / "usr" / "share" / "icons" / "hicolor" / "scalable" / "apps"
    for d in (tools_dst, drv_dst, bin_dst, meta_dst, apps_dst, icon_dst):
        d.mkdir(parents=True, exist_ok=True)

    for fname in ("devops_config.py", "field_ops_gui.py", "field_ops.py", "sdr_ops.py", "lora_setup.py", "cyd_marauder.py", "remote_bridge.py", "web_ui.py"):
        src = TOOLS_SRC / fname
        if src.is_file():
            shutil.copy2(src, tools_dst / fname)
            os.chmod(tools_dst / fname, 0o755)

    bk_tool = HOME / ".local" / "bin" / "devnode-mcu-backup"
    if bk_tool.is_file():
        shutil.copy2(bk_tool, bin_dst / "devnode-mcu-backup")
        os.chmod(bin_dst / "devnode-mcu-backup", 0o755)

    launcher_stub = bin_dst / "devnode-field-ops"
    launcher_stub.write_text("#!/usr/bin/env bash\nexec \"$(dirname \"$(readlink -f \"$0\")\")/../../AppRun\" \"$@\"\n", encoding="utf-8")
    launcher_stub.chmod(0o755)

    for sys_src, dst_name in (
        (Path("/etc/udev/rules.d/99-devnode-rf-lab.rules"), "99-devnode-rf-lab.rules"),
        (Path("/etc/modprobe.d/blacklist-rtlsdr-v4.conf"), "blacklist-rtlsdr-v4.conf"),
        (Path("/etc/NetworkManager/conf.d/90-devnode-ar9271-unmanaged.conf"), "90-devnode-ar9271-unmanaged.conf"),
        (Path("/usr/local/sbin/devnode-ar9271-monitor"), "devnode-ar9271-monitor"),
    ):
        if sys_src.is_file():
            shutil.copy2(sys_src, drv_dst / dst_name)

    fw_dst = drv_dst / "firmware"
    fw_dst.mkdir(parents=True, exist_ok=True)
    for fw_src in (
        Path("/lib/firmware/ath9k_htc/htc_9271-1.4.0.fw"),
        Path("/lib/firmware/rtl_bt/rtl8761bu_fw.bin"),
        Path("/lib/firmware/rtl_bt/rtl8761bu_config.bin"),
    ):
        if fw_src.is_file():
            shutil.copy2(fw_src, fw_dst / fw_src.name)

    inst_sh = drv_dst / "install-kubuntu-drivers.sh"
    inst_sh.write_text(KUBUNTU_DRIVERS_SH, encoding="utf-8")
    inst_sh.chmod(0o755)

    apprun = appdir / "AppRun"
    apprun.write_text(APPRUN_SCRIPT, encoding="utf-8")
    apprun.chmod(0o755)

    desktop_txt = DESKTOP_ENTRY + f"X-AppImage-Arch={arch}\nX-AppImage-Version=2.3.0\n"
    (appdir / "org.devman.DevNodeFieldOps.desktop").write_text(desktop_txt, encoding="utf-8")
    (apps_dst / "org.devman.DevNodeFieldOps.desktop").write_text(desktop_txt, encoding="utf-8")

    (appdir / "dev-node-field-ops.svg").write_text(SVG_ICON, encoding="utf-8")
    (icon_dst / "dev-node-field-ops.svg").write_text(SVG_ICON, encoding="utf-8")
    (appdir / ".DirIcon").write_text(SVG_ICON, encoding="utf-8")

    png_src = HOME / ".local" / "share" / "icons" / "dev-node-field-ops.png"
    if png_src.is_file():
        shutil.copy2(png_src, appdir / "dev-node-field-ops.png")

    appdata = """<?xml version="1.0" encoding="UTF-8"?>
<component type="desktop-application">
  <id>org.devman.DevNodeFieldOps</id>
  <metadata_license>CC0-1.0</metadata_license>
  <project_license>MIT</project_license>
  <name>DEV-OPS</name>
  <summary>Full-Spectrum RF, RTL-SDR Blog V4, LoRa Meshtastic, Bluetooth 5.3 &amp; ESP32 Workbench</summary>
  <description><p>Portable Kubuntu &amp; Linux Wayland RF, SDR, 915 MHz LoRa Meshtastic, Bluetooth 5.3 Long-Range, and multi-ESP32 hardware telemetry workbench with dynamic USB auto-detection.</p></description>
  <launchable type="desktop-id">org.devman.DevNodeFieldOps.desktop</launchable>
</component>
"""
    (meta_dst / "org.devman.DevNodeFieldOps.appdata.xml").write_text(appdata, encoding="utf-8")


def build_local_aarch64() -> dict[str, object]:
    appdir = BUILD_WORK / "AppDir-aarch64"
    populate_appdir(appdir, "aarch64")
    sqfs_path = BUILD_WORK / "payload-aarch64.squashfs"
    if sqfs_path.exists():
        sqfs_path.unlink()

    subprocess.run(
        ["mksquashfs", str(appdir), str(sqfs_path), "-root-owned", "-noappend", "-comp", "gzip", "-b", "131072"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    rt = RUNTIME_DIR / "runtime-aarch64"
    out_path = RELEASE_DIR / "DEV-OPS-aarch64.AppImage"
    with out_path.open("wb") as out_f:
        out_f.write(rt.read_bytes())
        out_f.write(sqfs_path.read_bytes())
    out_path.chmod(out_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return {
        "arch": "aarch64",
        "built_on": "DEV-NODE (aarch64)",
        "path": str(out_path),
        "bytes": out_path.stat().st_size,
        "sha256": sha256_file(out_path),
    }


def _pick_dad_alias() -> str:
    env_alias = os.environ.get("DEV_BRAIN_SSH_ALIAS", "").strip()
    if env_alias:
        return env_alias
    for alias in ("dev-brain-lan", "dev-brain-ts"):
        rc = subprocess.run(
            ["ssh", "-F", str(SSH_CONF), "-o", "BatchMode=yes", "-o", "ConnectTimeout=2", alias, "true"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if rc.returncode == 0:
            return alias
    return "dev-brain-ts"


def build_remote_x86_64_on_dad() -> dict[str, object]:
    """Sync AppDir-x86_64 to isolated scratch folder on DEV-BRAIN (paired x86_64 host),
    package natively with official appimagetool-x86_64, verify execution on DEV-BRAIN, and pull back."""
    appdir = BUILD_WORK / "AppDir-x86_64"
    populate_appdir(appdir, "x86_64")

    dad_alias = _pick_dad_alias()
    remote_work = os.environ.get("DEV_OPS_REMOTE_BUILD_DIR", "DEV-NODE-Remote-Builds/DEV-OPS-AppImage").lstrip("~/")
    legacy_work = "$HOME/DEV-NODE-Remote-Builds/Field-Ops-AppImage"
    ssh_cmd = f"ssh -F {SSH_CONF} -o BatchMode=yes"

    subprocess.run(
        ["ssh", "-F", str(SSH_CONF), "-o", "BatchMode=yes", dad_alias, f"mkdir -p ~/{remote_work}/AppDir-x86_64"],
        check=True,
    )
    subprocess.run(
        ["rsync", "-az", "--delete", "-e", ssh_cmd, f"{appdir}/", f"{dad_alias}:{remote_work}/AppDir-x86_64/"],
        check=True,
    )

    remote_script = f"""
set -euo pipefail
cd "$HOME/{remote_work}"
if [ ! -x ./appimagetool-x86_64.AppImage ] && [ -x "{legacy_work}/appimagetool-x86_64.AppImage" ]; then
  cp -f "{legacy_work}/appimagetool-x86_64.AppImage" ./appimagetool-x86_64.AppImage
  chmod +x ./appimagetool-x86_64.AppImage
fi
if [ ! -x ./appimagetool-x86_64.AppImage ]; then
  curl -fsSL -o appimagetool-x86_64.AppImage https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x appimagetool-x86_64.AppImage
fi
rm -f DEV-OPS-x86_64.AppImage
ARCH=x86_64 ./appimagetool-x86_64.AppImage --appimage-extract-and-run --no-appstream AppDir-x86_64 DEV-OPS-x86_64.AppImage
chmod 0755 DEV-OPS-x86_64.AppImage
echo "=== REMOTE x86_64 ELF & EXECUTION SMOKE TEST ON DEV-BRAIN ($(uname -m)) ==="
file DEV-OPS-x86_64.AppImage
./DEV-OPS-x86_64.AppImage --appimage-extract-and-run --check-env
UID_CUR="$(id -u)"
if [ -S "/run/user/$UID_CUR/wayland-0" ]; then
  XDG_RUNTIME_DIR="/run/user/$UID_CUR" WAYLAND_DISPLAY="wayland-0" ./DEV-OPS-x86_64.AppImage --appimage-extract-and-run --smoke-test && echo "REMOTE_WAYLAND_GTK3_SMOKE_TEST_OK"
elif [ -S "/tmp/.X11-unix/X0" ]; then
  DISPLAY=":0" ./DEV-OPS-x86_64.AppImage --appimage-extract-and-run --smoke-test && echo "REMOTE_X11_GTK3_SMOKE_TEST_OK"
else
  /usr/bin/python3 -c "import gi; gi.require_version('Gtk', '3.0'); from gi.repository import Gtk; print('GTK3_BINDINGS_OK', Gtk.get_major_version(), Gtk.get_minor_version())"
fi
./DEV-OPS-x86_64.AppImage --appimage-extract-and-run --field-cli status | head -n 18
sha256sum DEV-OPS-x86_64.AppImage
"""
    proc = subprocess.run(
        ["ssh", "-F", str(SSH_CONF), "-o", "BatchMode=yes", dad_alias, remote_script],
        check=True,
        text=True,
        capture_output=True,
    )
    print(proc.stdout.strip()[-900:])

    out_path = RELEASE_DIR / "DEV-OPS-x86_64.AppImage"
    subprocess.run(
        ["rsync", "-az", "-e", ssh_cmd, f"{dad_alias}:{remote_work}/DEV-OPS-x86_64.AppImage", str(out_path)],
        check=True,
    )
    out_path.chmod(0o755)
    return {
        "arch": "x86_64",
        "built_on": f"DEV-BRAIN ({dad_alias} · x86_64 Ubuntu/Kubuntu 26.04.1 LTS)",
        "path": str(out_path),
        "bytes": out_path.stat().st_size,
        "sha256": sha256_file(out_path),
    }


def main() -> int:
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    COMPAT_DIR.mkdir(parents=True, exist_ok=True)
    BUILD_WORK.mkdir(parents=True, exist_ok=True)
    for old in RELEASE_DIR.glob("*.AppImage"):
        old.unlink()

    res_x64 = build_remote_x86_64_on_dad()
    res_arm = build_local_aarch64()
    for new_name, compat_name in (
        ("DEV-OPS-x86_64.AppImage", "DEV-NODE-Field-Ops-x86_64.AppImage"),
        ("DEV-OPS-aarch64.AppImage", "DEV-NODE-Field-Ops-aarch64.AppImage"),
    ):
        link = COMPAT_DIR / compat_name
        if link.exists() or link.is_symlink():
            link.unlink()
        link.symlink_to(RELEASE_DIR / new_name)
    print(json.dumps([res_x64, res_arm], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
