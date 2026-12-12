package org.devman.fieldops;

import android.content.Context;
import android.content.res.AssetManager;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

/**
 * Rooted OnePlus & Kali NetHunter Kernel / Chroot RF & Driver Provisioner Bridge.
 *
 * Capabilities:
 *   - Detects root (`su`) + Kali NetHunter chroot (`/data/local/nhsystem/kali-arm64`, `kalifs`, etc.)
 *   - Extracts bundled open-source kernel firmware blobs (`htc_9271-1.4.0.fw` for AR9271 ath9k_htc,
 *     `rtl8761bu_fw.bin` + `rtl8761bu_config.bin` for TP-Link Bluetooth 5.3 Long-Range) and installs
 *     them safely via a systemless Magisk / KernelSU / APatch module (`/data/adb/modules/devnode_rf_firmware`)
 *     plus `/lib/firmware` & NetHunter chroot!
 *   - Unbinds `dvb_usb_rtl28xxu` so RTL-SDR Blog V4 (0bda:2838) works cleanly.
 *   - Controls dedicated `wlan1` (`ath9k_htc`) passive 802.11 monitor mode (leaving OnePlus `wlan0` 100% untouched!).
 *   - Runs RTL-SDR Blog V4 `rtl_power`, `rtl_433`, `rtl_adsb`, `rtl_biast`, and `rtl_tcp` via NetHunter/Termux.
 */
public final class NetHunterRootBridge {

    private static final String[] CHROOT_CANDIDATES = new String[]{
            "/data/local/nhsystem/kali-arm64",
            "/data/local/nhsystem/kalifs",
            "/data/local/nhsystem/kali-armhf",
            "/data/local/kali-arm64"
    };

    public static boolean isRootAvailableQuick() {
        boolean suBinaryPresent = false;
        for (String p : new String[]{"/system/bin/su", "/system/xbin/su", "/sbin/su", "/debug_ramdisk/su", "/data/adb/ksu/bin/su", "/data/adb/ap/bin/su"}) {
            if (new File(p).exists()) {
                suBinaryPresent = true;
                break;
            }
        }
        if (!suBinaryPresent) return false;
        String res = execRoot("id -u", 2);
        return "0".equals(res.trim());
    }

    public static String detectChrootPath() {
        for (String c : CHROOT_CANDIDATES) {
            if (new File(c, "usr/bin").isDirectory()) {
                return c;
            }
        }
        if (!isRootAvailableQuick()) return null;
        String probed = execRoot("for d in /data/local/nhsystem/kali* /data/local/nhsystem/kalifs; do [ -d \"$d/usr/bin\" ] && echo \"$d\" && break; done", 3).trim();
        if (probed.isEmpty()) return null;
        String first = probed.split("\\r?\\n")[0].trim();
        return first.startsWith("/data/local/") ? first : null;
    }

    public static String execRoot(String shellCmd, int timeoutSec) {
        Process proc = null;
        try {
            proc = new ProcessBuilder("su", "-c", shellCmd)
                    .redirectErrorStream(true)
                    .start();
            StringBuilder sb = new StringBuilder();
            try (BufferedReader br = new BufferedReader(new InputStreamReader(proc.getInputStream(), StandardCharsets.UTF_8))) {
                long deadline = System.currentTimeMillis() + Math.max(2, timeoutSec) * 1000L;
                char[] buf = new char[1024];
                while (System.currentTimeMillis() < deadline) {
                    if (br.ready()) {
                        int n = br.read(buf);
                        if (n < 0) break;
                        sb.append(buf, 0, n);
                    } else {
                        try {
                            proc.exitValue();
                            // Process exited; drain remainder
                            int n;
                            while (br.ready() && (n = br.read(buf)) > 0) {
                                sb.append(buf, 0, n);
                            }
                            break;
                        } catch (IllegalThreadStateException running) {
                            Thread.sleep(60);
                        }
                    }
                }
            }
            return sb.toString().trim();
        } catch (Exception exc) {
            return "Root exec unavailable: " + exc.getMessage();
        } finally {
            if (proc != null) {
                try {
                    proc.destroy();
                } catch (Exception ignored) {
                }
            }
        }
    }

    public static String execNetHunterOrRoot(String cmd, int timeoutSec) {
        String chroot = detectChrootPath();
        if (chroot != null && !chroot.isEmpty()) {
            String escaped = cmd.replace("'", "'\"'\"'");
            String wrapped = "if command -v bootkali_bash >/dev/null 2>&1; then "
                    + "bootkali_bash -c '" + escaped + "'; "
                    + "else "
                    + "chroot '" + chroot + "' /bin/bash -lc 'export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin; " + escaped + "'; "
                    + "fi";
            return execRoot(wrapped, timeoutSec);
        }
        // Termux fallback if installed alongside root
        String termuxPrefix = "/data/data/com.termux/files/usr/bin";
        return execRoot("export PATH=" + termuxPrefix + ":/system/bin:/system/xbin:$PATH; " + cmd, timeoutSec);
    }

    public static String auditKernelAndDrivers() {
        String script = "echo '=== KERNEL & ROOT ==='; uname -a; id; "
                + "echo ''; echo '=== LOADED RF / USB / SDR / BT KERNEL DRIVERS ==='; "
                + "lsmod 2>/dev/null | grep -iE 'ath9k|rtlsdr|rtl28|cdc_acm|ch34|cp210|ftdi|btusb|mac80211|802154' || echo '(Built-in to monolithic NetHunter kernel — checking /sys/bus/usb/drivers)'; "
                + "ls /sys/bus/usb/drivers 2>/dev/null | grep -iE 'ath9k|cdc_acm|ch34|cp210|ftdi|btusb|usbserial' || true; "
                + "echo ''; echo '=== FIRMWARE BLOBS (/lib/firmware & /vendor/firmware & /system/etc/firmware) ==='; "
                + "for f in htc_9271.fw ath9k_htc/htc_9271-1.4.0.fw rtl_bt/rtl8761bu_fw.bin; do "
                + "  for base in /lib/firmware /vendor/firmware /system/etc/firmware /data/local/devnode-firmware /data/adb/modules/devnode_rf_firmware/system/etc/firmware; do "
                + "    [ -f \"$base/$f\" ] && echo \"FOUND: $base/$f\"; "
                + "  done; "
                + "done; "
                + "echo ''; echo '=== CORE RF & NETWORK BINARIES (iw, ip, hciconfig) ==='; "
                + "for b in iw ip hciconfig rfkill tshark tcpdump rtl_tcp; do "
                + "  command -v $b 2>/dev/null || true; "
                + "done; "
                + "echo ''; echo '=== LIVE INTERFACES & OTG PORTS ==='; "
                + "ip -br link 2>/dev/null | grep -E 'wlan|eth|rndis' || true; "
                + "hciconfig -a 2>/dev/null | head -n 16 || true; "
                + "ls -la /dev/ttyACM* /dev/ttyUSB* /sys/class/bluetooth/hci* 2>/dev/null || echo 'No external ttyACM/ttyUSB currently attached'; "
                + "echo ''; echo '=== KALI NETHUNTER CHROOT TOOLS ==='; "
                + "for d in /data/local/nhsystem/kali* /data/local/nhsystem/kalifs; do [ -d \"$d\" ] && echo \"Chroot: $d\"; done";
        String rootReport = execRoot(script, 10);
        String nhTools = execNetHunterOrRoot("which iw ip hciconfig btmgmt rtl_test rtl_power rtl_433 rtl_fm rtl_tcp readsb tshark meshtastic esptool 2>/dev/null || true", 8);
        return rootReport + "\n\n=== NETHUNTER / CHROOT RF BINARIES ===\n" + nhTools;
    }

    /**
     * Extracts bundled firmware blobs from APK assets (`assets/drivers/*`) and installs:
     *   1. Systemless Magisk / KernelSU / APatch module `/data/adb/modules/devnode_rf_firmware`
     *      (safe on modern A/B OnePlus devices — zero /system dm-verity corruption!)
     *   2. Direct `/lib/firmware` inside Kali NetHunter chroot + kernel `firmware_class` custom search path!
     *   3. Unbinds `dvb_usb_rtl28xxu` so RTL-SDR Blog V4 works immediately, loads USB/RF modules,
     *      and unblocks `rfkill` for TP-Link Bluetooth 5.3 (`hci1`)!
     */
    public static String installBundledFirmwareAndLoadDrivers(Context ctx) {
        File stageDir = new File(ctx.getCacheDir(), "bundled_drivers");
        if (!stageDir.exists()) stageDir.mkdirs();

        String[] bundled = new String[]{
                "htc_9271-1.4.0.fw",
                "rtl8761bu_fw.bin",
                "rtl8761bu_config.bin",
                "99-devnode-rf-lab.rules",
                "blacklist-rtlsdr-v4.conf"
        };
        AssetManager am = ctx.getAssets();
        int extracted = 0;
        for (String name : bundled) {
            try (InputStream in = am.open("drivers/" + name);
                 OutputStream out = new FileOutputStream(new File(stageDir, name))) {
                byte[] buf = new byte[8192];
                int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                extracted++;
            } catch (Exception ignored) {
            }
        }

        String src = stageDir.getAbsolutePath();
        String installCmd = "set -e; "
                + "MOD=/data/adb/modules/devnode_rf_firmware; "
                + "FW_LIVE=/data/local/devnode-firmware; "
                + "mkdir -p \"$FW_LIVE/ath9k_htc\" \"$FW_LIVE/rtl_bt\"; "
                + "cp -f '" + src + "/htc_9271-1.4.0.fw' \"$FW_LIVE/ath9k_htc/htc_9271-1.4.0.fw\" 2>/dev/null || true; "
                + "cp -f '" + src + "/htc_9271-1.4.0.fw' \"$FW_LIVE/htc_9271.fw\" 2>/dev/null || true; "
                + "cp -f '" + src + "/rtl8761bu_fw.bin' \"$FW_LIVE/rtl_bt/rtl8761bu_fw.bin\" 2>/dev/null || true; "
                + "cp -f '" + src + "/rtl8761bu_config.bin' \"$FW_LIVE/rtl_bt/rtl8761bu_config.bin\" 2>/dev/null || true; "
                + "chmod -R 0755 \"$FW_LIVE\"; "
                // Point Linux kernel firmware_class loader directly at /data/local/devnode-firmware immediately (no reboot needed!)
                + "if [ -w /sys/module/firmware_class/parameters/path ]; then echo -n \"$FW_LIVE\" > /sys/module/firmware_class/parameters/path; fi; "
                // Populate /lib/firmware/htc_9271.fw and NetHunter chroot /lib/firmware/htc_9271.fw when writable
                + "for fwroot in /lib/firmware /data/local/nhsystem/kali-arm64/lib/firmware /data/local/nhsystem/kalifs/lib/firmware; do "
                + "  if [ -d \"$fwroot\" ] && [ -w \"$fwroot\" ]; then "
                + "    mkdir -p \"$fwroot/ath9k_htc\" \"$fwroot/rtl_bt\" 2>/dev/null || true; "
                + "    cp -f \"$FW_LIVE/htc_9271.fw\" \"$fwroot/htc_9271.fw\" 2>/dev/null || true; "
                + "    cp -f \"$FW_LIVE/ath9k_htc/htc_9271-1.4.0.fw\" \"$fwroot/ath9k_htc/htc_9271-1.4.0.fw\" 2>/dev/null || true; "
                + "    cp -f \"$FW_LIVE/rtl_bt/\"* \"$fwroot/rtl_bt/\" 2>/dev/null || true; "
                + "  fi; "
                + "done; "
                // Also install persistent systemless Magisk / KernelSU / APatch module if /data/adb/modules exists
                + "if [ -d /data/adb ]; then "
                + "  mkdir -p \"$MOD/system/etc/firmware/ath9k_htc\" \"$MOD/system/etc/firmware/rtl_bt\"; "
                + "  cp -rf \"$FW_LIVE/\"* \"$MOD/system/etc/firmware/\"; "
                + "  printf 'id=devnode_rf_firmware\\nname=DEV-NODE RF Lab Firmware (AR9271 + BT 5.3)\\nversion=v2.0\\nversionCode=200\\nauthor=DEV-NODE\\ndescription=Systemless firmware for AR9271 ath9k_htc and TP-Link RTL8761BUV BT 5.3\\n' > \"$MOD/module.prop\"; "
                + "fi; "
                // Unbind conflicting DVB-T driver if holding RTL-SDR Blog V4 (0bda:2838)
                + "for b in /sys/bus/usb/drivers/dvb_usb_rtl28xxu/[0-9]*; do [ -e \"$b\" ] && basename \"$b\" > /sys/bus/usb/drivers/dvb_usb_rtl28xxu/unbind || true; done; "
                // Probe NetHunter kernel modules if modular
                + "for m in cdc_acm ch341 cp210x ftdi_sio ath9k_htc btusb; do modprobe $m 2>/dev/null || true; done; "
                + "rfkill unblock bluetooth 2>/dev/null || true; "
                + "chmod 0666 /dev/ttyACM* /dev/ttyUSB* 2>/dev/null || true; "
                + "chmod -R 0666 /dev/bus/usb/*/* 2>/dev/null || true; "
                + "echo 'BUNDLED_FIRMWARE_AND_KERNEL_DRIVERS_ACTIVE (extracted=" + extracted + ")'; "
                + "ls -lh \"$FW_LIVE/ath9k_htc\" \"$FW_LIVE/rtl_bt\"";

        return execRoot(installCmd, 15);
    }

    public static String installNetHunterChrootPackages() {
        String cmd = "export DEBIAN_FRONTEND=noninteractive; "
                + "apt-get update -q && apt-get install -y "
                + "rtl-sdr rtl-433 readsb multimon-ng direwolf sox tshark iw wireless-tools "
                + "bluez bluez-tools gpsd-clients firmware-ath9k-htc firmware-realtek python3-pip python3-serial && "
                + "pip3 install --break-system-packages --upgrade meshtastic esptool || true; "
                + "echo 'NETHUNTER_CHROOT_RF_STACK_READY'";
        return execNetHunterOrRoot(cmd, 180);
    }

    public static String queryKernelSerial(String command, String expectSubstr, int waitSec) {
        String sendPart = (command != null && !command.isEmpty())
                ? "printf '%s\\n' '" + command.replace("'", "") + "' > \"$P\"; "
                : "";
        String sh = "for P in /dev/ttyACM0 /dev/ttyACM1 /dev/ttyUSB0; do "
                + "  if [ -c \"$P\" ]; then "
                + "    stty -F \"$P\" 115200 raw -echo -hupcl 2>/dev/null || true; "
                + "    " + sendPart
                + "    timeout " + Math.max(2, waitSec) + " head -n 12 \"$P\" 2>/dev/null && break; "
                + "  fi; "
                + "done";
        String out = execRoot(sh, waitSec + 3);
        for (String ln : out.split("\\r?\\n")) {
            String s = ln.trim();
            if (s.startsWith("{") && s.endsWith("}")) {
                if (expectSubstr == null || expectSubstr.isEmpty() || s.contains(expectSubstr)) {
                    return s;
                }
            }
        }
        return out;
    }

    public static String enableAr9271PassiveMonitorAndSweep(int channel, int durationSec) {
        // Strictly target external wlan1 (ath9k_htc) ONLY — NEVER touch OnePlus built-in wlan0!
        String cmd = "if [ ! -d /sys/class/net/wlan1 ]; then echo 'AR9271 wlan1 not present.'; exit 1; fi; "
                + "ip link set wlan1 down 2>/dev/null || true; "
                + "iw dev wlan1 set type monitor 2>/dev/null || iwconfig wlan1 mode monitor 2>/dev/null || true; "
                + "ip link set wlan1 up; "
                + "iw dev wlan1 set channel " + Math.max(1, Math.min(13, channel)) + " 2>/dev/null || true; "
                + "iw dev wlan1 info; "
                + "if command -v tshark >/dev/null 2>&1; then "
                + "  tshark -i wlan1 -a duration:" + Math.max(3, durationSec) + " -Y 'wlan.fc.type == 0' -T fields -e wlan.fc.type_subtype -e wlan.sa -e wlan.ssid 2>/dev/null | head -n 45; "
                + "elif command -v tcpdump >/dev/null 2>&1; then "
                + "  timeout " + Math.max(3, durationSec) + " tcpdump -I -i wlan1 -n -c 35 type mgt 2>&1 || true; "
                + "fi";
        return execNetHunterOrRoot(cmd, durationSec + 8);
    }

    public static String runRtlSdrCommand(String mode, double freqMhz) {
        long freqHz = Math.round(freqMhz * 1_000_000.0);
        switch (mode) {
            case "adsb":
                return execNetHunterOrRoot("if command -v readsb >/dev/null 2>&1; then timeout 8 readsb --device-type rtlsdr --net-only 2>&1 | tail -n 25; else timeout 8 rtl_adsb 2>&1 | head -n 30; fi", 12);
            case "ism433":
                return execNetHunterOrRoot("timeout 10 rtl_433 -f 433.92M -f 915M -H 4 -F json 2>&1 | tail -n 25", 14);
            case "aprs":
                return execNetHunterOrRoot("timeout 9 bash -lc 'rtl_fm -M fm -f 144.39M -s 22050 - | multimon-ng -t raw -a AFSK1200 -a EAS /dev/stdin' 2>&1 | tail -n 25", 13);
            case "biast_on":
                return execNetHunterOrRoot("rtl_biast -b 1 2>&1", 6);
            case "biast_off":
                return execNetHunterOrRoot("rtl_biast -b 0 2>&1", 6);
            case "rtltcp":
                return execNetHunterOrRoot("nohup rtl_tcp -a 127.0.0.1 -p 1234 >/tmp/rtltcp.log 2>&1 & sleep 1; cat /tmp/rtltcp.log", 6);
            case "audio":
                return execNetHunterOrRoot(String.format(Locale.US, "pkill -f rtl_fm 2>/dev/null || true; nohup bash -lc 'rtl_fm -M wbfm -f %d | play -q -r 32k -t raw -e s -b 16 -c 1 -' >/tmp/sdr_audio.log 2>&1 & sleep 1; echo 'Streaming %.3f MHz via NetHunter SoX'", freqHz, freqMhz), 6);
            case "stop":
                return execNetHunterOrRoot("pkill -f 'rtl_fm|rtl_tcp|rtl_power|rtl_433' 2>/dev/null || true; echo 'Released RTL-SDR Blog V4'", 5);
            default:
                return execNetHunterOrRoot("rtl_test -t 2>&1 | head -n 20", 7);
        }
    }

    public static String runRtlPowerSweep(double startMhz, double stopMhz, String step) {
        String cmd = String.format(Locale.US,
                "rm -f /tmp/nh_spec.csv; rtl_power -f %.2fM:%.2fM:%s -1 /tmp/nh_spec.csv >/dev/null 2>&1 && cat /tmp/nh_spec.csv",
                startMhz, stopMhz, step);
        return execNetHunterOrRoot(cmd, 15);
    }

    public static String scanExternalBt53Hci1() {
        String cmd = "rfkill unblock bluetooth 2>/dev/null || true; "
                + "hciconfig hci1 up 2>/dev/null || true; "
                + "hciconfig -a hci1 2>/dev/null || true; "
                + "timeout 6 bluetoothctl --timeout 5 scan on 2>/dev/null | tail -n 35 || true";
        return execNetHunterOrRoot(cmd, 10);
    }

    public static String runMeshtasticCliFallback(String sendText, long destNum) {
        String destArg = (destNum == 0xFFFFFFFFL) ? "^all" : String.format(Locale.US, "!%08x", destNum);
        if (sendText != null && !sendText.isEmpty()) {
            String safe = sendText.replace("'", "");
            return execNetHunterOrRoot("meshtastic --sendtext '" + safe + "' --dest '" + destArg + "' --ack 2>&1", 22);
        }
        return execNetHunterOrRoot("meshtastic --nodes 2>&1", 15);
    }
}
