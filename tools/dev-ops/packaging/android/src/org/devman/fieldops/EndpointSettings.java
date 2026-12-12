package org.devman.fieldops;

/** Saved DEV-NODE bridge, DEV-DAD RTX 5080 Ollama, and DEV-NAS vault endpoint settings. */
final class EndpointSettings {
    static final String PREFS_NAME = "devops_endpoints";
    static final String KEY_BRIDGE_URL = "bridge_url";
    static final String KEY_OLLAMA_URL = "ollama_url";
    static final String KEY_NAS_URL = "nas_url";
    static final String DEFAULT_BRIDGE_URL = "http://127.0.0.1:18443";
    static final String DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434";
    static final String DEFAULT_NAS_URL = "http://127.0.0.1:18445";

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
}
