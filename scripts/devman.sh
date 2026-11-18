#!/usr/bin/env bash
set -euo pipefail

root="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
desktop="$root/apps/desktop"
binary="$root/target/debug/devman-desktop"
desktop_launch=false

fail() {
  local message="$1" status="${2:-1}"
  printf 'DEV-MAN: %s\n' "$message" >&2
  if "$desktop_launch"; then
    if command -v kdialog >/dev/null 2>&1; then
      kdialog --title "DEV-MAN" --error "$message" >/dev/null 2>&1 || true
    elif command -v notify-send >/dev/null 2>&1; then
      notify-send "DEV-MAN" "$message" >/dev/null 2>&1 || true
    fi
  fi
  exit "$status"
}

build() {
  local tool
  for tool in node pnpm cargo rustc pkg-config; do
    command -v "$tool" >/dev/null 2>&1 || fail "Required tool '$tool' is not available. No dependencies were installed."
  done
  [[ -x "$desktop/node_modules/.bin/vite" ]] || fail "Pinned frontend dependencies are missing in $desktop/node_modules. No dependencies were installed."
  pkg-config --exists webkit2gtk-4.1 gtk+-3.0 || fail "WebKitGTK 4.1 or GTK 3 development files are unavailable."
  printf '%s\n' 'Building the DEV-MAN frontend with existing dependencies...'
  (cd "$desktop" && COREPACK_ENABLE_NETWORK=0 npm_config_offline=true pnpm run build) ||
    fail "Frontend build failed. See the error above; no dependencies were installed."
  printf '%s\n' 'Building the DEV-MAN desktop application offline...'
  (cd "$root" && CARGO_NET_OFFLINE=true RUSTUP_AUTO_INSTALL=0 cargo build --locked --offline --target-dir "$root/target" -p devman-desktop) ||
    fail "Desktop build failed. See the Cargo error above; no dependencies were installed."
}

run() {
  [[ -n "${DISPLAY:-}" || -n "${WAYLAND_DISPLAY:-}" ]] || fail "No graphical display is available. Start DEV-MAN from a desktop session."
  [[ -x "$binary" ]] || fail "The desktop executable is missing. Run 'bash $root/scripts/devman.sh' first."
  cd "$root"
  printf '%s\n' 'Launching DEV-MAN...'
  if "$binary"; then
    return 0
  else
    local status=$?
    fail "DEV-MAN exited with status $status. Run 'bash $root/scripts/devman.sh run' in a terminal for details." "$status"
  fi
}

case "${1:-launch}" in
  launch)
    [[ $# -le 1 ]] || fail "Usage: bash scripts/devman.sh [launch|build|run]"
    build
    run
    ;;
  build)
    [[ $# -eq 1 ]] || fail "Usage: bash scripts/devman.sh build"
    build
    ;;
  run)
    if [[ "${2:-}" == "--desktop" && $# -eq 2 ]]; then
      desktop_launch=true
    elif [[ $# -ne 1 ]]; then
      fail "Usage: bash scripts/devman.sh run"
    fi
    run
    ;;
  *)
    fail "Usage: bash scripts/devman.sh [launch|build|run]"
    ;;
esac
