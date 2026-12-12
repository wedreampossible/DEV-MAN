#!/usr/bin/env bash
# Reproducible DEV-OPS AppImage & Android NetHunter APK packager.
# Produces DEV-OPS-x86_64.AppImage, DEV-OPS-aarch64.AppImage, and DEV-OPS-NetHunter.apk
# in DEV-OPS-Release/ with compatibility symlinks in Field-Ops-USB-Release/.
set -euo pipefail

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd -P)"
ARCH="$(uname -m)"
TOOLS_SRC="$REPO_ROOT/tools/dev-ops/backend"
RELEASE_DIR="${DEV_OPS_RELEASE_DIR:-$HOME/DEV-NODE-Field-Data/DEV-OPS-Release}"
COMPAT_DIR="${DEV_OPS_COMPAT_DIR:-$HOME/DEV-NODE-Field-Data/Field-Ops-USB-Release}"

mkdir -p "$RELEASE_DIR" "$COMPAT_DIR"

if [ "$ARCH" = "x86_64" ]; then
  WORK="$HOME/DEV-NODE-Remote-Builds/DEV-OPS-AppImage"
  APPDIR="$WORK/AppDir-x86_64"
  rm -rf "$APPDIR"
  mkdir -p \
    "$APPDIR/usr/share/devnode-field-ops/tools" \
    "$APPDIR/usr/share/devnode-field-ops/drivers" \
    "$APPDIR/usr/bin" \
    "$APPDIR/usr/share/applications" \
    "$APPDIR/usr/share/icons/hicolor/scalable/apps"

  for f in devops_config.py field_ops_gui.py field_ops.py sdr_ops.py lora_setup.py cyd_marauder.py remote_bridge.py web_ui.py; do
    if [ -f "$TOOLS_SRC/$f" ]; then
      install -m 0755 "$TOOLS_SRC/$f" "$APPDIR/usr/share/devnode-field-ops/tools/$f"
    fi
  done

  if [ -f "$REPO_ROOT/tools/dev-ops/packaging/android/assets/drivers/99-devnode-rf-lab.rules" ]; then
    install -m 0644 "$REPO_ROOT/tools/dev-ops/packaging/android/assets/drivers/99-devnode-rf-lab.rules" \
      "$APPDIR/usr/share/devnode-field-ops/drivers/99-devops-rf-lab.rules"
  fi

  cat <<'EOF' > "$APPDIR/AppRun"
#!/usr/bin/env bash
set -euo pipefail
HERE="$(dirname "$(readlink -f "${0}")")"
APP_SHARE="$HERE/usr/share/devnode-field-ops"
unset LD_LIBRARY_PATH PYTHONHOME GTK_PATH GTK_EXE_PREFIX GDK_PIXBUF_MODULE_FILE GDK_PIXBUF_MODULEDIR GI_TYPELIB_PATH || true
export GDK_BACKEND="${GDK_BACKEND:-wayland,x11}"
export PYTHONPATH="$APP_SHARE/tools"
export PATH="$HERE/usr/bin:$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:$PATH"
case "${1:-}" in
  --check-env)
    /usr/bin/python3 -c "import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk; print('DEV_OPS_ENV_OK GTK', Gtk.get_major_version(), Gtk.get_minor_version())"
    exit 0 ;;
  --field-cli)
    shift; exec /usr/bin/python3 "$APP_SHARE/tools/field_ops.py" "$@" ;;
  --sdr-cli)
    shift; exec /usr/bin/python3 "$APP_SHARE/tools/sdr_ops.py" "$@" ;;
  *)
    exec /usr/bin/python3 "$APP_SHARE/tools/field_ops_gui.py" "$@" ;;
esac
EOF
  chmod 0755 "$APPDIR/AppRun"
  cat <<'EOF' > "$APPDIR/usr/bin/dev-ops"
#!/usr/bin/env bash
exec "$(dirname "$(readlink -f "$0")")/../../AppRun" "$@"
EOF
  chmod 0755 "$APPDIR/usr/bin/dev-ops"

  cat <<'EOF' > "$APPDIR/org.devman.DevOps.desktop"
[Desktop Entry]
Type=Application
Name=DEV-OPS
GenericName=Full-Spectrum RF, SDR, LoRa & Defensive Security Workbench
Comment=RTL-SDR Blog V4, 915 MHz LoRa Meshtastic, Bluetooth 5.3, OpenWrt Router & ESP32 Lab
Exec=dev-ops %U
Icon=dev-ops
Terminal=false
Categories=Network;HamRadio;
StartupWMClass=org.devman.DevNodeFieldOps
EOF
  cp -f "$APPDIR/org.devman.DevOps.desktop" "$APPDIR/usr/share/applications/org.devman.DevOps.desktop"

  cat <<'EOF' > "$APPDIR/dev-ops.svg"
<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="0 0 256 256">
  <rect width="256" height="256" rx="44" fill="#0d131c"/>
  <rect x="14" y="14" width="228" height="228" rx="34" fill="#121d2b" stroke="#2b7a71" stroke-width="6"/>
  <circle cx="128" cy="132" r="74" fill="none" stroke="#1f4e4b" stroke-width="5" stroke-dasharray="10 7"/>
  <circle cx="128" cy="132" r="46" fill="none" stroke="#36a895" stroke-width="5"/>
  <circle cx="128" cy="132" r="14" fill="#52e5c7"/>
  <path d="M128 132 L182 82" stroke="#52e5c7" stroke-width="7" stroke-linecap="round"/>
  <circle cx="176" cy="88" r="8" fill="#f6b950"/>
  <text x="128" y="46" text-anchor="middle" font-family="monospace" font-weight="bold" font-size="24" fill="#7df3da">DEV-OPS</text>
  <text x="128" y="228" text-anchor="middle" font-family="monospace" font-weight="bold" font-size="16" fill="#9bb0ca">SDR · LORA · BT5.3</text>
</svg>
EOF
  cp -f "$APPDIR/dev-ops.svg" "$APPDIR/usr/share/icons/hicolor/scalable/apps/dev-ops.svg"
  cp -f "$APPDIR/dev-ops.svg" "$APPDIR/.DirIcon"

  TOOL="$WORK/appimagetool-x86_64.AppImage"
  for cand in "$WORK/appimagetool-x86_64.AppImage" "$HOME/DEV-NODE-Remote-Builds/Field-Ops-AppImage/appimagetool-x86_64.AppImage" "$HOME/DEV-NODE-Remote-Builds/FieldOps-AppImage/appimagetool-x86_64.AppImage"; do
    if [ -x "$cand" ]; then TOOL="$cand"; break; fi
  done
  if [ ! -x "$TOOL" ]; then
    curl -fsSL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
    chmod 0755 "$TOOL"
  fi
  OUT_X64="$RELEASE_DIR/DEV-OPS-x86_64.AppImage"
  rm -f "$OUT_X64"
  ARCH=x86_64 "$TOOL" --appimage-extract-and-run --no-appstream "$APPDIR" "$OUT_X64"
  chmod 0755 "$OUT_X64"
  "$OUT_X64" --appimage-extract-and-run --check-env
  ln -sfn "$OUT_X64" "$COMPAT_DIR/DEV-NODE-Field-Ops-x86_64.AppImage"
  echo "[DEV-OPS] Built x86_64 AppImage: $OUT_X64"
else
  /usr/bin/python3 "$REPO_ROOT/tools/dev-ops/packaging/appimage/build_appimages.py"
fi

echo "=== [DEV-OPS] Updating SHA256SUMS.txt ==="
(cd "$RELEASE_DIR" && sha256sum DEV-OPS-*.* 2>/dev/null > SHA256SUMS.txt && cat SHA256SUMS.txt) || true
