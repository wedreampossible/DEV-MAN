#!/usr/bin/env bash
set -euo pipefail

# Keep signing variables out of the compiler, tests and unsigned builds.
export -n DEV_APP_KS_PASS DEV_APP_KEY_PASS DEV_APP_KEYSTORE DEV_APP_KEY_ALIAS

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJ="$SCRIPT_DIR"

SDK="${ANDROID_HOME:-}"
for cand in "$SDK" "$HOME/Android/Sdk" "$HOME/.local/share/android-sdk" "$HOME/DEV-NODE/Toolchains/android-sdk"; do
  if [ -n "$cand" ] && [ -d "$cand/build-tools" ]; then
    SDK="$cand"
    break
  fi
done
if [ -z "$SDK" ] || [ ! -d "$SDK/build-tools" ]; then
  echo "Android SDK build-tools not found" >&2
  exit 1
fi

BUILD_TOOLS_DIR="$(find "$SDK/build-tools" -mindepth 1 -maxdepth 1 -type d | sort -V | tail -n 1)"
ANDROID_JAR="$(find "$SDK/platforms" -name "android.jar" | sort -V | tail -n 1)"
if [ -z "$BUILD_TOOLS_DIR" ] || [ ! -f "$ANDROID_JAR" ]; then
  echo "Missing build-tools or android.jar under $SDK" >&2
  exit 1
fi

if [ -x "$HOME/.local/share/jdk-21/bin/javac" ]; then
  JAVA_BIN="$HOME/.local/share/jdk-21/bin/java"
  JAVAC_BIN="$HOME/.local/share/jdk-21/bin/javac"
  export JAVA_HOME="$HOME/.local/share/jdk-21"
  export PATH="$JAVA_HOME/bin:$PATH"
else
  JAVA_BIN="$(command -v java)"
  JAVAC_BIN="$(command -v javac)"
fi

D8_JAR="$BUILD_TOOLS_DIR/lib/d8.jar"
AAPT2_BIN="${BUILD_TOOLS_DIR}/aapt2"
ZIPALIGN_BIN="${BUILD_TOOLS_DIR}/zipalign"
APKSIGNER_BIN="${BUILD_TOOLS_DIR}/apksigner"

umask 077
mkdir -p "$HOME/.cache/devman"
BUILD="$(mktemp -d "$HOME/.cache/devman/dev-app.XXXXXXXX")"
echo "Private build directory: $BUILD"
RELEASE_DIR="${DEV_OPS_RELEASE_DIR:-$HOME/DEV-NODE/DEV-OPS-Release}"
COMPAT_DIR="$HOME/DEV-NODE/Field-Ops-USB-Release"
if [ -f "$HOME/.config/devman/android-signing/fieldops-release.jks" ]; then
  KEYSTORE="$HOME/.config/devman/android-signing/fieldops-release.jks"
else
  KEYSTORE="$HOME/.config/dev-node/fieldops-release.jks"
fi

mkdir -p "$BUILD/compiled_res" "$BUILD/gen" "$BUILD/classes" "$BUILD/test_classes" "$BUILD/dex" "$BUILD/staged_assets/drivers"

echo "=== [0/6] Running JVM Unit Tests (EndpointSettingsTest + DevRouterUpdaterTest) ==="
"$JAVAC_BIN" --release 11 -encoding UTF-8 -d "$BUILD/test_classes" \
  "$PROJ/src/org/devman/fieldops/EndpointSettings.java" \
  "$PROJ/src/org/devman/fieldops/DevRouterUpdater.java" \
  "$PROJ/tests/EndpointSettingsTest.java" \
  "$PROJ/tests/DevRouterUpdaterTest.java"
"$JAVA_BIN" -cp "$BUILD/test_classes" org.devman.fieldops.EndpointSettingsTest
"$JAVA_BIN" -cp "$BUILD/test_classes" org.devman.fieldops.DevRouterUpdaterTest

echo "=== [1/6] Staging the source-controlled application assets ==="
if [[ -d "$PROJ/assets" ]]; then
  git -C "$PROJ" ls-files -z -- assets | while IFS= read -r -d '' asset; do
    [[ -f "$PROJ/$asset" && ! -L "$PROJ/$asset" ]] || exit 1
    install -D -m 0600 "$PROJ/$asset" "$BUILD/staged_assets/${asset#assets/}"
  done
fi

# Keep private endpoint defaults out of source control and unsigned test artifacts.
if [[ "${1:-}" != "--unsigned" && -f "$HOME/.config/devman/fleet-local-overrides.json" ]]; then
  python3 - "$HOME/.config/devman/fleet-local-overrides.json" "$BUILD/staged_assets/fleet-defaults.json" <<'PYOVR'
import json, sys
from pathlib import Path
import os, stat
p = Path(sys.argv[1])
st = p.lstat()
if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o600:
    raise SystemExit("Private fleet defaults must be owner-only.")
src = json.loads(p.read_text(encoding="utf-8"))
nas_ts = src.get("dev_nas_ts_fqdn", "")
nas_ts_ip = src.get("dev_nas_ts_ip", "") or (src.get("dev_nas", {}) or {}).get("tailscale_ip", "")
nas_ip = src.get("dev_nas_lan_ip", "")
out = {
    "rf_lab_lan_url": src.get("rf_lab_lan_url", ""),
    "rf_lab_lte_url": src.get("rf_lab_lte_url", ""),
    "dad_ollama_lan_url": src.get("dad_ollama_lan_url", ""),
    "dad_ollama_lte_url": src.get("dad_ollama_lte_url", ""),
    "son_ollama_lan_url": src.get("son_ollama_lan_url", ""),
    "dev_nas_bridge_url": f"http://{nas_ip}:18445" if nas_ip else (f"https://{nas_ts}:18445" if nas_ts else ""),
    "dev_nas_lan_url": f"http://{nas_ip}:18445" if nas_ip else "",
    "dev_nas_lte_url": f"https://{nas_ts}:18445" if nas_ts else "",
    "dev_nas_ts_http_url": f"http://{nas_ts_ip}:18445" if nas_ts_ip else "",
    "aurga_cloud_lan_url": src.get("aurga_cloud_lan_url", ""),
    "aurga_cloud_lte_url": src.get("aurga_cloud_lte_url", ""),
    "aurga_stream_lan_endpoint": src.get("aurga_stream_lan_endpoint", ""),
    "aurga_stream_lte_endpoint": src.get("aurga_stream_lte_endpoint", ""),
    "update_hub_lan_url": src.get("update_hub_lan_url", ""),
    "update_hub_lte_url": src.get("update_hub_lte_url", ""),
    "update_hub_ts_http_url": src.get("update_hub_ts_http_url", ""),
    "browser_kvm_lan_url": (src.get("browser_kvm_lan_url", "") + ("?touch=1" if src.get("browser_kvm_lan_url", "") and "?" not in src.get("browser_kvm_lan_url", "") else "")),
    "browser_kvm_lte_url": (src.get("browser_kvm_lte_url", "") + ("?touch=1" if src.get("browser_kvm_lte_url", "") and "?" not in src.get("browser_kvm_lte_url", "") else "")),
}
Path(sys.argv[2]).write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
print("Injected untracked build-time fleet-defaults.json from local 0600 overrides.")
PYOVR
fi

echo "=== [2/6] Compiling Android resources & linking assets with aapt2 ==="
"$AAPT2_BIN" compile --dir "$PROJ/res" -o "$BUILD/compiled_res/res.zip"
"$AAPT2_BIN" link \
  -I "$ANDROID_JAR" \
  --manifest "$PROJ/AndroidManifest.xml" \
  -A "$BUILD/staged_assets" \
  --java "$BUILD/gen" \
  --min-sdk-version 26 \
  --target-sdk-version 34 \
  -o "$BUILD/unaligned.apk" \
  "$BUILD/compiled_res/res.zip"

echo "=== [3/6] Compiling Java sources -> Android API ==="
find "$PROJ/src" "$BUILD/gen" -name "*.java" > "$BUILD/sources.txt"
"$JAVAC_BIN" \
  --release 11 \
  -encoding UTF-8 \
  -classpath "$ANDROID_JAR" \
  -d "$BUILD/classes" \
  @"$BUILD/sources.txt"

echo "=== [4/6] Dexing bytecode with Google D8 ==="
find "$BUILD/classes" -name "*.class" > "$BUILD/classes.txt"
"$JAVA_BIN" -cp "$D8_JAR" com.android.tools.r8.D8 \
  --release \
  --min-api 26 \
  --lib "$ANDROID_JAR" \
  --output "$BUILD/dex" \
  @"$BUILD/classes.txt"

python3 - "$BUILD/unaligned.apk" "$BUILD/dex/classes.dex" <<'PYZIP'
import sys, zipfile
with zipfile.ZipFile(sys.argv[1], "a") as zf:
    zf.write(sys.argv[2], "classes.dex", compress_type=zipfile.ZIP_DEFLATED)
PYZIP

echo "=== [5/6] Aligning DEV-APP.apk ==="
"$ZIPALIGN_BIN" -p -f 4 "$BUILD/unaligned.apk" "$BUILD/aligned.apk"

if [[ "${1:-}" == "--unsigned" ]]; then
  echo "Unsigned test artifact only: $BUILD/aligned.apk"
  exit 0
fi
# Sign with a complete environment or a private data file. Never source it.
# DEV_APP_KS_PASS is required. DEV_APP_KEY_PASS defaults to the same value.
# Optional DEV_APP_KEYSTORE and DEV_APP_KEY_ALIAS override the release defaults.
sign_release() (
  export DEV_APP_KS_PASS DEV_APP_KEY_PASS DEV_APP_KEYSTORE DEV_APP_KEY_ALIAS
  exec /usr/bin/python3 -I -B - "$@" <<'PY_SIGN'
import os
import re
import stat
import sys

STORE = "DEV_APP_KS_PASS"
KEY = "DEV_APP_KEY_PASS"
PATH_KEY = "DEV_APP_KEYSTORE"
ALIAS = "DEV_APP_KEY_ALIAS"
FIELDS = (STORE, KEY, PATH_KEY, ALIAS)
MAX_BYTES = 16384


def read_private_file():
    # Resolve each component without following links, then inspect the open file.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    home = os.environ["HOME"]
    if not os.path.isabs(home) or os.path.realpath(home) != home:
        raise ValueError
    directory = os.open(home, flags)
    try:
        for component in (".config", "devman"):
            child = os.open(component, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open("android-signing.env", os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK,
                     dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600
                or not 0 < info.st_size <= MAX_BYTES):
            raise ValueError
        data = stream.read(MAX_BYTES + 1)
        if len(data) != info.st_size:
            raise ValueError
    values = {}
    for raw in data.decode("utf-8").split("\n"):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        name, sep, value = line.removeprefix("export ").partition("=")
        if not sep or name not in FIELDS or name in values or not value:
            raise ValueError
        if value[0] in ("'", '"'):
            if len(value) < 2 or value[-1] != value[0] or value[0] in value[1:-1]:
                raise ValueError
            value = value[1:-1]
        elif any(char.isspace() or char in ("'", '"') for char in value):
            raise ValueError
        values[name] = value
    return values


try:
    supplied = {name: os.environ[name] for name in FIELDS if name in os.environ}
    values = supplied if STORE in supplied or KEY in supplied else {**read_private_file(), **supplied}
    if STORE not in values or any(not v or not v.isprintable() for v in values.values()):
        raise ValueError
    args = sys.argv[1:]
    path_index = args.index("--ks") + 1
    alias_index = args.index("--ks-key-alias") + 1
    path = values.get(PATH_KEY, args[path_index])
    if path.startswith("~/"):
        path = os.environ["HOME"] + path[1:]
    if not os.path.isabs(path) or path != os.path.realpath(path):
        raise ValueError
    info = os.lstat(path)
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_size
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600):
        raise ValueError
    alias = values.get(ALIAS, args[alias_index])
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", alias):
        raise ValueError
    args[path_index], args[alias_index] = path, alias
    env = os.environ.copy()
    env[STORE] = values[STORE]
    env[KEY] = values.get(KEY, values[STORE])
    os.execve(args[0], args, env)
except (IndexError, KeyError, OSError, ValueError):
    raise SystemExit("Cannot sign. Check signer, alias and private 0600 keystore and signing settings.") from None
PY_SIGN
)
mkdir -p "$RELEASE_DIR"
OUT_APK="$BUILD/DEV-APP.apk"
sign_release "$APKSIGNER_BIN" sign \
  --ks "$KEYSTORE" \
  --ks-key-alias "fieldops" \
  --ks-pass env:DEV_APP_KS_PASS \
  --key-pass env:DEV_APP_KEY_PASS \
  --v1-signing-enabled true \
  --v2-signing-enabled true \
  --v3-signing-enabled true \
  --out "$OUT_APK" \
  "$BUILD/aligned.apk"
echo "=== [6/6] Verifying signed DEV-APP.apk signature & manifest ==="
"$APKSIGNER_BIN" verify --verbose "$OUT_APK"
"$AAPT2_BIN" dump badging "$OUT_APK" | grep -E "package:|application-label:" || true
install -m 0600 "$OUT_APK" "$RELEASE_DIR/DEV-APP.apk"
OUT_APK="$RELEASE_DIR/DEV-APP.apk"
ln -sfn "$OUT_APK" "$RELEASE_DIR/DEV-OPS-NetHunter.apk"
ls -lh "$OUT_APK"
mkdir -p "$COMPAT_DIR"
ln -sfn "$OUT_APK" "$COMPAT_DIR/DEV-NODE-Field-Ops-NetHunter.apk"
sha256sum "$OUT_APK"
