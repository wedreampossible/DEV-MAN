#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
REPO_ROOT="$(CDPATH= cd -- "$SCRIPT_DIR/../.." && pwd -P)"
DIST_DIR="$SCRIPT_DIR/dist"
PKG_VERSION="$(awk '/^Version:/ {print $2}' "$SCRIPT_DIR/debian/control")"
PKG_NAME="devman-workstation-setup_${PKG_VERSION}_all.deb"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT

python3 -m py_compile "$SCRIPT_DIR/wizard.py"
desktop-file-validate "$SCRIPT_DIR/devman-workstation-setup.desktop"

mkdir -p \
  "$STAGE/DEBIAN" \
  "$STAGE/usr/bin" \
  "$STAGE/usr/lib/devman-workstation-setup" \
  "$STAGE/usr/share/applications" \
  "$STAGE/usr/share/icons/hicolor/256x256/apps" \
  "$STAGE/usr/share/doc/devman-workstation-setup"

install -m 0644 "$SCRIPT_DIR/debian/control" "$STAGE/DEBIAN/control"
install -m 0755 "$SCRIPT_DIR/debian/postinst" "$STAGE/DEBIAN/postinst"
install -m 0755 "$SCRIPT_DIR/devman-workstation-setup" "$STAGE/usr/bin/devman-workstation-setup"
install -m 0755 "$SCRIPT_DIR/wizard.py" "$STAGE/usr/lib/devman-workstation-setup/wizard.py"
install -m 0644 "$SCRIPT_DIR/devman-workstation-setup.desktop" "$STAGE/usr/share/applications/devman-workstation-setup.desktop"
install -m 0644 "$REPO_ROOT/apps/desktop/src-tauri/icons/icon.png" "$STAGE/usr/share/icons/hicolor/256x256/apps/devman-workstation-setup.png"
install -m 0644 "$SCRIPT_DIR/README-3-CLICKS.txt" "$STAGE/usr/share/doc/devman-workstation-setup/README-3-CLICKS.txt"

mkdir -p "$DIST_DIR"
# Ensure every directory in the .deb has clean 0755 permissions (never 0700 or 0775!)
find "$STAGE" -type d -exec chmod 0755 {} +
dpkg-deb --root-owner-group --build "$STAGE" "$DIST_DIR/$PKG_NAME"
(cd "$DIST_DIR" && sha256sum "$PKG_NAME" > "$PKG_NAME.sha256")
mkdir -p "$REPO_ROOT/dist/workstation-setup"
cp -f "$DIST_DIR/$PKG_NAME" "$DIST_DIR/$PKG_NAME.sha256" "$REPO_ROOT/dist/workstation-setup/"

echo "=== dpkg-deb --info ==="
dpkg-deb --info "$DIST_DIR/$PKG_NAME"
echo "=== dpkg-deb --contents ==="
dpkg-deb --contents "$DIST_DIR/$PKG_NAME"
echo "=== SHA-256 ==="
cat "$DIST_DIR/$PKG_NAME.sha256"
