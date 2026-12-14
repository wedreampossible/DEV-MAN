package org.devman.fieldops;

public final class EndpointSettingsTest {
    public static void main(String[] args) {
        expect("saved tailscale bridge",
                EndpointSettings.clean(" http://198.51.100.41:18443/ ", EndpointSettings.DEFAULT_BRIDGE_URL),
                "http://198.51.100.41:18443");
        expect("saved tailscale ollama",
                EndpointSettings.clean("http://198.51.100.42:11434", EndpointSettings.DEFAULT_OLLAMA_URL),
                "http://198.51.100.42:11434");
        expect("saved nas bridge",
                EndpointSettings.clean(" http://dev-nas.local:18445/ ", EndpointSettings.DEFAULT_NAS_URL),
                "http://dev-nas.local:18445");
        expect("empty nas falls back",
                EndpointSettings.clean("   ", EndpointSettings.DEFAULT_NAS_URL),
                EndpointSettings.DEFAULT_NAS_URL);
        expect("derived jellyfin http url",
                EndpointSettings.serviceUrl("http://dev-nas.local:18445", 8096, ""),
                "http://dev-nas.local:8096");
        expect("derived jellyfin https tailscale serve url",
                EndpointSettings.serviceUrl("https://dev-nas.example:18445", 8096, ""),
                "https://dev-nas.example:8443");
        expect("derived nextcloud https tailscale serve url",
                EndpointSettings.serviceUrl("https://dev-nas.example:18445", 8444, ""),
                "https://dev-nas.example");
        expect("derived filebrowser https url",
                EndpointSettings.serviceUrl("https://dev-nas.example:18445/", 8088, "/"),
                "https://dev-nas.example:8088/");
        expect("derived filebrowser http url",
                EndpointSettings.serviceUrl("http://localhost:18445/", 8088, "/"),
                "http://localhost:8088/");
        expect("empty falls back",
                EndpointSettings.clean("  ", EndpointSettings.DEFAULT_BRIDGE_URL),
                EndpointSettings.DEFAULT_BRIDGE_URL);
        expect("bare ipv4 https keyboard autocorrect normalizes to http",
                EndpointSettings.clean("https://198.51.100.10:18443/", EndpointSettings.DEFAULT_BRIDGE_URL),
                "http://198.51.100.10:18443");
        expect("domain https preserved",
                EndpointSettings.clean("https://dev-nas.example:18445/", EndpointSettings.DEFAULT_NAS_URL),
                "https://dev-nas.example:18445");
        expect("null falls back",
                EndpointSettings.clean(null, EndpointSettings.DEFAULT_OLLAMA_URL),
                EndpointSettings.DEFAULT_OLLAMA_URL);
        expect("nas category default",
                EndpointSettings.normalizeNasCategory(null),
                "Chrome-Large-Files");
        expect("nas category case insensitive",
                EndpointSettings.normalizeNasCategory("ai-models-gguf"),
                "AI-Models-GGUF");
        expect("nas category recorded videos",
                EndpointSettings.normalizeNasCategory("Videos (Recorded)"),
                "Videos (Recorded)");
        expect("nas category rejects traversal to safe default",
                EndpointSettings.normalizeNasCategory("../etc/passwd"),
                "Chrome-Large-Files");
        java.util.List<String> wifiNas = EndpointSettings.orderedNasBases(
                "http://dev-nas.lan:18445/",
                "http://dev-nas.lan:18445",
                "https://dev-nas.example.invalid:18445/",
                "http://198.51.100.43:18445/",
                false);
        expect("wifi nas prefers configured/lan first",
                wifiNas.get(0),
                "http://dev-nas.lan:18445");
        java.util.List<String> lteNas = EndpointSettings.orderedNasBases(
                "http://dev-nas.lan:18445/",
                "http://dev-nas.lan:18445",
                "https://dev-nas.example.invalid:18445/",
                "http://198.51.100.43:18445/",
                true);
        expect("5g/lte nas prefers tailscale https first",
                lteNas.get(0),
                "https://dev-nas.example.invalid:18445");
        expect("5g/lte nas falls back to tailscale http second",
                lteNas.get(1),
                "http://198.51.100.43:18445");
        System.out.println("EndpointSettingsTest: PASS");
    }

    private static void expect(String label, String actual, String expected) {
        if (!expected.equals(actual)) {
            throw new AssertionError(label + ": expected " + expected + " got " + actual);
        }
    }
}
