#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
PROJ="$SCRIPT_DIR"
SDK="${ANDROID_HOME:-$HOME/.local/share/android-sdk}"
if [ ! -d "$SDK/build-tools" ] && [ -d "$HOME/DEV-NODE/Toolchains/android-sdk" ]; then
  SDK="$HOME/DEV-NODE/Toolchains/android-sdk"
fi
BUILD_TOOLS_DIR="$SDK/build-tools/35.0.0"
if [ -f "$SDK/platforms/android-34/android.jar" ]; then
  ANDROID_JAR="$SDK/platforms/android-34/android.jar"
else
  ANDROID_JAR="$SDK/platforms/android-35/android.jar"
fi
D8_JAR="$BUILD_TOOLS_DIR/lib/d8.jar"
AAPT2_BIN="$(command -v aapt2 || echo "$BUILD_TOOLS_DIR/aapt2")"
ZIPALIGN_BIN="$(command -v zipalign || echo "$BUILD_TOOLS_DIR/zipalign")"
APKSIGNER_BIN="$(command -v apksigner || echo "$BUILD_TOOLS_DIR/apksigner")"
BUILD="$PROJ/build"
RELEASE_DIR="${DEV_OPS_RELEASE_DIR:-$HOME/DEV-NODE/DEV-OPS-Release}"
COMPAT_DIR="$HOME/DEV-NODE/Field-Ops-USB-Release"
KEYSTORE="$HOME/.config/dev-node/fieldops-release.jks"

rm -rf "$BUILD"
mkdir -p "$BUILD/compiled_res" "$BUILD/gen" "$BUILD/classes" "$BUILD/dex" "$PROJ/assets/drivers" "$RELEASE_DIR" "$HOME/.config/dev-node"

echo "=== [1/6] Staging bundled Linux/NetHunter firmware & udev rules into APK assets ==="
for src in \
  /lib/firmware/ath9k_htc/htc_9271-1.4.0.fw \
  /lib/firmware/rtl_bt/rtl8761bu_fw.bin \
  /lib/firmware/rtl_bt/rtl8761bu_config.bin \
  /etc/udev/rules.d/99-devnode-rf-lab.rules \
  /etc/modprobe.d/blacklist-rtlsdr-v4.conf; do
  if [ -f "$src" ]; then
    cp -f "$src" "$PROJ/assets/drivers/"
  fi
done
if [ -f /lib/firmware/ath9k_htc/htc_9271-1.4.0.fw ]; then
  cp -f /lib/firmware/ath9k_htc/htc_9271-1.4.0.fw "$PROJ/assets/drivers/htc_9271.fw"
fi
ls -lh "$PROJ/assets/drivers/"

echo "=== [2/6] Compiling Android resources & linking assets with aapt2 ==="
"$AAPT2_BIN" compile --dir "$PROJ/res" -o "$BUILD/compiled_res/res.zip"
"$AAPT2_BIN" link \
  -I "$ANDROID_JAR" \
  --manifest "$PROJ/AndroidManifest.xml" \
  -A "$PROJ/assets" \
  --java "$BUILD/gen" \
  --min-sdk-version 26 \
  --target-sdk-version 34 \
  -o "$BUILD/unaligned.apk" \
  "$BUILD/compiled_res/res.zip"

echo "=== [3/6] Compiling Java sources (OpenJDK 21 -> Android API 34) ==="
find "$PROJ/src" "$BUILD/gen" -name "*.java" > "$BUILD/sources.txt"
/usr/bin/javac \
  --release 11 \
  -encoding UTF-8 \
  -classpath "$ANDROID_JAR" \
  -d "$BUILD/classes" \
  @"$BUILD/sources.txt"

echo "=== [4/6] Dexing bytecode with Google D8 (build-tools 35.0.0) ==="
find "$BUILD/classes" -name "*.class" > "$BUILD/classes.txt"
/usr/bin/java -cp "$D8_JAR" com.android.tools.r8.D8 \
  --release \
  --min-api 26 \
  --lib "$ANDROID_JAR" \
  --output "$BUILD/dex" \
  @"$BUILD/classes.txt"

(cd "$BUILD/dex" && zip -q -u "$BUILD/unaligned.apk" classes.dex)

echo "=== [5/6] Page-aligning (zipalign -p 4) & signing v1/v2/v3 APK ==="
"$ZIPALIGN_BIN" -p -f 4 "$BUILD/unaligned.apk" "$BUILD/aligned.apk"

if [ ! -f "$KEYSTORE" ]; then
  /usr/bin/keytool -genkeypair \
    -keystore "$KEYSTORE" \
    -storepass "devnode-fieldops-local" \
    -keypass "devnode-fieldops-local" \
    -alias "fieldops" \
    -keyalg RSA \
    -keysize 2048 \
    -validity 10000 \
    -dname "CN=DEV-OPS, OU=RF Lab, O=DEV-MAN, L=Lab, ST=WA, C=US"
  chmod 0600 "$KEYSTORE"
fi

rm -f "$RELEASE_DIR/DEV-NODE-Field-Ops-NetHunter-OTG.apk" "$RELEASE_DIR/DEV-NODE-Field-Ops-NetHunter.apk" "$RELEASE_DIR/"*.apk.idsig
OUT_APK="$RELEASE_DIR/DEV-OPS-NetHunter.apk"
"$APKSIGNER_BIN" sign \
  --ks "$KEYSTORE" \
  --ks-key-alias "fieldops" \
  --ks-pass "pass:devnode-fieldops-local" \
  --key-pass "pass:devnode-fieldops-local" \
  --v1-signing-enabled true \
  --v2-signing-enabled true \
  --v3-signing-enabled true \
  --out "$OUT_APK" \
  "$BUILD/aligned.apk"
rm -f "$OUT_APK.idsig"

echo "=== [6/6] Verifying signed Android APK signature, manifest & bundled assets ==="
"$APKSIGNER_BIN" verify --verbose "$OUT_APK"
"$AAPT2_BIN" dump badging "$OUT_APK" | sed -n '1,20p' || true
unzip -l "$OUT_APK"
ls -lh "$OUT_APK"
mkdir -p "$COMPAT_DIR"
ln -sfn "$OUT_APK" "$COMPAT_DIR/DEV-NODE-Field-Ops-NetHunter.apk"
sha256sum "$OUT_APK"
