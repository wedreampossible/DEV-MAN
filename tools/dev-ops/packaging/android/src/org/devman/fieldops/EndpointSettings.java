package org.devman.fieldops;

/** Saved DEV-NODE bridge and RTX 5080 Ollama endpoint settings. */
final class EndpointSettings {
    static final String PREFS_NAME = "devops_endpoints";
    static final String KEY_BRIDGE_URL = "bridge_url";
    static final String KEY_OLLAMA_URL = "ollama_url";
    static final String DEFAULT_BRIDGE_URL = "http://127.0.0.1:18443";
    static final String DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434";

    private EndpointSettings() {
    }

    static String clean(String value, String fallback) {
        if (value == null) return fallback;
        String clean = value.trim();
        if (clean.isEmpty()) return fallback;
        if (clean.endsWith("/")) clean = clean.substring(0, clean.length() - 1);
        return clean.isEmpty() ? fallback : clean;
    }
}
