package org.devman.fieldops;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * DEV-ROUTER updates and DEV-CAST status.
 * Zero external JSON library dependencies in core parser/SHA-256 routines so JVM unit tests run natively.
 */
public final class DevRouterUpdater {
    public static final long MAX_APK_BYTES = 128L * 1024L * 1024L;

    private DevRouterUpdater() {
    }

    public static final class ReleaseInfo {
        public final String packageName;
        public final String filename;
        public final int versionCode;
        public final String versionName;
        public final String sha256;
        public final long sizeBytes;
        public final String urlLan;
        public final String urlLanNode;
        public final String urlLteHttps;
        public final String urlLteTailscale;

        public ReleaseInfo(String packageName, String filename, int versionCode, String versionName,
                           String sha256, long sizeBytes, String urlLan, String urlLanNode,
                           String urlLteHttps, String urlLteTailscale) {
            this.packageName = packageName;
            this.filename = filename;
            this.versionCode = versionCode;
            this.versionName = versionName;
            this.sha256 = sha256;
            this.sizeBytes = sizeBytes;
            this.urlLan = urlLan;
            this.urlLanNode = urlLanNode;
            this.urlLteHttps = urlLteHttps;
            this.urlLteTailscale = urlLteTailscale;
        }

        public List<String> orderedDownloadUrls(String activeHubBase, boolean preferCellularLte) {
            Set<String> urls = new LinkedHashSet<>();
            if (activeHubBase != null && !activeHubBase.isEmpty() && filename != null && !filename.isEmpty()) {
                String cleanBase = activeHubBase.endsWith("/")
                        ? activeHubBase.substring(0, activeHubBase.length() - 1)
                        : activeHubBase;
                urls.add(cleanBase + "/files/" + filename);
            }
            if (preferCellularLte) {
                addIfValid(urls, urlLteHttps);
                addIfValid(urls, urlLteTailscale);
                addIfValid(urls, urlLan);
                addIfValid(urls, urlLanNode);
            } else {
                addIfValid(urls, urlLan);
                addIfValid(urls, urlLanNode);
                addIfValid(urls, urlLteHttps);
                addIfValid(urls, urlLteTailscale);
            }
            return new ArrayList<>(urls);
        }

        private static void addIfValid(Set<String> set, String u) {
            if (u != null && (u.startsWith("http://") || u.startsWith("https://"))) {
                set.add(u);
            }
        }
    }

    public static final class ManifestProbeResult {
        public final boolean ok;
        public final String activePathLabel;
        public final String activeHubBaseUrl;
        public final ReleaseInfo release;
        public final String error;

        public ManifestProbeResult(boolean ok, String activePathLabel, String activeHubBaseUrl,
                                   ReleaseInfo release, String error) {
            this.ok = ok;
            this.activePathLabel = activePathLabel;
            this.activeHubBaseUrl = activeHubBaseUrl;
            this.release = release;
            this.error = error;
        }
    }

    public static final class KvmReachability {
        public final boolean lanCloudOnline;
        public final boolean lteCloudOnline;
        public final boolean directStreamOnline;
        public final String lanCloudUrl;
        public final String lteCloudUrl;
        public final String streamEndpoint;
        public final String attachedHost;
        public final String transportMode;
        public final String hdmiMode;
        public final int audioVolumePct;
        public final Boolean usbHidPresent;
        public final long observedAtMs;
        public final boolean browserDesktopSupported;
        public final Boolean streamActive;
        public final String usbHost;
        public final long usbObservedAtMs;
        public final long measurementObservedAtMs;
        public final boolean relayReady;

        private static boolean fresh(long stamp, long now) {
            return stamp > 0 && stamp >= now - 45000 && stamp <= now + 5000;
        }

        public String targetSummary(long now) {
            if (!current(now)) {
                return "Location and stream unconfirmed. Refresh for a current reading.\n"
                        + "FEL recovery is not reported by the hub.";
            }
            String relay = relayReady ? "Relay Ready" : "Waiting for device";
            String media = streamActive == null ? "Stream unconfirmed"
                    : streamActive ? "Live Stream Active" : "Stream inactive";
            String display = "HDMI target unconfirmed";
            if (fresh(measurementObservedAtMs, now)) {
                display = "HDMI · " + attachedHost + " · " + hdmiMode;
                if (audioVolumePct >= 0) display += " · Volume " + audioVolumePct + "%";
            }
            String usb = "USB location unconfirmed";
            if (usbHidPresent != null && fresh(usbObservedAtMs, now)) {
                usb = (usbHidPresent ? "USB HID detected on " : "USB HID absent on ") + usbHost;
            }
            return relay + " · " + media + "\n" + display + "\n" + usb
                    + "\nFEL recovery is not reported by the hub.";
        }

        public long nextExpiry(long now) {
            long next = Long.MAX_VALUE;
            for (long timestamp : new long[]{observedAtMs, usbObservedAtMs, measurementObservedAtMs}) {
                if (fresh(timestamp, now)) next = Math.min(next, timestamp + 45001);
            }
            return next;
        }

        public boolean current(long now) {
            return fresh(observedAtMs, now);
        }

        public KvmReachability(boolean lanCloudOnline, boolean lteCloudOnline, boolean directStreamOnline,
                               String lanCloudUrl, String lteCloudUrl, String streamEndpoint) {
            this(lanCloudOnline, lteCloudOnline, directStreamOnline, lanCloudUrl, lteCloudUrl, streamEndpoint,
                    "UNKNOWN", "unknown", "unconfirmed", -1, null, 0, false, null, null, 0, 0, false);
        }

        public KvmReachability(boolean lanCloudOnline, boolean lteCloudOnline, boolean directStreamOnline,
                               String lanCloudUrl, String lteCloudUrl, String streamEndpoint,
                               String attachedHost, String transportMode, String hdmiMode,
                               int audioVolumePct, Boolean usbHidPresent, long observedAtMs,
                               boolean browserDesktopSupported, Boolean streamActive,
                               String usbHost, long usbObservedAtMs, long measurementObservedAtMs,
                               boolean relayReady) {
            this.lanCloudOnline = lanCloudOnline;
            this.lteCloudOnline = lteCloudOnline;
            this.directStreamOnline = directStreamOnline;
            this.lanCloudUrl = lanCloudUrl;
            this.lteCloudUrl = lteCloudUrl;
            this.streamEndpoint = streamEndpoint;
            this.attachedHost = attachedHost != null && !attachedHost.isEmpty() ? attachedHost : "UNKNOWN";
            this.transportMode = transportMode != null ? transportMode : "unknown";
            this.hdmiMode = hdmiMode != null && !hdmiMode.isEmpty() ? hdmiMode : "unconfirmed";
            this.audioVolumePct = audioVolumePct;
            this.usbHidPresent = usbHidPresent;
            this.observedAtMs = observedAtMs;
            this.browserDesktopSupported = browserDesktopSupported;
            this.streamActive = streamActive;
            this.usbHost = usbHost;
            this.usbObservedAtMs = usbObservedAtMs;
            this.measurementObservedAtMs = measurementObservedAtMs;
            this.relayReady = relayReady;
        }

        public String recommendedServerUrl(boolean onWifiLan) {
            if (onWifiLan && lanCloudOnline) return lanCloudUrl;
            if (lteCloudOnline) return lteCloudUrl;
            if (lanCloudOnline) return lanCloudUrl;
            return onWifiLan ? lanCloudUrl : lteCloudUrl;
        }
    }

    public static KvmReachability parseAurgaAnywhereJson(String json, String lanCloudUrl, String lteCloudUrl, boolean lanOk, boolean lteOk, boolean streamOk) {
        if (json == null || json.isEmpty()) {
            return new KvmReachability(lanOk, lteOk, streamOk, lanCloudUrl, lteCloudUrl, "");
        }
        long stamp = extractJsonLong(json, "observed_at_ms", 0L);
        long now = System.currentTimeMillis();
        String state = extractJsonString(json, "state");
        boolean ready = "relay_ready".equals(state) && Boolean.TRUE.equals(extractJsonBoolean(json, "ok"));
        if (!KvmReachability.fresh(stamp, now)
                || !"current".equals(extractJsonString(json, "observation_status"))
                || !(ready || "awaiting_dongle".equals(state))) {
            return new KvmReachability(lanOk, lteOk, streamOk, lanCloudUrl, lteCloudUrl, "");
        }
        String host = extractJsonString(json, "attached_host");
        if (host == null || !host.matches("DEV-(NODE|BRAIN|HEART|NAS)|EXTERNAL-HDMI-TARGET")) host = null;
        long measured = extractJsonLong(json, "measurement_observed_at_ms", 0L);
        long usbStamp = extractJsonLong(json, "usb_observed_at_ms", 0L);
        String usbHost = extractJsonString(json, "usb_host");
        boolean usbKnown = usbHost != null && usbHost.matches("DEV-(NODE|BRAIN|HEART|NAS)")
                && KvmReachability.fresh(usbStamp, now);
        boolean hdmi = host != null && host.equals(extractJsonString(json, "measurement_host"))
                && KvmReachability.fresh(measured, now)
                && Boolean.TRUE.equals(extractJsonBoolean(json, "hdmi_edid_present"));
        String tmode = extractJsonString(json, "transport_mode");
        String hmode = hdmi ? extractJsonString(json, "hdmi_mode") : null;
        if (hmode != null && !hmode.matches("[0-9xX @.,()Hz-]{1,64}")) hmode = null;
        long pct = hdmi && Boolean.TRUE.equals(extractJsonBoolean(json, "audio_default_aurga"))
                ? extractJsonLong(json, "audio_volume_pct", -1L) : -1L;
        int vol = pct >= 0 && pct <= Integer.MAX_VALUE ? (int) pct : -1;
        Boolean hid = usbKnown ? extractJsonBoolean(json, "usb_hid_present") : null;
        boolean desktop = Boolean.TRUE.equals(extractJsonBoolean(json, "browser_desktop_supported"));
        String lanStream = extractJsonString(json, "lan_stream_endpoint");
        String lteStream = extractJsonString(json, "lte_stream_endpoint");
        String chosenStream = (lanStream != null && !lanStream.isEmpty()) ? lanStream : (lteStream != null ? lteStream : "");
        return new KvmReachability(lanOk, lteOk, streamOk, lanCloudUrl, lteCloudUrl, chosenStream,
                hdmi ? host : null, tmode, hmode, vol, hid, stamp, desktop,
                ready ? extractJsonBoolean(json, "stream_active") : null, usbKnown ? usbHost : null,
                usbKnown ? usbStamp : 0, hdmi ? measured : 0, ready);
    }

    public static boolean isValidSha256Hex(String digest) {
        if (digest == null || digest.length() != 64) return false;
        for (int i = 0; i < 64; i++) {
            char c = digest.charAt(i);
            boolean hex = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
            if (!hex) return false;
        }
        return true;
    }

    public static String sha256Hex(byte[] data) {
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] out = md.digest(data);
            return bytesToHex(out);
        } catch (Exception e) {
            throw new IllegalStateException("SHA-256 unavailable", e);
        }
    }

    public static String fileSha256Hex(File file) throws IOException {
        if (file == null || !file.isFile()) {
            throw new IOException("APK file missing for SHA-256 verification");
        }
        try {
            MessageDigest md = MessageDigest.getInstance("SHA-256");
            byte[] buf = new byte[65536];
            try (InputStream in = new FileInputStream(file)) {
                int n;
                while ((n = in.read(buf)) != -1) {
                    md.update(buf, 0, n);
                }
            }
            return bytesToHex(md.digest());
        } catch (IOException ioe) {
            throw ioe;
        } catch (Exception e) {
            throw new IOException("SHA-256 computation failed", e);
        }
    }

    public static void verifyFileSha256OrThrow(File file, String expectedSha256) throws IOException {
        if (!isValidSha256Hex(expectedSha256)) {
            throw new SecurityException("Manifest SHA-256 digest is invalid or missing");
        }
        String exp = expectedSha256.toLowerCase(Locale.US);
        String actual = fileSha256Hex(file);
        if (!exp.equals(actual)) {
            throw new SecurityException("Tampered or corrupted APK rejected: expected SHA-256 " + exp + " but got " + actual);
        }
    }

    /**
     * Parses /api/manifest.json for the given Android packageName (e.g. "org.devman.fieldops").
     */
    public static ReleaseInfo parseManifestForPackage(String manifestJson, String packageName) {
        if (manifestJson == null || packageName == null || packageName.isEmpty()) {
            return null;
        }
        String block = extractPackageObjectBlock(manifestJson, packageName);
        if (block == null) {
            return null;
        }
        String sha = extractJsonString(block, "sha256");
        if (!isValidSha256Hex(sha)) {
            return null;
        }
        String filename = extractJsonString(block, "filename");
        String verName = extractJsonString(block, "version_name");
        int verCode = (int) extractJsonLong(block, "version_code", 0L);
        long sizeBytes = extractJsonLong(block, "size_bytes", 0L);

        String urlsBlock = extractSubObject(block, "urls");
        String src = urlsBlock != null ? urlsBlock : block;
        String urlLan = extractJsonString(src, "lan");
        String urlLanNode = extractJsonString(src, "lan_node");
        String urlLteHttps = extractJsonString(src, "lte_https");
        String urlLteTs = extractJsonString(src, "lte_tailscale");

        return new ReleaseInfo(
                packageName,
                filename != null ? filename : "",
                verCode,
                verName != null ? verName : "",
                sha.toLowerCase(Locale.US),
                sizeBytes,
                urlLan != null ? urlLan : "",
                urlLanNode != null ? urlLanNode : "",
                urlLteHttps != null ? urlLteHttps : "",
                urlLteTs != null ? urlLteTs : ""
        );
    }

    private static String extractPackageObjectBlock(String json, String packageName) {
        String needle = "\"package_name\"";
        int idx = 0;
        while ((idx = json.indexOf(needle, idx)) >= 0) {
            int objStart = findEnclosingObjectStart(json, idx);
            int objEnd = objStart >= 0 ? findMatchingBrace(json, objStart) : -1;
            if (objStart >= 0 && objEnd > objStart) {
                String candidate = json.substring(objStart, objEnd + 1);
                String pkg = extractJsonString(candidate, "package_name");
                if (packageName.equals(pkg)) {
                    return candidate;
                }
            }
            idx += needle.length();
        }
        // Also check apps map key e.g. "org.devnet.mobile": { ... }
        String keyNeedle = "\"" + packageName + "\"";
        int kIdx = json.indexOf(keyNeedle);
        if (kIdx >= 0) {
            int brace = json.indexOf('{', kIdx + keyNeedle.length());
            if (brace >= 0) {
                int end = findMatchingBrace(json, brace);
                if (end > brace) {
                    return json.substring(brace, end + 1);
                }
            }
        }
        return null;
    }

    private static String extractSubObject(String json, String key) {
        String needle = "\"" + key + "\"";
        int idx = json.indexOf(needle);
        if (idx < 0) return null;
        int brace = json.indexOf('{', idx + needle.length());
        if (brace < 0) return null;
        int end = findMatchingBrace(json, brace);
        return end > brace ? json.substring(brace, end + 1) : null;
    }

    private static int findEnclosingObjectStart(String s, int pos) {
        int depth = 0;
        boolean inStr = false;
        for (int i = pos; i >= 0; i--) {
            char c = s.charAt(i);
            if (c == '"' && (i == 0 || s.charAt(i - 1) != '\\')) {
                inStr = !inStr;
                continue;
            }
            if (inStr) continue;
            if (c == '}') depth++;
            else if (c == '{') {
                if (depth == 0) return i;
                depth--;
            }
        }
        return -1;
    }

    private static int findMatchingBrace(String s, int openBrace) {
        int depth = 0;
        boolean inStr = false;
        for (int i = openBrace; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '"' && (i == 0 || s.charAt(i - 1) != '\\')) {
                inStr = !inStr;
                continue;
            }
            if (inStr) continue;
            if (c == '{') depth++;
            else if (c == '}') {
                depth--;
                if (depth == 0) return i;
            }
        }
        return -1;
    }

    private static String extractJsonString(String block, String key) {
        Pattern p = Pattern.compile("\"" + Pattern.quote(key) + "\"\\s*:\\s*\"([^\"]*)\"");
        Matcher m = p.matcher(block);
        return m.find() ? m.group(1) : null;
    }

    private static Boolean extractJsonBoolean(String block, String key) {
        Matcher m = Pattern.compile("\"" + Pattern.quote(key) + "\"\\s*:\\s*(true|false)\\s*[,}]").matcher(block);
        return m.find() ? Boolean.valueOf(m.group(1)) : null;
    }

    private static long extractJsonLong(String block, String key, long fallback) {
        Pattern p = Pattern.compile("\"" + Pattern.quote(key) + "\"\\s*:\\s*(-?[0-9]+)");
        Matcher m = p.matcher(block);
        if (m.find()) {
            try {
                return Long.parseLong(m.group(1));
            } catch (NumberFormatException ignored) {
            }
        }
        return fallback;
    }

    public static List<String> orderedHubBases(String lanUrl, String lteHttpsUrl, String tsHttpUrl, boolean preferCellularLte) {
        Set<String> out = new LinkedHashSet<>();
        if (preferCellularLte) {
            addBase(out, lteHttpsUrl);
            addBase(out, tsHttpUrl);
            addBase(out, lanUrl);
        } else {
            addBase(out, lanUrl);
            addBase(out, lteHttpsUrl);
            addBase(out, tsHttpUrl);
        }
        return new ArrayList<>(out);
    }

    private static void addBase(Set<String> set, String raw) {
        if (raw == null) return;
        String c = raw.trim();
        while (c.endsWith("/")) c = c.substring(0, c.length() - 1);
        if (c.startsWith("http://") || c.startsWith("https://")) {
            set.add(c);
        }
    }

    private static boolean isTailnetHost(String url) {
        try {
            String host = java.net.URI.create(url).getHost();
            if (host == null) return false;
            String[] labels = host.split("\\.");
            int n = labels.length;
            return n >= 3 && labels[n - 2].equals("ts") && labels[n - 1].equals("net");
        } catch (IllegalArgumentException malformed) {
            return false;
        }
    }

    public static String classifyPathLabel(String baseUrl) {
        if (baseUrl == null) return "UNKNOWN";
        String lower = baseUrl.toLowerCase(Locale.US);
        if (lower.startsWith("https://") || isTailnetHost(lower) || lower.contains(":8488") || lower.contains(":8448")) {
            return "5G/LTE Tailscale HTTPS";
        }
        if (lower.contains("100.")) {
            return "5G/LTE Tailscale Direct";
        }
        return "LAN / Wi-Fi (DEV-ROUTER)";
    }

    public static ManifestProbeResult probeManifestMultiPath(List<String> hubBases, String packageName) {
        String lastErr = "No Update Hub URLs configured";
        for (String base : hubBases) {
            HttpURLConnection conn = null;
            try {
                boolean isLan = !base.startsWith("https://") && !base.contains("100.");
                conn = (HttpURLConnection) new URL(base + "/api/manifest.json").openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(isLan ? 2200 : 5000);
                conn.setReadTimeout(isLan ? 3500 : 7500);
                int code = conn.getResponseCode();
                if (code != 200) {
                    lastErr = base + " returned HTTP " + code;
                    continue;
                }
                String body = readText(conn.getInputStream());
                ReleaseInfo rel = parseManifestForPackage(body, packageName);
                if (rel == null) {
                    lastErr = "Package " + packageName + " not published yet on " + base;
                    continue;
                }
                return new ManifestProbeResult(true, classifyPathLabel(base), base, rel, "");
            } catch (Exception e) {
                lastErr = base + ": " + e.getClass().getSimpleName();
            } finally {
                if (conn != null) conn.disconnect();
            }
        }
        return new ManifestProbeResult(false, "OFFLINE", "", null, lastErr);
    }

    public static File downloadAndVerifyApk(ReleaseInfo rel, String activeHubBase, boolean preferCellularLte, File targetDir) throws IOException {
        if (rel == null || !isValidSha256Hex(rel.sha256)) {
            throw new IOException("Invalid release metadata");
        }
        if (!targetDir.isDirectory() && !targetDir.mkdirs() && !targetDir.isDirectory()) {
            throw new IOException("Unable to create update staging directory");
        }
        File finalApk = new File(targetDir, rel.sha256 + ".apk");
        if (finalApk.isFile()) {
            try {
                verifyFileSha256OrThrow(finalApk, rel.sha256);
                return finalApk;
            } catch (Exception ignored) {
                finalApk.delete();
            }
        }

        List<String> urls = rel.orderedDownloadUrls(activeHubBase, preferCellularLte);
        IOException lastEx = new IOException("No reachable download URL for " + rel.filename);
        for (String dlUrl : urls) {
            HttpURLConnection conn = null;
            File tmp = null;
            try {
                conn = (HttpURLConnection) new URL(dlUrl).openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(5000);
                conn.setReadTimeout(30000);
                conn.setRequestProperty("Accept-Encoding", "identity");
                int code = conn.getResponseCode();
                if (code != 200) {
                    throw new IOException("HTTP " + code + " from " + dlUrl);
                }
                tmp = File.createTempFile("pull-", ".tmp", targetDir);
                long total = 0L;
                byte[] buf = new byte[65536];
                try (InputStream in = conn.getInputStream(); FileOutputStream out = new FileOutputStream(tmp)) {
                    int n;
                    while ((n = in.read(buf)) != -1) {
                        total += n;
                        if (total > MAX_APK_BYTES) {
                            throw new IOException("APK exceeded safety size limit");
                        }
                        out.write(buf, 0, n);
                    }
                }
                if (total <= 0) {
                    throw new IOException("Empty APK response");
                }
                verifyFileSha256OrThrow(tmp, rel.sha256);
                if (finalApk.exists()) finalApk.delete();
                if (!tmp.renameTo(finalApk)) {
                    throw new IOException("Failed staging verified APK");
                }
                return finalApk;
            } catch (SecurityException se) {
                if (tmp != null) tmp.delete();
                throw se;
            } catch (IOException ioe) {
                if (tmp != null) tmp.delete();
                lastEx = ioe;
            } finally {
                if (conn != null) conn.disconnect();
            }
        }
        throw lastEx;
    }

    public static boolean probeHttpHealth(String baseUrl, int timeoutMs) {
        if (baseUrl == null || baseUrl.isEmpty() || baseUrl.contains(".example.invalid")) return false;
        String u = baseUrl.endsWith("/") ? baseUrl.substring(0, baseUrl.length() - 1) : baseUrl;
        for (String path : new String[]{"/hello/devman", "/api/health", "/"}) {
            HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection) new URL(u + path).openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(timeoutMs);
                conn.setReadTimeout(timeoutMs);
                int code = conn.getResponseCode();
                if (code == 200) {
                    return true;
                }
            } catch (Exception ignored) {
            } finally {
                if (conn != null) conn.disconnect();
            }
        }
        return false;
    }

    public static boolean probeTcpPort(String host, int port, int timeoutMs) {
        if (host == null || host.isEmpty() || host.contains(".example.invalid") || port <= 0) return false;
        try (Socket s = new Socket()) {
            s.connect(new InetSocketAddress(host, port), timeoutMs);
            return true;
        } catch (Exception ignored) {
            return false;
        }
    }

    public static KvmReachability probeAurgaKvm(String lanCloudUrl, String lteCloudUrl, String lteStreamEndpoint) {
        return probeAurgaAnywhere(lanCloudUrl, lteCloudUrl, "", lteStreamEndpoint, new ArrayList<String>());
    }

    public static KvmReachability probeAurgaAnywhere(String lanCloudUrl, String lteCloudUrl,
                                                     String lanStreamEndpoint, String lteStreamEndpoint,
                                                     List<String> hubBases) {
        boolean lanOk = probeHttpHealth(lanCloudUrl, 1600);
        boolean lteOk = probeHttpHealth(lteCloudUrl, 3500);
        String statusBody = null;
        if (hubBases != null) {
            for (String base : hubBases) {
                if (base == null || base.contains(".example.invalid")) continue;
                HttpURLConnection conn = null;
                try {
                    boolean isLan = !base.startsWith("https://") && !base.contains("100.");
                    conn = (HttpURLConnection) new URL(base + "/api/aurga/status.json").openConnection();
                    conn.setRequestMethod("GET");
                    conn.setInstanceFollowRedirects(false);
                    conn.setUseCaches(false);
                    conn.setConnectTimeout(isLan ? 1800 : 4000);
                    conn.setReadTimeout(isLan ? 2500 : 5000);
                    if (conn.getResponseCode() == 200) {
                        statusBody = readText(conn.getInputStream());
                        break;
                    }
                } catch (Exception ignored) {
                } finally {
                    if (conn != null) conn.disconnect();
                }
            }
        }

        // A status reply can describe a device, never direct a new connection.
        String effLanStream = lanStreamEndpoint;
        String effLteStream = lteStreamEndpoint;
        boolean streamOk = false;
        String activeStream = "";
        if (effLanStream != null && !effLanStream.isEmpty()) {
            String h = EndpointSettings.extractHost(effLanStream);
            int p = EndpointSettings.extractPort(effLanStream, 36459);
            if (probeTcpPort(h, p, 1200)) {
                streamOk = true;
                activeStream = effLanStream;
            }
        }
        if (!streamOk) {
            String lanHost = EndpointSettings.extractHost(lanCloudUrl);
            if (probeTcpPort(lanHost, 36459, 1000)) {
                streamOk = true;
                activeStream = lanHost + ":36459";
            }
        }
        if (!streamOk && effLteStream != null && !effLteStream.isEmpty()) {
            String sHost = EndpointSettings.extractHost(effLteStream);
            int sPort = EndpointSettings.extractPort(effLteStream, 36459);
            if (probeTcpPort(sHost, sPort, 2200)) {
                streamOk = true;
                activeStream = effLteStream;
            }
        }
        if (statusBody != null) {
            KvmReachability parsed = parseAurgaAnywhereJson(statusBody, lanCloudUrl, lteCloudUrl, lanOk, lteOk, streamOk);
            return new KvmReachability(
                    parsed.lanCloudOnline, parsed.lteCloudOnline, parsed.directStreamOnline,
                    lanCloudUrl, lteCloudUrl, !activeStream.isEmpty() ? activeStream : parsed.streamEndpoint,
                    parsed.attachedHost, parsed.transportMode, parsed.hdmiMode, parsed.audioVolumePct, parsed.usbHidPresent,
                    parsed.observedAtMs, parsed.browserDesktopSupported, parsed.streamActive,
                    parsed.usbHost, parsed.usbObservedAtMs, parsed.measurementObservedAtMs, parsed.relayReady
            );
        }
        return new KvmReachability(lanOk, lteOk, streamOk, lanCloudUrl, lteCloudUrl, activeStream);
    }

    private static String readText(InputStream in) throws IOException {
        StringBuilder sb = new StringBuilder();
        try (BufferedReader br = new BufferedReader(new InputStreamReader(in, StandardCharsets.UTF_8))) {
            String ln;
            while ((ln = br.readLine()) != null) {
                sb.append(ln);
                if (sb.length() > 262144) break;
            }
        }
        return sb.toString();
    }

    private static String bytesToHex(byte[] bytes) {
        char[] hexChars = "0123456789abcdef".toCharArray();
        char[] out = new char[bytes.length * 2];
        for (int j = 0; j < bytes.length; j++) {
            int v = bytes[j] & 0xFF;
            out[j * 2] = hexChars[v >>> 4];
            out[j * 2 + 1] = hexChars[v & 0x0F];
        }
        return new String(out);
    }
}
