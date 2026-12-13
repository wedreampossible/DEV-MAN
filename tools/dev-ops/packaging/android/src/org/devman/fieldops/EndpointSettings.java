package org.devman.fieldops;

import java.util.ArrayList;
import java.util.List;

/** Saved DEV-NODE bridge, Dual-GPU Ollama, DEV-NAS vault, AURGA Private KVM & DEV-ROUTER Update Hub settings. */
final class EndpointSettings {
    static final String PREFS_NAME = "devops_endpoints";
    static final String KEY_BRIDGE_URL = "bridge_url";
    static final String KEY_OLLAMA_URL = "ollama_url";
    static final String KEY_NAS_URL = "nas_url";
    static final String KEY_AURGA_LAN_URL = "aurga_lan_url";
    static final String KEY_AURGA_LTE_URL = "aurga_lte_url";
    static final String KEY_AURGA_STREAM_LTE = "aurga_stream_lte";
    static final String KEY_UPDATE_LAN_URL = "update_lan_url";
    static final String KEY_UPDATE_LTE_URL = "update_lte_url";
    static final String KEY_UPDATE_TS_HTTP_URL = "update_ts_http_url";
    static final String KEY_BROWSER_KVM_LAN_URL = "browser_kvm_lan_url";
    static final String KEY_BROWSER_KVM_LTE_URL = "browser_kvm_lte_url";

    static final String DEFAULT_BRIDGE_URL = "http://127.0.0.1:18443";
    static final String DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434";
    static final String DEFAULT_NAS_URL = "http://127.0.0.1:18445";
    static final String DEFAULT_AURGA_LAN_URL = "http://dev-router.lan:18480";
    static final String DEFAULT_AURGA_LTE_URL = "https://dev-node.example.invalid:8448";
    static final String DEFAULT_AURGA_STREAM_LTE = "dev-node.example.invalid:36459";
    static final String DEFAULT_UPDATE_LAN_URL = "http://updates.dev-router.lan:18488";
    static final String DEFAULT_UPDATE_LTE_URL = "https://dev-node.example.invalid:8488";
    static final String DEFAULT_UPDATE_TS_HTTP_URL = "http://dev-node.example.invalid:18488";
    static final String DEFAULT_BROWSER_KVM_LAN_URL = "http://updates.dev-router.lan:18488/kvm";
    static final String DEFAULT_BROWSER_KVM_LTE_URL = "https://dev-node.example.invalid:8488/kvm";

    static final String[] NAS_DOWNLOAD_CATEGORIES = new String[]{
            "Chrome-Large-Files",
            "ISOs-and-OS-Images",
            "AI-Models-GGUF",
            "Movies",
            "Shows",
            "Videos (Recorded)",
            "Photos"
    };

    private EndpointSettings() {
    }

    static String clean(String value, String fallback) {
        if (value == null) return fallback;
        String clean = value.trim();
        if (clean.isEmpty()) return fallback;
        while (clean.endsWith("/")) {
            clean = clean.substring(0, clean.length() - 1);
        }
        if (clean.isEmpty()) return fallback;
        if (clean.regionMatches(true, 0, "https://", 0, 8)) {
            String rest = clean.substring(8);
            int slashIdx = rest.indexOf('/');
            String auth = slashIdx >= 0 ? rest.substring(0, slashIdx) : rest;
            int colonIdx = auth.lastIndexOf(':');
            String host = colonIdx > 0 ? auth.substring(0, colonIdx) : auth;
            if (isBareIpv4(host)) {
                clean = "http://" + rest;
            }
        }
        return clean;
    }

    static String cleanHostPort(String value, String fallback) {
        if (value == null) return fallback;
        String v = value.trim();
        if (v.isEmpty()) return fallback;
        int schemeIdx = v.indexOf("://");
        if (schemeIdx >= 0) v = v.substring(schemeIdx + 3);
        int slashIdx = v.indexOf('/');
        if (slashIdx >= 0) v = v.substring(0, slashIdx);
        return v.isEmpty() ? fallback : v;
    }

    private static boolean isBareIpv4(String host) {
        if (host == null || host.isEmpty()) return false;
        int dots = 0;
        for (int i = 0; i < host.length(); i++) {
            char ch = host.charAt(i);
            if (ch == '.') {
                dots++;
            } else if (ch < '0' || ch > '9') {
                return false;
            }
        }
        return dots == 3;
    }

    static String extractHost(String rawUrl) {
        String c = clean(rawUrl, DEFAULT_NAS_URL);
        int schemeIdx = c.indexOf("://");
        String rest = schemeIdx >= 0 ? c.substring(schemeIdx + 3) : c;
        int slashIdx = rest.indexOf('/');
        if (slashIdx >= 0) rest = rest.substring(0, slashIdx);
        int colonIdx = rest.lastIndexOf(':');
        String host = colonIdx > 0 ? rest.substring(0, colonIdx) : rest;
        return host.isEmpty() ? "127.0.0.1" : host;
    }

    static int extractPort(String rawHostPortOrUrl, int defaultPort) {
        if (rawHostPortOrUrl == null) return defaultPort;
        String rest = rawHostPortOrUrl.trim();
        int schemeIdx = rest.indexOf("://");
        if (schemeIdx >= 0) rest = rest.substring(schemeIdx + 3);
        int slashIdx = rest.indexOf('/');
        if (slashIdx >= 0) rest = rest.substring(0, slashIdx);
        int colonIdx = rest.lastIndexOf(':');
        if (colonIdx > 0 && colonIdx + 1 < rest.length()) {
            try {
                int p = Integer.parseInt(rest.substring(colonIdx + 1));
                if (p > 0 && p <= 65535) return p;
            } catch (NumberFormatException ignored) {
            }
        }
        return defaultPort;
    }

    static String serviceUrl(String nasBaseUrl, int port, String suffixPath) {
        String c = clean(nasBaseUrl, DEFAULT_NAS_URL);
        boolean https = c.startsWith("https://");
        String host = extractHost(c);
        String suffix = (suffixPath == null || suffixPath.isEmpty()) ? "" : suffixPath;
        if (https) {
            if (port == 8444) return "https://" + host + suffix;
            if (port == 8096) return "https://" + host + ":8443" + suffix;
            return "https://" + host + ":" + port + suffix;
        }
        return "http://" + host + ":" + port + suffix;
    }

    static String normalizeNasCategory(String raw) {
        if (raw == null) return NAS_DOWNLOAD_CATEGORIES[0];
        String trimmed = raw.trim();
        if (trimmed.isEmpty()) return NAS_DOWNLOAD_CATEGORIES[0];
        for (String cand : NAS_DOWNLOAD_CATEGORIES) {
            if (cand.equalsIgnoreCase(trimmed)) {
                return cand;
            }
        }
        return NAS_DOWNLOAD_CATEGORIES[0];
    }

    static List<String> orderedNasBases(
            String configuredUrl,
            String lanUrl,
            String lteHttpsUrl,
            String tsHttpUrl,
            boolean preferCellular) {
        List<String> out = new ArrayList<>();
        if (preferCellular) {
            addUniqueCleanUrl(out, lteHttpsUrl);
            addUniqueCleanUrl(out, tsHttpUrl);
            addUniqueCleanUrl(out, configuredUrl);
            addUniqueCleanUrl(out, lanUrl);
        } else {
            addUniqueCleanUrl(out, configuredUrl);
            addUniqueCleanUrl(out, lanUrl);
            addUniqueCleanUrl(out, lteHttpsUrl);
            addUniqueCleanUrl(out, tsHttpUrl);
        }
        if (out.isEmpty()) {
            out.add(DEFAULT_NAS_URL);
        }
        return out;
    }

    private static void addUniqueCleanUrl(List<String> list, String candidate) {
        if (candidate == null || candidate.trim().isEmpty()) return;
        String cleaned = clean(candidate, "");
        if (!cleaned.isEmpty() && !list.contains(cleaned)) {
            list.add(cleaned);
        }
    }
}
