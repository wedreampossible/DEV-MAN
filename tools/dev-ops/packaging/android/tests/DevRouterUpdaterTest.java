package org.devman.fieldops;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.List;

public final class DevRouterUpdaterTest {
    public static void main(String[] args) throws Exception {
        byte[] sampleApk = "DEV-APP-v2.5.0-signed-payload-test".getBytes(StandardCharsets.UTF_8);
        String goodSha = DevRouterUpdater.sha256Hex(sampleApk);
        if (!DevRouterUpdater.isValidSha256Hex(goodSha)) {
            throw new AssertionError("Expected 64-char valid sha256 hex, got: " + goodSha);
        }

        String manifest = "{\n"
                + "  \"ok\": true,\n"
                + "  \"hub\": \"DEV-ROUTER Self-Hosted Update & Release Hub\",\n"
                + "  \"apps\": {\n"
                + "    \"org.devman.fieldops\": {\n"
                + "      \"filename\": \"DEV-APP.apk\",\n"
                + "      \"package_name\": \"org.devman.fieldops\",\n"
                + "      \"version_code\": 250,\n"
                + "      \"version_name\": \"2.5.0\",\n"
                + "      \"size_bytes\": " + sampleApk.length + ",\n"
                + "      \"sha256\": \"" + goodSha + "\",\n"
                + "      \"urls\": {\n"
                + "        \"lan\": \"http://dev-router.lan:18488/files/DEV-APP.apk\",\n"
                + "        \"lan_node\": \"http://dev-node.lan:18488/files/DEV-APP.apk\",\n"
                + "        \"lte_https\": \"https://dev-node.example.invalid:8488/files/DEV-APP.apk\",\n"
                + "        \"lte_tailscale\": \"http://100.64.0.10:18488/files/DEV-APP.apk\"\n"
                + "      }\n"
                + "    },\n"
                + "    \"com.wilko.devnet.mobile\": {\n"
                + "      \"filename\": \"DEV-NET-Mobile.apk\",\n"
                + "      \"package_name\": \"com.wilko.devnet.mobile\",\n"
                + "      \"version_code\": 20,\n"
                + "      \"version_name\": \"0.3.1\",\n"
                + "      \"size_bytes\": 12345,\n"
                + "      \"sha256\": \"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa\",\n"
                + "      \"urls\": {\n"
                + "        \"lan\": \"http://dev-router.lan:18488/files/DEV-NET-Mobile.apk\",\n"
                + "        \"lte_https\": \"https://dev-node.example.invalid:8488/files/DEV-NET-Mobile.apk\"\n"
                + "      }\n"
                + "    }\n"
                + "  }\n"
                + "}\n";

        DevRouterUpdater.ReleaseInfo rel = DevRouterUpdater.parseManifestForPackage(manifest, "org.devman.fieldops");
        if (rel == null) throw new AssertionError("Failed to parse org.devman.fieldops release");
        if (rel.versionCode != 250 || !"2.5.0".equals(rel.versionName) || !"DEV-APP.apk".equals(rel.filename)) {
            throw new AssertionError("Unexpected release fields: " + rel.versionCode + " / " + rel.versionName);
        }
        if (!goodSha.equals(rel.sha256)) {
            throw new AssertionError("SHA-256 mismatch in parsed manifest");
        }

        // Verify cellular vs Wi-Fi URL ordering
        List<String> wifiOrder = DevRouterUpdater.orderedHubBases(
                "http://dev-router.lan:18488/",
                "https://dev-node.example.invalid:8488/",
                "http://100.64.0.10:18488/",
                false);
        if (!"http://dev-router.lan:18488".equals(wifiOrder.get(0))) {
            throw new AssertionError("Wi-Fi order should try LAN first, got " + wifiOrder);
        }
        List<String> lteOrder = DevRouterUpdater.orderedHubBases(
                "http://dev-router.lan:18488/",
                "https://dev-node.example.invalid:8488/",
                "http://100.64.0.10:18488/",
                true);
        if (!"https://dev-node.example.invalid:8488".equals(lteOrder.get(0))) {
            throw new AssertionError("5G/LTE order should try Tailscale HTTPS first, got " + lteOrder);
        }

        // Verify exact SHA-256 acceptance & tampered-APK rejection!
        File tmpGood = File.createTempFile("devrouter-good-", ".apk");
        File tmpTampered = File.createTempFile("devrouter-tampered-", ".apk");
        try {
            try (FileOutputStream out = new FileOutputStream(tmpGood)) {
                out.write(sampleApk);
            }
            DevRouterUpdater.verifyFileSha256OrThrow(tmpGood, goodSha);

            byte[] tampered = sampleApk.clone();
            tampered[0] ^= 0x01; // flip 1 bit!
            try (FileOutputStream out = new FileOutputStream(tmpTampered)) {
                out.write(tampered);
            }
            boolean rejected = false;
            try {
                DevRouterUpdater.verifyFileSha256OrThrow(tmpTampered, goodSha);
            } catch (SecurityException expected) {
                rejected = true;
            }
            if (!rejected) {
                throw new AssertionError("Tampered APK MUST be rejected with SecurityException!");
            }

            boolean malformedRejected = false;
            try {
                DevRouterUpdater.verifyFileSha256OrThrow(tmpGood, "not-a-valid-sha256");
            } catch (SecurityException expected) {
                malformedRejected = true;
            }
            if (!malformedRejected) {
                throw new AssertionError("Malformed SHA-256 digest MUST be rejected!");
            }
        } finally {
            tmpGood.delete();
            tmpTampered.delete();
        }

        // Verify KVM URL selection logic
        DevRouterUpdater.KvmReachability kvm = new DevRouterUpdater.KvmReachability(
                true, true, false,
                "http://dev-router.lan:18480",
                "https://dev-node.example.invalid:8448",
                "100.64.0.10:36459");
        if (!"http://dev-router.lan:18480".equals(kvm.recommendedServerUrl(true))) {
            throw new AssertionError("On Wi-Fi with LAN online, expected LAN Private Cloud URL");
        }
        if (!"https://dev-node.example.invalid:8448".equals(kvm.recommendedServerUrl(false))) {
            throw new AssertionError("On 5G/LTE cellular, expected LTE HTTPS Private Cloud URL");
        }

        // Verify AURGA Anywhere Roaming JSON parser
        String anywhereJson = "{\n"
                + "  \"ok\": true,\n"
                + "  \"attached_host\": \"DEV-NODE\",\n"
                + "  \"transport_mode\": \"wlan0_direct_ap_bridge\",\n"
                + "  \"hdmi_mode\": \"1920x1080 @ 60.00 Hz (0,0)\",\n"
                + "  \"audio_volume_pct\": 100,\n"
                + "  \"usb_hid_present\": true,\n"
                + "  \"lan_stream_endpoint\": \"dev-node.lan:36459\",\n"
                + "  \"lte_stream_endpoint\": \"100.64.0.10:36459\"\n"
                + "}\n";
        DevRouterUpdater.KvmReachability parsed = DevRouterUpdater.parseAurgaAnywhereJson(
                anywhereJson, "http://dev-router.lan:18480", "https://dev-node.example.invalid:8448", true, true, true);
        if (!"DEV-NODE".equals(parsed.attachedHost) || parsed.audioVolumePct != 100 || !parsed.usbHidPresent) {
            throw new AssertionError("Unexpected AURGA Anywhere parsed status: " + parsed.attachedHost);
        }
        if (!"dev-node.lan:36459".equals(parsed.streamEndpoint)) {
            throw new AssertionError("Expected lan_stream_endpoint, got: " + parsed.streamEndpoint);
        }

        System.out.println("DevRouterUpdaterTest: PASS");
    }
}
