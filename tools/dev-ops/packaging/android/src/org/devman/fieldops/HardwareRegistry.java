package org.devman.fieldops;

import android.content.Context;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbManager;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * Dynamic USB-C OTG & Kali NetHunter Kernel Auto-Detect Registry.
 * Maps attached USB devices (by VID:PID + USB Serial/MAC + NetHunter sysfs interfaces)
 * to all 8 DEV-NODE Field Ops hardware roles so unplugged features automatically grey out.
 */
public final class HardwareRegistry {

    public static final String DEV_RTLSDR_V4    = "rtlsdr_v4";
    public static final String DEV_HELTEC_LORA  = "heltec_lora_v4";
    public static final String DEV_AR9271       = "ar9271";
    public static final String DEV_TPLINK_BT53  = "tplink_bt53";
    public static final String DEV_TDONGLE_S3   = "tdongle_s3";
    public static final String DEV_C5_WIFI6_KIT = "c5_wifi6_kit";
    public static final String DEV_C5_ZERO      = "c5_zero";
    public static final String DEV_ESP32_CYD    = "esp32_cyd";

    public static final class DeviceSlot {
        public final String key;
        public final String title;
        public boolean present;
        public boolean remote;
        public String detail;
        public UsbDevice usbDevice;
        public String kernelNode;

        public DeviceSlot(String key, String title) {
            this.key = key;
            this.title = title;
            this.present = false;
            this.remote = false;
            this.detail = "Unplugged";
        }
    }

    public static final class Snapshot {
        public final Map<String, DeviceSlot> slots = new HashMap<>();
        public final List<UsbDevice> rawUsbDevices = new ArrayList<>();
        public boolean rootAvailable;
        public boolean nethunterChrootAvailable;
        public String kernelRelease = "";
        public int onlineCount = 0;
        public int localOnlineCount = 0;
        public int remoteOnlineCount = 0;
        public boolean remoteBridgeActive = false;
        public String remoteBridgeUrl = "";
        public String remoteRouterSummary = "";
        public String remoteHomeWifiStatus = "";
    }

    public static Snapshot scan(Context ctx, boolean checkRootSysfs) {
        Snapshot snap = new Snapshot();
        snap.slots.put(DEV_RTLSDR_V4,    new DeviceSlot(DEV_RTLSDR_V4,    "1 · RTL-SDR Blog V4"));
        snap.slots.put(DEV_HELTEC_LORA,  new DeviceSlot(DEV_HELTEC_LORA,  "2 · Heltec LoRa V4 915M"));
        snap.slots.put(DEV_AR9271,       new DeviceSlot(DEV_AR9271,       "3 · AR9271 Monitor"));
        snap.slots.put(DEV_TPLINK_BT53,  new DeviceSlot(DEV_TPLINK_BT53,  "4 · TP-Link BT 5.3 LR"));
        snap.slots.put(DEV_TDONGLE_S3,   new DeviceSlot(DEV_TDONGLE_S3,   "5 · LILYGO T-Dongle-S3"));
        snap.slots.put(DEV_C5_WIFI6_KIT, new DeviceSlot(DEV_C5_WIFI6_KIT, "6 · ESP32-C5-WIFI6-KIT"));
        snap.slots.put(DEV_C5_ZERO,      new DeviceSlot(DEV_C5_ZERO,      "7 · ESP32-C5-Zero"));
        snap.slots.put(DEV_ESP32_CYD,    new DeviceSlot(DEV_ESP32_CYD,    "8 · ESP32 CYD 2.8\""));

        UsbManager um = (UsbManager) ctx.getSystemService(Context.USB_SERVICE);
        List<UsbDevice> unassignedEspressif = new ArrayList<>();

        if (um != null) {
            Map<String, UsbDevice> list = um.getDeviceList();
            if (list != null) {
                for (UsbDevice d : list.values()) {
                    snap.rawUsbDevices.add(d);
                    int vid = d.getVendorId();
                    int pid = d.getProductId();
                    String ser = safeUpper(getSafeSerial(um, d));
                    String prod = safeUpper(d.getProductName());

                    if (vid == 0x0BDA && (pid == 0x2838 || pid == 0x2832)) {
                        mark(snap, DEV_RTLSDR_V4, d, "OTG 0bda:" + hex4(pid) + " R828D");
                    } else if (vid == 0x0CF3 && pid == 0x9271) {
                        mark(snap, DEV_AR9271, d, "OTG 0cf3:9271 ath9k_htc");
                    } else if (vid == 0x2357 && pid == 0x0604) {
                        mark(snap, DEV_TPLINK_BT53, d, "OTG 2357:0604 Coded PHY");
                    } else if (vid == 0x1A86 && pid == 0x55D3) {
                        mark(snap, DEV_C5_WIFI6_KIT, d, "OTG CH343 Wi-Fi 6 + BLE 5");
                    } else if (vid == 0x1A86 && pid == 0x7523) {
                        mark(snap, DEV_ESP32_CYD, d, "OTG CH340 Touch Recon");
                    } else if (vid == 0x303A) {
                        if (prod.contains("DONGLE")) {
                            mark(snap, DEV_TDONGLE_S3, d, "OTG CDC-ACM HUD v2.1");
                        } else if (prod.contains("MESHTASTIC") || prod.contains("HELTEC")) {
                            mark(snap, DEV_HELTEC_LORA, d, "OTG Meshtastic 906.875M");
                        } else if (prod.contains("zero") || prod.contains("c5") || prod.contains("zigbee")) {
                            mark(snap, DEV_C5_ZERO, d, "OTG C5-Zero 802.15.4 Zgb");
                        } else {
                            unassignedEspressif.add(d);
                        }
                    } else if (vid == 0x10C4 || vid == 0x0403) {
                        if (!snap.slots.get(DEV_HELTEC_LORA).present) {
                            mark(snap, DEV_HELTEC_LORA, d, "OTG UART Bridge");
                        }
                    }
                }
            }
        }

        // If Android hasn't granted USB permission yet to read iSerialNumber on 303a:1001,
        // assign single plugged-in Espressif OTG dongle to T-Dongle-S3 (primary phone OTG companion)
        // and secondary slots cleanly until permission unlocks exact MAC serials!
        for (UsbDevice d : unassignedEspressif) {
            if (!snap.slots.get(DEV_TDONGLE_S3).present) {
                mark(snap, DEV_TDONGLE_S3, d, "OTG 303a:1001 (Tap to Grant)");
            } else if (!snap.slots.get(DEV_HELTEC_LORA).present) {
                mark(snap, DEV_HELTEC_LORA, d, "OTG 303a:1001 #2 (LoRa)");
            } else if (!snap.slots.get(DEV_C5_ZERO).present) {
                mark(snap, DEV_C5_ZERO, d, "OTG 303a:1001 #3 (C5)");
            }
        }

        // Check Kali NetHunter kernel network/bluetooth/tty nodes
        snap.kernelRelease = System.getProperty("os.version", "Linux");
        if (new File("/sys/class/net/wlan1").exists()) {
            DeviceSlot ar = snap.slots.get(DEV_AR9271);
            ar.present = true;
            ar.kernelNode = "wlan1";
            ar.detail = "NetHunter wlan1 Live";
        }
        if (new File("/sys/class/bluetooth/hci1").exists()) {
            DeviceSlot bt = snap.slots.get(DEV_TPLINK_BT53);
            bt.present = true;
            bt.kernelNode = "hci1";
            bt.detail = "NetHunter hci1 BT 5.3";
        }

        if (checkRootSysfs) {
            snap.rootAvailable = NetHunterRootBridge.isRootAvailableQuick();
            snap.nethunterChrootAvailable = NetHunterRootBridge.detectChrootPath() != null;
        }

        int cnt = 0;
        for (DeviceSlot s : snap.slots.values()) {
            if (s.present) cnt++;
        }
        snap.localOnlineCount = cnt;
        snap.onlineCount = cnt;
        return snap;
    }

    /**
     * Remote bridge probe: tries USB-tethered adb-reverse loopback (http://127.0.0.1:18443)
     * first, then any configured Tailscale/LAN DEV-NODE :18443 bridge URL.
     * Automatically lights up DEV-NODE's 8 live radios and OpenWrt router telemetry!
     */
    public static void mergeRemoteBridge(Snapshot snap, String bridgeBaseUrl) {
        mergeRemoteBridge(snap, bridgeBaseUrl, null);
    }

    public static void mergeRemoteBridge(Snapshot snap, String bridgeBaseUrl, String fallbackBaseUrl) {
        if (snap == null) return;
        List<String> candidates = new ArrayList<>();
        addCandidateUrl(candidates, bridgeBaseUrl);
        addCandidateUrl(candidates, fallbackBaseUrl);
        if (!candidates.contains("http://127.0.0.1:18443")) {
            candidates.add("http://127.0.0.1:18443");
        }
        for (String base : candidates) {
            if (tryMergeBridgeUrl(snap, base)) return;
        }
    }

    private static void addCandidateUrl(List<String> list, String raw) {
        if (raw == null) return;
        String clean = raw.trim();
        while (clean.endsWith("/")) clean = clean.substring(0, clean.length() - 1);
        if (!clean.isEmpty() && !list.contains(clean)) {
            list.add(clean);
        }
    }

    private static boolean tryMergeBridgeUrl(Snapshot snap, String base) {
        HttpURLConnection conn = null;
        try {
            boolean loopback = base.contains("127.0.0.1") || base.contains("localhost");
            conn = (HttpURLConnection) new URL(base + "/dashboard").openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(loopback ? 900 : 4500);
            conn.setReadTimeout(loopback ? 1800 : 6500);
            if (conn.getResponseCode() != 200) return false;
            StringBuilder sb = new StringBuilder();
            try (BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                String ln;
                while ((ln = br.readLine()) != null) sb.append(ln);
            }
            JSONObject root = new JSONObject(sb.toString());
            if (!root.optBoolean("ok", false)) return false;
            JSONObject dash = root.optJSONObject("dashboard");
            if (dash == null) return false;
            JSONObject pres = dash.optJSONObject("presence");
            JSONObject router = dash.optJSONObject("router");
            snap.remoteBridgeActive = true;
            snap.remoteBridgeUrl = base;
            snap.remoteHomeWifiStatus = dash.optString("home_wifi_status", "Safe & Verified");
            if (router != null) {
                snap.remoteRouterSummary = router.optString("summary", router.optString("status_text", ""));
            }

            String[][] mapKeys = new String[][]{
                    {DEV_RTLSDR_V4,    "rtlsdr_v4"},
                    {DEV_HELTEC_LORA,  "heltec_lora_v4"},
                    {DEV_AR9271,       "ar9271"},
                    {DEV_TPLINK_BT53,  "tplink_bt53"},
                    {DEV_TDONGLE_S3,   "lilygo_tdongle_s3"},
                    {DEV_C5_WIFI6_KIT, "esp32_c5_wifi6_kit"},
                    {DEV_C5_ZERO,      "esp32_c5_zero"},
                    {DEV_ESP32_CYD,    "esp32_cyd"}
            };
            int remCnt = 0;
            if (pres != null) {
                for (String[] pair : mapKeys) {
                    DeviceSlot slot = snap.slots.get(pair[0]);
                    JSONObject item = pres.optJSONObject(pair[1]);
                    boolean remPresent = item != null && item.optBoolean("present", false);
                    if (slot != null && !slot.present && remPresent) {
                        slot.present = true;
                        slot.remote = true;
                        slot.detail = "REMOTE · DEV-NODE";
                        remCnt++;
                    }
                }
            }
            snap.remoteOnlineCount = remCnt;
            int total = 0;
            for (DeviceSlot s : snap.slots.values()) {
                if (s.present) total++;
            }
            snap.onlineCount = total;
            return true;
        } catch (Exception ignored) {
            return false;
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    /** Probe Ollama :11434 (configured Tailscale/LAN URL first, fallback URL second, then USB adb-reverse 127.0.0.1:11434). */
    public static String probeOllamaModels(String ollamaBaseUrl) {
        return probeOllamaModels(ollamaBaseUrl, null);
    }

    public static String probeOllamaModels(String ollamaBaseUrl, String fallbackBaseUrl) {
        List<String> candidates = new ArrayList<>();
        addCandidateUrl(candidates, ollamaBaseUrl);
        addCandidateUrl(candidates, fallbackBaseUrl);
        if (!candidates.contains("http://127.0.0.1:11434")) {
            candidates.add("http://127.0.0.1:11434");
        }
        for (String base : candidates) {
            HttpURLConnection conn = null;
            try {
                boolean loopback = base.contains("127.0.0.1") || base.contains("localhost");
                conn = (HttpURLConnection) new URL(base + "/api/tags").openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(loopback ? 800 : 4000);
                conn.setReadTimeout(loopback ? 1600 : 5500);
                if (conn.getResponseCode() != 200) continue;
                StringBuilder sb = new StringBuilder();
                try (BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                    String ln;
                    while ((ln = br.readLine()) != null) sb.append(ln);
                }
                JSONObject root = new JSONObject(sb.toString());
                org.json.JSONArray models = root.optJSONArray("models");
                if (models == null) continue;
                List<String> names = new ArrayList<>();
                for (int i = 0; i < models.length(); i++) {
                    JSONObject m = models.optJSONObject(i);
                    if (m != null && m.has("name")) names.add(m.optString("name"));
                }
                return base + "|" + names.size() + "|" + String.join(", ", names);
            } catch (Exception ignored) {
            } finally {
                if (conn != null) conn.disconnect();
            }
        }
        return "";
    }

    private static void mark(Snapshot snap, String key, UsbDevice dev, String detail) {
        DeviceSlot slot = snap.slots.get(key);
        if (slot != null) {
            slot.present = true;
            slot.usbDevice = dev;
            slot.detail = detail;
        }
    }

    private static String getSafeSerial(UsbManager um, UsbDevice d) {
        try {
            if (um.hasPermission(d)) {
                String s = d.getSerialNumber();
                return s != null ? s : "";
            }
        } catch (SecurityException ignored) {
        }
        return "";
    }

    private static String safeUpper(String s) {
        return s == null ? "" : s.toUpperCase(Locale.US);
    }

    private static String hex4(int v) {
        return String.format(Locale.US, "%04x", v & 0xFFFF);
    }
}
