package org.devman.fieldops;

public final class EndpointSettingsTest {
    public static void main(String[] args) {
        expect("saved tailscale bridge",
                EndpointSettings.clean(" http://100.64.0.10:18443/ ", EndpointSettings.DEFAULT_BRIDGE_URL),
                "http://100.64.0.10:18443");
        expect("saved tailscale ollama",
                EndpointSettings.clean("http://100.64.0.20:11434", EndpointSettings.DEFAULT_OLLAMA_URL),
                "http://100.64.0.20:11434");
        expect("empty falls back",
                EndpointSettings.clean("  ", EndpointSettings.DEFAULT_BRIDGE_URL),
                EndpointSettings.DEFAULT_BRIDGE_URL);
        expect("null falls back",
                EndpointSettings.clean(null, EndpointSettings.DEFAULT_OLLAMA_URL),
                EndpointSettings.DEFAULT_OLLAMA_URL);
        System.out.println("EndpointSettingsTest: PASS");
    }

    private static void expect(String label, String actual, String expected) {
        if (!expected.equals(actual)) {
            throw new AssertionError(label + ": expected " + expected + " got " + actual);
        }
    }
}
