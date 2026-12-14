package org.devman.fieldops;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.bluetooth.le.BluetoothLeScanner;
import android.bluetooth.le.ScanCallback;
import android.content.BroadcastReceiver;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.hardware.usb.UsbDevice;
import android.hardware.usb.UsbManager;
import android.location.Location;
import android.location.LocationManager;
import android.media.MediaPlayer;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;
import android.widget.Toast;
import android.widget.VideoView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TimeZone;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * DEV-OPS Mobile — Native Android Workbench for Rooted OnePlus + Kali NetHunter + USB OTG.
 * Mirrors all 5+1 desktop tabs with live USB OTG hot-plug auto-detection & automatic grey-out.
 */
public class MainActivity extends Activity {

    private final ExecutorService bg = Executors.newCachedThreadPool();
    private final Handler ui = new Handler(Looper.getMainLooper());

    private final Map<String, List<View>> deviceBoundViews = new HashMap<>();
    private final Map<String, LinearLayout> pillCards = new HashMap<>();
    private final Map<String, TextView> pillStatuses = new HashMap<>();
    private final List<Button> tabButtons = new ArrayList<>();
    private final List<View> tabPages = new ArrayList<>();
    private HorizontalScrollView tabScrollBar;

    private HardwareRegistry.Snapshot currentHw;
    private TextView lblActivity;
    private TextView lblTopBadges;
    private TextView consoleView;
    private ScrollView consoleScroll;
    private ScrollView mainPageScroll;
    private View aiConsoleCard;

    private SpectrumViews.FullSpectrumRadarView radarView;
    private SpectrumViews.BandTraceView otgTraceView;
    private SpectrumViews.BandTraceView sdrTraceView;

    private EditText entryLoRaDest;
    private EditText entryLoRaMsg;
    private TextView loraChatLog;

    private EditText entrySdrFreq;
    private EditText entryBridgeUrl;
    private EditText entryOllamaUrl;
    private EditText entryNasUrl;
    private EditText entryNasDownloadUrl;
    private Spinner spinnerNasCategory;
    private LinearLayout badgeNasServicesBox;
    private LinearLayout badgeNasPerfBox;
    private LinearLayout badgeNasRebootBox;
    private TextView lblNasServicesState;
    private TextView lblNasPerfState;
    private TextView lblNasRebootState;
    private TextView lblNasSummary;
    private EditText entryAiPrompt;
    private Spinner spinnerAiModel;

    private String latestDigestSummary = "";
    private String activeOllamaInfo = "";
    private String activeNasSummary = "";
    private String resolvedNasNextcloudUrl = "";
    private String activeNasResolvedBase = "";

    private static final int REQ_ALLOW_INSTALL_PACKAGES = 2501;
    private JSONObject bundledFleetDefaults = new JSONObject();
    private EditText entryAurgaLanUrl;
    private EditText entryAurgaLteUrl;
    private EditText entryUpdateLanUrl;
    private EditText entryUpdateLteUrl;
    private LinearLayout badgeAurgaLanBox;
    private LinearLayout badgeAurgaLteBox;
    private LinearLayout badgeAurgaStreamBox;
    private TextView lblAurgaLanState;
    private TextView lblAurgaLteState;
    private TextView lblAurgaStreamState;
    private TextView lblAurgaTransport;
    private Button btnBrowserKvm;
    private int castRefresh;
    private VideoView castPreview;
    private FrameLayout previewFrame;
    private Button previewStart, previewStop;
    private TextView previewStatus;
    private final Runnable noPreviewFrame = () ->
            stopPreview("No video frame. Check the broadcaster, USB link and ADB reverse.");
    private TextView lblDevRouterUpdateStatus;
    private DevRouterUpdater.KvmReachability lastKvmReachability;
    private File pendingVerifiedUpdateApk;
    private String pendingVerifiedUpdateSha;

    private final BroadcastReceiver usbReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            String act = intent != null ? intent.getAction() : "";
            if (UsbManager.ACTION_USB_DEVICE_ATTACHED.equals(act)
                    || UsbManager.ACTION_USB_DEVICE_DETACHED.equals(act)
                    || OtgSerialEngine.ACTION_USB_PERMISSION.equals(act)) {
                refreshHardwarePresence(true);
            }
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        loadBundledFleetDefaults();
        requestRuntimePermissionsIfNeeded();
        setContentView(buildRootLayout());

        IntentFilter f = new IntentFilter();
        f.addAction(UsbManager.ACTION_USB_DEVICE_ATTACHED);
        f.addAction(UsbManager.ACTION_USB_DEVICE_DETACHED);
        f.addAction(OtgSerialEngine.ACTION_USB_PERMISSION);
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(usbReceiver, f, Context.RECEIVER_NOT_EXPORTED);
        } else {
            registerReceiver(usbReceiver, f);
        }

        int initialTab = getIntent() != null ? getIntent().getIntExtra("open_tab", 0) : 0;
        if (initialTab < 0 || initialTab >= tabPages.size()) initialTab = 0;
        selectTab(initialTab);
        refreshHardwarePresence(false);
        refreshAurgaAndUpdaterStatus(false);
        if (getIntent() != null && getIntent().getBooleanExtra("auto_check_updates", false)) {
            selectTab(7);
            checkAndPullDevRouterUpdate(true);
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (intent != null && intent.hasExtra("open_tab")) {
            int t = intent.getIntExtra("open_tab", 0);
            if (t >= 0 && t < tabPages.size()) {
                selectTab(t);
            }
        }
        refreshHardwarePresence(true);
        refreshAurgaAndUpdaterStatus(false);
        if (intent != null && intent.getBooleanExtra("auto_check_updates", false)) {
            selectTab(7);
            checkAndPullDevRouterUpdate(true);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_ALLOW_INSTALL_PACKAGES
                && pendingVerifiedUpdateApk != null
                && pendingVerifiedUpdateSha != null
                && getPackageManager().canRequestPackageInstalls()) {
            launchVerifiedApkInstallIntent(pendingVerifiedUpdateApk, pendingVerifiedUpdateSha);
        }
    }

    private void loadBundledFleetDefaults() {
        try (InputStream is = getAssets().open("fleet-defaults.json");
             BufferedReader br = new BufferedReader(new InputStreamReader(is, StandardCharsets.UTF_8))) {
            StringBuilder sb = new StringBuilder();
            String ln;
            while ((ln = br.readLine()) != null) sb.append(ln);
            bundledFleetDefaults = new JSONObject(sb.toString());
        } catch (Exception ignored) {
            bundledFleetDefaults = new JSONObject();
        }
    }

    private String bundledDefault(String jsonKey, String fallback) {
        if (bundledFleetDefaults != null) {
            String val = bundledFleetDefaults.optString(jsonKey, "").trim();
            if (!val.isEmpty()) return val;
        }
        return fallback;
    }

    private String savedEndpointWithJsonDefault(String prefKey, String jsonKey, String fallback) {
        String effectiveDefault = EndpointSettings.clean(bundledDefault(jsonKey, fallback), fallback);
        SharedPreferences prefs = getSharedPreferences(EndpointSettings.PREFS_NAME, MODE_PRIVATE);
        String stored = prefs.getString(prefKey, null);
        if (stored == null || stored.trim().isEmpty() || fallback.equals(stored.trim())) {
            return effectiveDefault;
        }
        return EndpointSettings.clean(stored, effectiveDefault);
    }

    @Override
    protected void onPause() {
        stopPreview("Preview stopped while the app was in the background.");
        persistEndpointSettings();
        super.onPause();
    }

    private String savedEndpoint(String key, String fallback) {
        SharedPreferences prefs = getSharedPreferences(EndpointSettings.PREFS_NAME, MODE_PRIVATE);
        return EndpointSettings.clean(prefs.getString(key, fallback), fallback);
    }

    private void persistEndpointSettings() {
        SharedPreferences.Editor ed = getSharedPreferences(EndpointSettings.PREFS_NAME, MODE_PRIVATE).edit();
        boolean changed = false;
        if (entryBridgeUrl != null) {
            ed.putString(EndpointSettings.KEY_BRIDGE_URL,
                    EndpointSettings.clean(entryBridgeUrl.getText().toString(), EndpointSettings.DEFAULT_BRIDGE_URL));
            changed = true;
        }
        if (entryOllamaUrl != null) {
            ed.putString(EndpointSettings.KEY_OLLAMA_URL,
                    EndpointSettings.clean(entryOllamaUrl.getText().toString(), EndpointSettings.DEFAULT_OLLAMA_URL));
            changed = true;
        }
        if (entryNasUrl != null) {
            ed.putString(EndpointSettings.KEY_NAS_URL,
                    EndpointSettings.clean(entryNasUrl.getText().toString(),
                            bundledDefault("dev_nas_bridge_url", EndpointSettings.DEFAULT_NAS_URL)));
            changed = true;
        }
        if (entryAurgaLanUrl != null) {
            ed.putString(EndpointSettings.KEY_AURGA_LAN_URL,
                    EndpointSettings.clean(entryAurgaLanUrl.getText().toString(),
                            bundledDefault("aurga_cloud_lan_url", EndpointSettings.DEFAULT_AURGA_LAN_URL)));
            changed = true;
        }
        if (entryAurgaLteUrl != null) {
            ed.putString(EndpointSettings.KEY_AURGA_LTE_URL,
                    EndpointSettings.clean(entryAurgaLteUrl.getText().toString(),
                            bundledDefault("aurga_cloud_lte_url", EndpointSettings.DEFAULT_AURGA_LTE_URL)));
            changed = true;
        }
        if (entryUpdateLanUrl != null) {
            ed.putString(EndpointSettings.KEY_UPDATE_LAN_URL,
                    EndpointSettings.clean(entryUpdateLanUrl.getText().toString(),
                            bundledDefault("update_hub_lan_url", EndpointSettings.DEFAULT_UPDATE_LAN_URL)));
            changed = true;
        }
        if (entryUpdateLteUrl != null) {
            ed.putString(EndpointSettings.KEY_UPDATE_LTE_URL,
                    EndpointSettings.clean(entryUpdateLteUrl.getText().toString(),
                            bundledDefault("update_hub_lte_url", EndpointSettings.DEFAULT_UPDATE_LTE_URL)));
            changed = true;
        }
        if (changed) ed.apply();
    }

    private void watchEndpointField(EditText field) {
        field.addTextChangedListener(new TextWatcher() {
            @Override public void beforeTextChanged(CharSequence s, int start, int count, int after) { }
            @Override public void onTextChanged(CharSequence s, int start, int before, int count) { }
            @Override public void afterTextChanged(Editable s) { persistEndpointSettings(); }
        });
    }

    @Override
    protected void onDestroy() {
        castRefresh++;
        lastKvmReachability = null;
        stopPreview("Preview stopped.");
        super.onDestroy();
        try {
            unregisterReceiver(usbReceiver);
        } catch (Exception ignored) {
        }
        bg.shutdownNow();
    }

    private void requestRuntimePermissionsIfNeeded() {
        List<String> need = new ArrayList<>();
        need.add(Manifest.permission.ACCESS_FINE_LOCATION);
        need.add(Manifest.permission.ACCESS_COARSE_LOCATION);
        if (Build.VERSION.SDK_INT >= 31) {
            need.add(Manifest.permission.BLUETOOTH_SCAN);
            need.add(Manifest.permission.BLUETOOTH_CONNECT);
        }
        List<String> ask = new ArrayList<>();
        for (String p : need) {
            if (checkSelfPermission(p) != PackageManager.PERMISSION_GRANTED) {
                ask.add(p);
            }
        }
        if (!ask.isEmpty()) {
            requestPermissions(ask.toArray(new String[0]), 101);
        }
    }

    // ------------------------------------------------------------------
    // Dynamic OTG Auto-Detect & Grey-Out Engine
    // ------------------------------------------------------------------

    private <T extends View> T bindDevice(String devKey, T view) {
        List<View> list = deviceBoundViews.get(devKey);
        if (list == null) {
            list = new ArrayList<>();
            deviceBoundViews.put(devKey, list);
        }
        list.add(view);
        return view;
    }

    private void refreshHardwarePresence(boolean manualToast) {
        if (manualToast) {
            setActivity("Scanning OnePlus USB-C OTG bus, USB-reverse & Tailscale DEV-NODE bridge...");
        }
        persistEndpointSettings();
        final String bridgeUrl = entryBridgeUrl != null
                ? EndpointSettings.clean(entryBridgeUrl.getText().toString(), EndpointSettings.DEFAULT_BRIDGE_URL)
                : EndpointSettings.DEFAULT_BRIDGE_URL;
        final String ollamaUrl = entryOllamaUrl != null
                ? EndpointSettings.clean(entryOllamaUrl.getText().toString(), EndpointSettings.DEFAULT_OLLAMA_URL)
                : EndpointSettings.DEFAULT_OLLAMA_URL;
        final boolean onWifi = isOnWifiLanTransport();
        final String bridgeLanAlt = bundledDefault("rf_lab_lan_url", "");
        final String bridgeLteAlt = bundledDefault("rf_lab_lte_url", "");
        final String ollamaLanAlt = bundledDefault("dad_ollama_lan_url", "");
        final String ollamaLteAlt = bundledDefault("dad_ollama_lte_url", "");
        final String primaryBridge = (!onWifi && bridgeUrl.equals(bridgeLanAlt) && !bridgeLteAlt.isEmpty()) ? bridgeLteAlt : bridgeUrl;
        final String fallbackBridge = onWifi ? bridgeLteAlt : bridgeUrl;
        final String primaryOllama = (!onWifi && ollamaUrl.equals(ollamaLanAlt) && !ollamaLteAlt.isEmpty()) ? ollamaLteAlt : ollamaUrl;
        final String fallbackOllama = onWifi ? ollamaLteAlt : ollamaUrl;
        final String nasUrl = getNasBaseUrl();
        bg.execute(() -> {
            HardwareRegistry.Snapshot snap = HardwareRegistry.scan(MainActivity.this, false);
            HardwareRegistry.mergeRemoteBridge(snap, primaryBridge, fallbackBridge);
            final String ollamaProbe = HardwareRegistry.probeOllamaModels(primaryOllama, fallbackOllama);
            final String nasProbe = probeDevNasQuick(nasUrl);
            ui.post(() -> {
                activeOllamaInfo = ollamaProbe;
                activeNasSummary = nasProbe;
                if (lblNasSummary != null && !nasProbe.isEmpty()) {
                    lblNasSummary.setText(nasProbe);
                }
                applySnapshotToUi(snap, manualToast);
            });
        });
    }

    private void applySnapshotToUi(HardwareRegistry.Snapshot snap, boolean manual) {
        this.currentHw = snap;
        boolean anyC5 = isPresent(snap, HardwareRegistry.DEV_C5_WIFI6_KIT) || isPresent(snap, HardwareRegistry.DEV_C5_ZERO);
        boolean anyOtgMcu = anyC5 || isPresent(snap, HardwareRegistry.DEV_TDONGLE_S3);

        for (Map.Entry<String, List<View>> e : deviceBoundViews.entrySet()) {
            String key = e.getKey();
            boolean enabled;
            if ("c5_any".equals(key)) {
                enabled = anyC5;
            } else if ("otg_mcu_any".equals(key)) {
                enabled = anyOtgMcu;
            } else {
                enabled = isPresent(snap, key);
            }
            for (View v : e.getValue()) {
                v.setEnabled(enabled);
                v.setAlpha(enabled ? 1.0f : 0.36f);
            }
        }

        for (Map.Entry<String, HardwareRegistry.DeviceSlot> e : snap.slots.entrySet()) {
            String k = e.getKey();
            HardwareRegistry.DeviceSlot slot = e.getValue();
            LinearLayout card = pillCards.get(k);
            TextView st = pillStatuses.get(k);
            if (card != null && st != null) {
                card.setBackground(roundedBox(
                        slot.present ? Color.rgb(19, 44, 43) : Color.rgb(24, 29, 38),
                        slot.present ? Color.rgb(45, 125, 115) : Color.rgb(52, 62, 76),
                        8));
                card.setAlpha(slot.present ? 1.0f : 0.58f);
                st.setText(slot.detail);
                st.setTextColor(slot.present ? Color.rgb(82, 229, 199) : Color.rgb(122, 138, 158));
            }
        }

        String rootTag = snap.rootAvailable ? "ROOT: YES" : "ROOT: OTG-MODE";
        String bridgeTag = snap.remoteBridgeActive
                ? ("DEV-NODE STREAM: " + snap.remoteOnlineCount + " LIVE")
                : (snap.nethunterChrootAvailable ? "NETHUNTER: ACTIVE" : "KERNEL: " + snap.kernelRelease);
        String aiTag = "";
        if (activeOllamaInfo != null && !activeOllamaInfo.isEmpty()) {
            String[] parts = activeOllamaInfo.split("\\|", 3);
            if (parts.length >= 2) {
                aiTag = " · RTX 5080 AI: " + parts[1] + " MODELS";
            }
        }
        String nasTag = (activeNasSummary != null && activeNasSummary.startsWith("ONLINE")) ? " · DEV-NAS: LIVE" : "";
        lblTopBadges.setText(snap.onlineCount + "/8 Active (" + snap.localOnlineCount + " OTG · " + snap.remoteOnlineCount + " Remote) · " + bridgeTag + aiTag + nasTag + " · " + rootTag);

        if (isPresent(snap, HardwareRegistry.DEV_RTLSDR_V4)) {
            radarView.updateBand(0, 42, "V4 HF Ready");
            radarView.updateBand(1, 55, "V4 VHF");
            radarView.updateBand(2, 40, "ISM Ready");
            radarView.updateBand(4, 38, "1090M Ready");
        } else {
            radarView.updateBand(0, 0, "Unplugged");
            radarView.updateBand(1, 0, "Unplugged");
            radarView.updateBand(2, 0, "Unplugged");
            radarView.updateBand(4, 0, "Unplugged");
        }
        if (isPresent(snap, HardwareRegistry.DEV_HELTEC_LORA)) {
            radarView.updateBand(3, 62, "906.9M Live");
        } else {
            radarView.updateBand(3, 0, "Unplugged");
        }

        if (manual || snap.remoteBridgeActive || (activeOllamaInfo != null && !activeOllamaInfo.isEmpty())
                || (activeNasSummary != null && activeNasSummary.startsWith("ONLINE"))) {
            StringBuilder summary = new StringBuilder();
            summary.append("DEV-APP v" + installedVersionName() + " Live Link Status\n");
            if (snap.remoteBridgeActive) {
                summary.append("• DEV-NODE Bridge: ONLINE (" + snap.remoteBridgeUrl + ") — " + snap.remoteOnlineCount + "/8 radios live\n");
                if (snap.remoteRouterSummary != null && !snap.remoteRouterSummary.isEmpty()) {
                    summary.append("• Router: " + snap.remoteRouterSummary + "\n");
                }
                summary.append("• Home Guardian: " + snap.remoteHomeWifiStatus + "\n");
            } else {
                summary.append("• USB-C OTG Active: " + snap.localOnlineCount + "/8 (Remote bridge offline)\n");
            }
            if (activeOllamaInfo != null && !activeOllamaInfo.isEmpty()) {
                String[] parts = activeOllamaInfo.split("\\|", 3);
                if (parts.length == 3) {
                    summary.append("• DEV-BRAIN RTX 5080 AI: ONLINE (" + parts[0] + ") — " + parts[1] + " models: " + parts[2] + "\n");
                }
            }
            if (activeNasSummary != null && !activeNasSummary.isEmpty()) {
                summary.append("• DEV-NAS Vault: " + activeNasSummary.replace("\n", " | ") + "\n");
            }
            setConsole(summary.toString().trim());
            setActivity(snap.remoteBridgeActive
                    ? ("Live stream active: " + snap.onlineCount + "/8 radios + " + (activeOllamaInfo.isEmpty() ? "local mode" : "RTX 5080 AI online"))
                    : ("Auto-detect complete: " + snap.onlineCount + "/8 OTG devices active."));
        }
    }

    private boolean isRemote(HardwareRegistry.Snapshot s, String key) {
        if (s == null) return false;
        HardwareRegistry.DeviceSlot slot = s.slots.get(key);
        return slot != null && slot.present && slot.remote;
    }

    private String getBridgeBaseUrl() {
        persistEndpointSettings();
        return entryBridgeUrl != null
                ? EndpointSettings.clean(entryBridgeUrl.getText().toString(), EndpointSettings.DEFAULT_BRIDGE_URL)
                : EndpointSettings.DEFAULT_BRIDGE_URL;
    }

    private JSONObject callRemoteBridgeRpc(String action, JSONObject params, int readTimeoutMs) throws Exception {
        String url = getBridgeBaseUrl() + "/rpc";
        JSONObject reqBody = new JSONObject();
        reqBody.put("action", action);
        reqBody.put("params", params != null ? params : new JSONObject());
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setRequestMethod("POST");
        conn.setConnectTimeout(4500);
        conn.setReadTimeout(readTimeoutMs);
        conn.setDoOutput(true);
        conn.setRequestProperty("Content-Type", "application/json");
        try (OutputStream os = conn.getOutputStream()) {
            os.write(reqBody.toString().getBytes(StandardCharsets.UTF_8));
        }
        StringBuilder sb = new StringBuilder();
        try (BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
            String ln;
            while ((ln = br.readLine()) != null) sb.append(ln);
        } finally {
            conn.disconnect();
        }
        return new JSONObject(sb.toString());
    }

    private void openLiveWebCommandUi() {
        String url = getBridgeBaseUrl() + "/ui";
        try {
            Intent i = new Intent(Intent.ACTION_VIEW, Uri.parse(url));
            startActivity(i);
            setActivity("Opened DEV-NODE Live Web Command (" + url + ") for browser WebAudio SDR & 8-radio controls.");
        } catch (Exception e) {
            setActivity("Could not open browser for " + url + ": " + e.getMessage());
        }
    }

    private boolean isPresent(HardwareRegistry.Snapshot s, String key) {
        if (s == null) return false;
        HardwareRegistry.DeviceSlot slot = s.slots.get(key);
        return slot != null && slot.present;
    }

    private UsbDevice getUsbFor(String key) {
        if (currentHw == null) return null;
        HardwareRegistry.DeviceSlot slot = currentHw.slots.get(key);
        return slot != null ? slot.usbDevice : null;
    }

    // ------------------------------------------------------------------
    // Programmatic Dark-Theme UI Construction
    // ------------------------------------------------------------------

    private View buildRootLayout() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);
        root.setBackgroundColor(Color.rgb(13, 19, 28));

        // 1. Two-Row Full-Width Header Bar (Clean 1-line Toolbar + Full-Width Telemetry Strip)
        LinearLayout hdr = new LinearLayout(this);
        hdr.setOrientation(LinearLayout.VERTICAL);
        hdr.setBackgroundColor(Color.rgb(18, 27, 39));
        int p = dp(10);
        hdr.setPadding(p, dp(7), p, dp(7));

        LinearLayout hdrTop = new LinearLayout(this);
        hdrTop.setOrientation(LinearLayout.HORIZONTAL);
        hdrTop.setGravity(Gravity.CENTER_VERTICAL);

        TextView title = makeText("DEV-APP v" + installedVersionName(), 15.5f, Color.rgb(82, 229, 199), true);
        title.setSingleLine(true);
        title.setEllipsize(android.text.TextUtils.TruncateAt.END);
        hdrTop.addView(title, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));

        LinearLayout.LayoutParams hdrBtnLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        hdrBtnLp.setMargins(dp(2), 0, dp(2), 0);

        Button btnKvmJump = makeButton("🖥 KVM", true);
        btnKvmJump.setPadding(dp(8), dp(5), dp(8), dp(5));
        btnKvmJump.setOnClickListener(v -> {
            selectTab(7);
            refreshAurgaAndUpdaterStatus(true);
        });
        hdrTop.addView(btnKvmJump, hdrBtnLp);

        Button btnAiJump = makeButton("🤖 AI", false);
        btnAiJump.setPadding(dp(8), dp(5), dp(8), dp(5));
        btnAiJump.setOnClickListener(v -> {
            if (mainPageScroll != null && aiConsoleCard != null) {
                mainPageScroll.post(() -> mainPageScroll.smoothScrollTo(0, aiConsoleCard.getTop()));
            }
        });
        hdrTop.addView(btnAiJump, hdrBtnLp);

        Button btnWebUi = makeButton("🌐 UI", false);
        btnWebUi.setPadding(dp(8), dp(5), dp(8), dp(5));
        btnWebUi.setOnClickListener(v -> openLiveWebCommandUi());
        hdrTop.addView(btnWebUi, hdrBtnLp);

        Button btnRefresh = makeButton("⟳", true);
        btnRefresh.setPadding(dp(9), dp(5), dp(9), dp(5));
        btnRefresh.setOnClickListener(v -> {
            refreshHardwarePresence(true);
            refreshAurgaAndUpdaterStatus(false);
        });
        hdrTop.addView(btnRefresh);
        hdr.addView(hdrTop);

        lblTopBadges = makeText("RF Lab · DEV-NAS · DEV-CAST · Dual-GPU AI", 10.2f, Color.rgb(162, 184, 210), false);
        lblTopBadges.setMaxLines(2);
        lblTopBadges.setEllipsize(android.text.TextUtils.TruncateAt.END);
        lblTopBadges.setPadding(0, dp(3), 0, 0);
        hdr.addView(lblTopBadges);
        root.addView(hdr);

        lblActivity = makeText("Ready — Plug in T-Dongle-S3, RTL-SDR V4, Heltec LoRa V4, AR9271, BT 5.3 or ESP32-C5.", 10.8f, Color.rgb(125, 243, 218), false);
        lblActivity.setMaxLines(2);
        lblActivity.setEllipsize(android.text.TextUtils.TruncateAt.END);
        lblActivity.setPadding(dp(10), dp(4), dp(10), dp(4));
        lblActivity.setBackgroundColor(Color.rgb(15, 23, 34));
        root.addView(lblActivity);

        // 2. 8-Tab Scrollable Bar
        HorizontalScrollView tabScroll = new HorizontalScrollView(this);
        this.tabScrollBar = tabScroll;
        tabScroll.setHorizontalScrollBarEnabled(false);
        tabScroll.setBackgroundColor(Color.rgb(17, 25, 36));
        LinearLayout tabRow = new LinearLayout(this);
        tabRow.setOrientation(LinearLayout.HORIZONTAL);
        tabRow.setPadding(dp(6), dp(5), dp(6), dp(5));

        String[] tabNames = new String[]{
                "1 · Home & Scan",
                "2 · T-Dongle & Gear",
                "3 · Radio & Airplanes",
                "4 · LoRa 915M Chat",
                "5 · Wi-Fi Monitor",
                "6 · Phone Drivers",
                "7 · DEV-NAS Vault",
                "8 · DEV-CAST Live KVM, Wi-Fi & Updates"
        };
        for (int i = 0; i < tabNames.length; i++) {
            final int idx = i;
            Button tb = makeButton(tabNames[i], false);
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            lp.setMargins(dp(3), 0, dp(3), 0);
            tb.setOnClickListener(v -> selectTab(idx));
            tabButtons.add(tb);
            tabRow.addView(tb, lp);
        }
        tabScroll.addView(tabRow);
        root.addView(tabScroll);

        // 3. Unified Full-Screen Smooth ScrollView (Active Tab Cards + Dual-GPU AI & Live Console Card)
        ScrollView pageScroll = new ScrollView(this);
        this.mainPageScroll = pageScroll;
        pageScroll.setFillViewport(true);
        LinearLayout pageHolder = new LinearLayout(this);
        pageHolder.setOrientation(LinearLayout.VERTICAL);
        pageHolder.setPadding(dp(8), dp(6), dp(8), dp(12));

        tabPages.add(buildTab0FullSpectrum());
        tabPages.add(buildTab1TDongleAndC5());
        tabPages.add(buildTab2RtlSdrV4());
        tabPages.add(buildTab3LoRaMesh());
        tabPages.add(buildTab4MonitorAndDefensive());
        tabPages.add(buildTab5NetHunterDrivers());
        tabPages.add(buildTab6DevNas());
        tabPages.add(buildTab7AurgaAndUpdates());

        for (View pg : tabPages) {
            pageHolder.addView(pg);
        }

        // 4. Dual-GPU DEV-BRAIN RTX 5080 AI Coach & Live Console Card (Smoothly scrollable below active tab)
        aiConsoleCard = buildConsoleAndAiPane();
        LinearLayout.LayoutParams aiLp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        aiLp.setMargins(0, dp(8), 0, 0);
        pageHolder.addView(aiConsoleCard, aiLp);

        pageScroll.addView(pageHolder);
        root.addView(pageScroll, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1.0f));
        return root;
    }

    private void selectTab(int index) {
        if (index != 7) stopPreview("Preview stopped.");
        for (int i = 0; i < tabPages.size(); i++) {
            boolean active = (i == index);
            tabPages.get(i).setVisibility(active ? View.VISIBLE : View.GONE);
            Button b = tabButtons.get(i);
            b.setBackground(roundedBox(
                    active ? Color.rgb(24, 62, 59) : Color.rgb(24, 35, 50),
                    active ? Color.rgb(66, 196, 170) : Color.rgb(45, 65, 90),
                    7));
            b.setTextColor(active ? Color.rgb(125, 243, 218) : Color.rgb(185, 204, 226));
            if (active && tabScrollBar != null) {
                final Button activeBtn = b;
                tabScrollBar.post(() -> tabScrollBar.smoothScrollTo(Math.max(0, activeBtn.getLeft() - dp(16)), 0));
            }
        }
        if (mainPageScroll != null) {
            mainPageScroll.post(() -> mainPageScroll.scrollTo(0, 0));
        }
    }

    // ------------------------------------------------------------------
    // Tab 0: Full-Spectrum Situational Command (All 8 Devices + Phone Radios)
    // ------------------------------------------------------------------

    private View buildTab0FullSpectrum() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);

        // 8-Device OTG Auto-Detect Grid (4 rows x 2 cols on mobile screen)
        String[][] defs = new String[][]{
                {HardwareRegistry.DEV_TDONGLE_S3,   "LILYGO T-DONGLE-S3 (OTG HUD)"},
                {HardwareRegistry.DEV_HELTEC_LORA,  "HELTEC LORA V4 (915 MHz)"},
                {HardwareRegistry.DEV_RTLSDR_V4,    "RTL-SDR BLOG V4 (0.5-1766M)"},
                {HardwareRegistry.DEV_AR9271,       "AR9271 (wlan1 MONITOR)"},
                {HardwareRegistry.DEV_TPLINK_BT53,  "TP-LINK BT 5.3 LR (hci1)"},
                {HardwareRegistry.DEV_C5_WIFI6_KIT, "ESP32-C5-WIFI6-KIT (2.4/5G)"},
                {HardwareRegistry.DEV_C5_ZERO,      "ESP32-C5-ZERO (802.15.4)"},
                {HardwareRegistry.DEV_ESP32_CYD,    "ESP32 CYD 2.8\" (RECON)"}
        };
        for (int r = 0; r < 4; r++) {
            LinearLayout row = new LinearLayout(this);
            row.setOrientation(LinearLayout.HORIZONTAL);
            for (int c = 0; c < 2; c++) {
                String[] d = defs[r * 2 + c];
                LinearLayout pill = new LinearLayout(this);
                pill.setOrientation(LinearLayout.VERTICAL);
                pill.setPadding(dp(8), dp(5), dp(8), dp(5));
                pill.setBackground(roundedBox(Color.rgb(24, 29, 38), Color.rgb(52, 62, 76), 8));

                TextView h = makeText(d[1], 9.5f, Color.rgb(145, 168, 196), true);
                TextView v = makeText("Unplugged", 10.5f, Color.rgb(122, 138, 158), true);
                pill.addView(h);
                pill.addView(v);
                pillCards.put(d[0], pill);
                pillStatuses.put(d[0], v);

                LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
                lp.setMargins(dp(2), dp(2), dp(2), dp(2));
                row.addView(pill, lp);
            }
            box.addView(row);
        }

        radarView = new SpectrumViews.FullSpectrumRadarView(this);
        LinearLayout.LayoutParams rlp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(172));
        rlp.setMargins(0, dp(6), 0, dp(6));
        box.addView(radarView, rlp);

        LinearLayout act1 = new LinearLayout(this);
        act1.setOrientation(LinearLayout.HORIZONTAL);
        Button btnFull = makeButton("⚡ Full-Spectrum Sweep + GeoJSON", true);
        btnFull.setOnClickListener(v -> runFullSpectrumSweep());
        act1.addView(btnFull, weight1());

        Button btnBt53 = makeButton("🔵 Scan BT 5.3 Long-Range", false);
        btnBt53.setOnClickListener(v -> runBluetooth53Scan());
        act1.addView(btnBt53, weight1());
        box.addView(act1);

        return box;
    }

    // ------------------------------------------------------------------
    // Tab 1: LILYGO T-Dongle-S3 Android OTG Companion & ESP32-C5 Scouts
    // ------------------------------------------------------------------

    private View buildTab1TDongleAndC5() {
        LinearLayout box = makePanel();
        box.addView(makeText("LILYGO T-Dongle-S3 Android USB-C OTG Companion (v2.1 CDCOnBoot=1)", 13f, Color.rgb(125, 243, 218), true));
        box.addView(makeText("Plug T-Dongle-S3 directly into your OnePlus USB-C port. Unplugged buttons stay greyed out until detected.", 10.5f, Color.rgb(155, 176, 202), false));

        LinearLayout r1 = new LinearLayout(this);
        Button bGrant = bindDevice(HardwareRegistry.DEV_TDONGLE_S3, makeButton("🔑 OTG STATUS", true));
        bGrant.setOnClickListener(v -> runTDongleCommand("STATUS", "\"resp\":\"status\"", 5000));
        r1.addView(bGrant, weight1());

        Button bQuickScan = bindDevice(HardwareRegistry.DEV_TDONGLE_S3, makeButton("⚡ OTG SCAN (Wi-Fi+BLE)", true));
        bQuickScan.setOnClickListener(v -> runTDongleCommand("SCAN", "\"resp\":\"scan\"", 9500));
        r1.addView(bQuickScan, weight1());
        box.addView(r1);

        LinearLayout r1b = new LinearLayout(this);
        Button bSdLog = bindDevice(HardwareRegistry.DEV_TDONGLE_S3, makeButton("📋 OTG SD_LOG Status", false));
        bSdLog.setOnClickListener(v -> runTDongleCommand("SD_LOG", "\"resp\":\"sd_log\"", 4500));
        r1b.addView(bSdLog, weight1());

        Button bFlip = bindDevice(HardwareRegistry.DEV_TDONGLE_S3, makeButton("🖥 Flip Dongle LCD Page", false));
        bFlip.setOnClickListener(v -> runTDongleCommand("HUD NEXT", "\"resp\":\"hud\"", 3500));
        r1b.addView(bFlip, weight1());
        box.addView(r1b);

        LinearLayout r2 = new LinearLayout(this);
        Button bWifi = bindDevice(HardwareRegistry.DEV_TDONGLE_S3, makeButton("📡 OTG Wi-Fi AP Sweep", true));
        bWifi.setOnClickListener(v -> runTDongleCommand("SCAN WIFI", "\"resp\":\"wifi_scan\"", 8000));
        r2.addView(bWifi, weight1());

        Button bBle = bindDevice(HardwareRegistry.DEV_TDONGLE_S3, makeButton("🔵 OTG BLE 5.0 Radar", false));
        bBle.setOnClickListener(v -> runTDongleCommand("SCAN BLE", "\"resp\":\"ble_scan\"", 6500));
        r2.addView(bBle, weight1());
        box.addView(r2);

        LinearLayout r3 = new LinearLayout(this);
        Button bSpec = bindDevice(HardwareRegistry.DEV_TDONGLE_S3, makeButton("📊 OTG 2.4G Ch 1-14 Spectrum", false));
        bSpec.setOnClickListener(v -> runTDongleSpectrum());
        r3.addView(bSpec, weight1());

        Button bSd = bindDevice(HardwareRegistry.DEV_TDONGLE_S3, makeButton("💾 Dump Dongle microSD Log", false));
        bSd.setOnClickListener(v -> runTDongleCommand("SD DUMP", null, 7000));
        r3.addView(bSd, weight1());
        box.addView(r3);

        otgTraceView = new SpectrumViews.BandTraceView(this);
        LinearLayout.LayoutParams tlp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(115));
        tlp.setMargins(0, dp(6), 0, dp(6));
        box.addView(otgTraceView, tlp);

        box.addView(makeText("Waveshare ESP32-C5 Dual-Band Wi-Fi 6 (2.4/5 GHz 802.11ax) + 802.15.4 Zigbee/Thread", 12.5f, Color.rgb(220, 232, 247), true));
        Button bC5 = bindDevice("c5_any", makeButton("📡 Poll Live ESP32-C5 Wi-Fi 6 & Zigbee/Thread Telemetry (9s)", true));
        bC5.setOnClickListener(v -> pollEsp32C5Telemetry());
        box.addView(bC5);

        return box;
    }

    // ------------------------------------------------------------------
    // Tab 2: RTL-SDR Blog V4 (Air Traffic, Satellites, Radio, Spectrum)
    // ------------------------------------------------------------------

    private View buildTab2RtlSdrV4() {
        LinearLayout box = makePanel();
        box.addView(makeText("RTL-SDR Blog V4 (0.5–1766 MHz · R828D + HF Upconverter + 4.5V Bias-Tee)", 13f, Color.rgb(125, 243, 218), true));

        LinearLayout tuneRow = new LinearLayout(this);
        tuneRow.setGravity(Gravity.CENTER_VERTICAL);
        entrySdrFreq = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeEdit("101.500", "MHz"));
        entrySdrFreq.setInputType(InputType.TYPE_CLASS_NUMBER | InputType.TYPE_NUMBER_FLAG_DECIMAL);
        tuneRow.addView(entrySdrFreq, new LinearLayout.LayoutParams(dp(95), ViewGroup.LayoutParams.WRAP_CONTENT));

        Button bTune = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("▶ Tune Audio", true));
        bTune.setOnClickListener(v -> runRtlSdrTask("audio"));
        tuneRow.addView(bTune, weight1());

        Button bStop = makeButton("■ Free SDR", false);
        bStop.setOnClickListener(v -> runRtlSdrTask("stop"));
        tuneRow.addView(bStop);
        box.addView(tuneRow);

        LinearLayout g1 = new LinearLayout(this);
        Button bAdsb = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("✈ 1090 MHz ADS-B Aircraft", true));
        bAdsb.setOnClickListener(v -> runRtlSdrTask("adsb"));
        g1.addView(bAdsb, weight1());

        Button bIsm = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("🌡 315/433/915 ISM & TPMS", true));
        bIsm.setOnClickListener(v -> runRtlSdrTask("ism433"));
        g1.addView(bIsm, weight1());
        box.addView(g1);

        LinearLayout g2 = new LinearLayout(this);
        Button bAprs = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("📻 144.39 MHz APRS/EAS", false));
        bAprs.setOnClickListener(v -> runRtlSdrTask("aprs"));
        g2.addView(bAprs, weight1());

        Button bTcp = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("🌐 Start/Probe rtl_tcp :1234", false));
        bTcp.setOnClickListener(v -> runRtlTcpStartOrProbe());
        g2.addView(bTcp, weight1());
        box.addView(g2);

        LinearLayout g3 = new LinearLayout(this);
        Button bBtOn = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("⚡ 4.5V Bias-Tee ON", false));
        bBtOn.setOnClickListener(v -> runRtlSdrTask("biast_on"));
        g3.addView(bBtOn, weight1());

        Button bBtOff = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("Bias-Tee OFF", false));
        bBtOff.setOnClickListener(v -> runRtlSdrTask("biast_off"));
        g3.addView(bBtOff, weight1());
        box.addView(g3);

        LinearLayout swRow = new LinearLayout(this);
        Button swFm = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("Sweep FM 88-108", false));
        swFm.setOnClickListener(v -> runSdrSweep(88.0, 108.0, "200k"));
        swRow.addView(swFm, weight1());

        Button swAir = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("Airband 118-136", false));
        swAir.setOnClickListener(v -> runSdrSweep(118.0, 136.0, "150k"));
        swRow.addView(swAir, weight1());

        Button swLora = bindDevice(HardwareRegistry.DEV_RTLSDR_V4, makeButton("LoRa 902-928", false));
        swLora.setOnClickListener(v -> runSdrSweep(902.0, 928.0, "250k"));
        swRow.addView(swLora, weight1());
        box.addView(swRow);

        sdrTraceView = new SpectrumViews.BandTraceView(this);
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(125));
        slp.setMargins(0, dp(6), 0, 0);
        box.addView(sdrTraceView, slp);
        return box;
    }

    // ------------------------------------------------------------------
    // Tab 3: Heltec WiFi LoRa 32 V4 Two-Way 915 MHz Meshtastic Radio
    // ------------------------------------------------------------------

    private View buildTab3LoRaMesh() {
        LinearLayout box = makePanel();
        box.addView(makeText("Heltec WiFi LoRa 32 V4 · 915 MHz Meshtastic Mesh & Two-Way Messenger", 13f, Color.rgb(125, 243, 218), true));
        box.addView(makeText("Pure-Java 0x94 0xC3 Protobuf OTG driver + NetHunter bridge. Scans for active nodes & transmits 906.875 MHz LongFast messages with ACK tracking.", 10.5f, Color.rgb(155, 176, 202), false));

        Button bScan = bindDevice(HardwareRegistry.DEV_HELTEC_LORA, makeButton("🔍 Scan 915 MHz Airwaves for Active Mesh Nodes (12s)", true));
        bScan.setOnClickListener(v -> runLoRaScan());
        box.addView(bScan);

        LinearLayout destRow = new LinearLayout(this);
        destRow.setGravity(Gravity.CENTER_VERTICAL);
        destRow.addView(makeText("To: ", 12f, Color.WHITE, true));
        entryLoRaDest = bindDevice(HardwareRegistry.DEV_HELTEC_LORA, makeEdit("^all", "^all or !nodeId"));
        destRow.addView(entryLoRaDest, weight1());
        box.addView(destRow);

        LinearLayout msgRow = new LinearLayout(this);
        entryLoRaMsg = bindDevice(HardwareRegistry.DEV_HELTEC_LORA, makeEdit("", "Type 915 MHz LoRa message..."));
        msgRow.addView(entryLoRaMsg, weight1());

        Button bSend = bindDevice(HardwareRegistry.DEV_HELTEC_LORA, makeButton("📨 Send + Listen 15s", true));
        bSend.setOnClickListener(v -> runLoRaSend());
        msgRow.addView(bSend);
        box.addView(msgRow);

        loraChatLog = makeText("LoRa Mesh Log: Plug in Heltec V4 over OTG to scan nodes & chat.", 11f, Color.rgb(218, 234, 250), false);
        loraChatLog.setTypeface(Typeface.MONOSPACE);
        loraChatLog.setPadding(dp(8), dp(8), dp(8), dp(8));
        loraChatLog.setBackground(roundedBox(Color.rgb(11, 16, 24), Color.rgb(38, 55, 75), 6));
        box.addView(loraChatLog);
        return box;
    }

    // ------------------------------------------------------------------
    // Tab 4: AR9271 Monitor Mode, ESP32 CYD & Defensive Hardening Lab
    // ------------------------------------------------------------------

    private View buildTab4MonitorAndDefensive() {
        LinearLayout box = makePanel();
        box.addView(makeText("AR9271 (wlan1) NetHunter Passive Monitor Mode & ESP32 CYD Recon", 13f, Color.rgb(125, 243, 218), true));

        LinearLayout arRow = new LinearLayout(this);
        for (final int ch : new int[]{1, 6, 11}) {
            Button b = bindDevice(HardwareRegistry.DEV_AR9271, makeButton("wlan1 Mon Ch " + ch, ch == 6));
            b.setOnClickListener(v -> runAr9271Sweep(ch));
            arRow.addView(b, weight1());
        }
        box.addView(arRow);

        LinearLayout cydRow = new LinearLayout(this);
        Button bCydAp = bindDevice(HardwareRegistry.DEV_ESP32_CYD, makeButton("CYD AP Scan", false));
        bCydAp.setOnClickListener(v -> runCydOtg("scanap"));
        cydRow.addView(bCydAp, weight1());

        Button bCydWatch = bindDevice(HardwareRegistry.DEV_ESP32_CYD, makeButton("CYD Mgmt Watch", false));
        bCydWatch.setOnClickListener(v -> runCydOtg("sniffdeauth"));
        cydRow.addView(bCydWatch, weight1());

        Button bCydProbe = bindDevice(HardwareRegistry.DEV_ESP32_CYD, makeButton("CYD Probe Watch", false));
        bCydProbe.setOnClickListener(v -> runCydOtg("sniffprobe"));
        cydRow.addView(bCydProbe, weight1());
        box.addView(cydRow);

        box.addView(makeText("Defensive Wireless Security Posture & Hardening Playbooks", 12.5f, Color.rgb(220, 232, 247), true));
        LinearLayout pRow = new LinearLayout(this);
        Button g1 = makeButton("Guide: 802.11w PMF + WPA3", false);
        g1.setOnClickListener(v -> setConsole(
                "# Hardening Playbook: IEEE 802.11w PMF & WPA3-SAE\n\n"
                + "uci set wireless.default_radio0.encryption='sae'\n"
                + "uci set wireless.default_radio0.ieee80211w='2'\n"
                + "uci set wireless.default_radio0.wps_pushbutton='0'\n"
                + "uci commit wireless && wifi reload\n\n"
                + "Protects management frames cryptographically and eliminates offline PSK/PMKID dictionary attacks."));
        pRow.addView(g1, weight1());

        Button g2 = makeButton("Guide: LoRa & Zigbee AES", false);
        g2.setOnClickListener(v -> setConsole(
                "# Hardening Playbook: 915 MHz LoRa Meshtastic & IEEE 802.15.4\n\n"
                + "1. Meshtastic Private Channels: Generate a 32-byte random AES-256-CTR PSK (`meshtastic --ch-set psk random --ch-index 1`).\n"
                + "2. Zigbee 3.0 / Thread: Enforce install-code Trust Center Link Keys (AES-128-CCM*) and frame-counter replay protection.\n"
                + "3. Retire legacy WEP and static 433 MHz OOK remotes."));
        pRow.addView(g2, weight1());
        box.addView(pRow);

        return box;
    }

    // ------------------------------------------------------------------
    // Tab 5: Kali NetHunter Kernel & Bundled Firmware/Driver Provisioner
    // ------------------------------------------------------------------

    private boolean isOnePlus7ProHoldDevice() {
        String model = Build.MODEL != null ? Build.MODEL.toUpperCase(Locale.US) : "";
        String dev = Build.DEVICE != null ? Build.DEVICE.toUpperCase(Locale.US) : "";
        return model.contains("GM191") || model.contains("ONEPLUS 7 PRO") || dev.contains("GUACAMOLE");
    }

    private View buildTab5NetHunterDrivers() {
        LinearLayout box = makePanel();
        box.addView(makeText("Rooted OnePlus & Kali NetHunter Kernel Driver / Firmware Center", 13f, Color.rgb(125, 243, 218), true));

        LinearLayout holdBanner = new LinearLayout(this);
        holdBanner.setOrientation(LinearLayout.VERTICAL);
        holdBanner.setPadding(dp(8), dp(6), dp(8), dp(6));
        holdBanner.setBackground(roundedBox(Color.rgb(42, 34, 16), Color.rgb(198, 152, 48), 7));
        holdBanner.addView(makeText("OnePlus 7 Pro Advanced Kernel Checks: Standby / On Hold", 11.5f, Color.rgb(252, 211, 77), true));
        holdBanner.addView(makeText("USB-OTG & hardware bridge classes remain compiled and preserved. Privileged root/kernel/chroot operations are safely held on standby.", 10.2f, Color.rgb(238, 224, 185), false));
        LinearLayout.LayoutParams hlp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        hlp.setMargins(0, dp(4), 0, dp(6));
        box.addView(holdBanner, hlp);

        box.addView(makeText(
                "Includes bundled open-source kernel firmware blobs inside this APK:\n"
                + " • ath9k_htc/htc_9271-1.4.0.fw (Qualcomm Atheros AR9271 802.11n Monitor)\n"
                + " • rtl_bt/rtl8761bu_fw.bin + config (TP-Link USB Bluetooth 5.3 Long-Range)\n"
                + " • RTL-SDR Blog V4 dvb_usb_rtl28xxu unbinder + CDC-ACM / CH340 / CH343 / CP210x loader\n"
                + "Installs safely via systemless /data/adb/modules/devnode_rf_firmware + live firmware_class path!",
                10.8f, Color.rgb(175, 196, 220), false));

        Button bAudit = makeButton("🔍 Audit OnePlus Kernel Modules, Firmware & NetHunter Tools", true);
        bAudit.setOnClickListener(v -> {
            if (isOnePlus7ProHoldDevice()) {
                setConsole("OnePlus 7 Pro Advanced Kernel Checks: Standby / On Hold\nPrivileged root/kernel/chroot probes are safely paused on GM1911.");
                setActivity("OnePlus 7 Pro Advanced Kernel Checks: Standby / On Hold.");
                return;
            }
            setActivity("Auditing rooted OnePlus kernel & Kali NetHunter environment...");
            bg.execute(() -> {
                String out = NetHunterRootBridge.auditKernelAndDrivers();
                ui.post(() -> {
                    setConsole(out);
                    setActivity("NetHunter kernel & driver audit complete.");
                });
            });
        });
        box.addView(bAudit);

        Button bInstallFw = makeButton("⚙️ Install Bundled AR9271 + BT 5.3 Firmware & Activate Kernel Drivers", true);
        bInstallFw.setOnClickListener(v -> {
            if (isOnePlus7ProHoldDevice()) {
                setConsole("OnePlus 7 Pro Advanced Kernel Checks: Standby / On Hold\nPrivileged firmware/kernel writes are safely paused on GM1911.");
                setActivity("OnePlus 7 Pro Advanced Kernel Checks: Standby / On Hold.");
                return;
            }
            setActivity("Installing bundled firmware & activating NetHunter USB/RF drivers...");
            bg.execute(() -> {
                String out = NetHunterRootBridge.installBundledFirmwareAndLoadDrivers(MainActivity.this);
                ui.post(() -> {
                    setConsole(out);
                    refreshHardwarePresence(false);
                    setActivity("Bundled firmware & kernel drivers activated.");
                });
            });
        });
        box.addView(bInstallFw);

        Button bInstallChroot = makeButton("📦 Install SDR / LoRa / Monitor Packages in Kali NetHunter Chroot", false);
        bInstallChroot.setOnClickListener(v -> {
            if (isOnePlus7ProHoldDevice()) {
                setConsole("OnePlus 7 Pro Advanced Kernel Checks: Standby / On Hold\nChroot modifications are safely paused on GM1911.");
                setActivity("OnePlus 7 Pro Advanced Kernel Checks: Standby / On Hold.");
                return;
            }
            setActivity("Installing rtl-sdr, rtl-433, readsb, tshark, meshtastic, esptool in NetHunter chroot...");
            bg.execute(() -> {
                String out = NetHunterRootBridge.installNetHunterChrootPackages();
                ui.post(() -> {
                    setConsole(out);
                    setActivity("Kali NetHunter chroot RF package setup finished.");
                });
            });
        });
        box.addView(bInstallChroot);

        return box;
    }

    // ------------------------------------------------------------------
    // Tab 6: DEV-NAS Stream, Files, Downloads & OpenWrt DEV-ROUTER
    // ------------------------------------------------------------------

    private View buildTab6DevNas() {
        LinearLayout box = makePanel();
        box.addView(makeText("DEV-NAS 24/7 NVMe-Buffered Media & Download Center", 12.6f, Color.rgb(125, 243, 218), true));

        LinearLayout nasBadgeRow = new LinearLayout(this);
        nasBadgeRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams bglp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        bglp.setMargins(0, dp(3), 0, dp(4));

        badgeNasServicesBox = makeBadgePill("DEV-NAS Services", "CHECKING...");
        lblNasServicesState = (TextView) badgeNasServicesBox.getChildAt(1);
        nasBadgeRow.addView(badgeNasServicesBox, weight1());

        badgeNasPerfBox = makeBadgePill("Perf & 2.5GbE", "CHECKING...");
        lblNasPerfState = (TextView) badgeNasPerfBox.getChildAt(1);
        nasBadgeRow.addView(badgeNasPerfBox, weight1());

        badgeNasRebootBox = makeBadgePill("Auto-Upgrade", "CHECKING...");
        lblNasRebootState = (TextView) badgeNasRebootBox.getChildAt(1);
        nasBadgeRow.addView(badgeNasRebootBox, weight1());
        box.addView(nasBadgeRow, bglp);

        LinearLayout nasUrlRow = new LinearLayout(this);
        nasUrlRow.setGravity(Gravity.CENTER_VERTICAL);
        nasUrlRow.addView(makeText("DEV-NAS: ", 11f, Color.rgb(125, 243, 218), true));
        entryNasUrl = makeEdit(savedEndpointWithJsonDefault(EndpointSettings.KEY_NAS_URL, "dev_nas_bridge_url", EndpointSettings.DEFAULT_NAS_URL), "http://<lan-or-tailscale>:18445");
        watchEndpointField(entryNasUrl);
        nasUrlRow.addView(entryNasUrl, weight1());
        Button bRefreshNas = makeButton("⟳ Check NAS", true);
        bRefreshNas.setOnClickListener(v -> refreshDevNasFull());
        nasUrlRow.addView(bRefreshNas);
        box.addView(nasUrlRow);

        lblNasSummary = makeText("Tap 'Check NAS' for live 12/12 service health, Performance Mode, Reboot Needed status, 256 GB NVMe Turbo Buffer & 1 TB SSD Vault telemetry.", 10.4f, Color.rgb(218, 234, 250), false);
        lblNasSummary.setTypeface(Typeface.MONOSPACE);
        lblNasSummary.setPadding(dp(8), dp(6), dp(8), dp(6));
        lblNasSummary.setBackground(roundedBox(Color.rgb(11, 16, 24), Color.rgb(38, 55, 75), 6));
        LinearLayout.LayoutParams slp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        slp.setMargins(0, dp(4), 0, dp(5));
        box.addView(lblNasSummary, slp);

        LinearLayout catRow = new LinearLayout(this);
        catRow.setGravity(Gravity.CENTER_VERTICAL);
        catRow.addView(makeText("Target Folder: ", 10.6f, Color.rgb(162, 188, 220), true));
        spinnerNasCategory = new Spinner(this);
        spinnerNasCategory.setBackground(roundedBox(Color.rgb(14, 22, 33), Color.rgb(45, 64, 87), 7));
        spinnerNasCategory.setPadding(dp(8), dp(2), dp(8), dp(2));
        ArrayAdapter<String> catAdapter = new ArrayAdapter<String>(this, android.R.layout.simple_spinner_item, EndpointSettings.NAS_DOWNLOAD_CATEGORIES) {
            @Override
            public View getView(int position, View convertView, ViewGroup parent) {
                TextView tv = (TextView) super.getView(position, convertView, parent);
                tv.setTextColor(Color.rgb(235, 243, 252));
                tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.5f);
                tv.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
                tv.setSingleLine(true);
                tv.setPadding(dp(4), dp(4), dp(4), dp(4));
                return tv;
            }

            @Override
            public View getDropDownView(int position, View convertView, ViewGroup parent) {
                TextView tv = (TextView) super.getDropDownView(position, convertView, parent);
                tv.setBackgroundColor(Color.rgb(14, 22, 33));
                tv.setTextColor(Color.rgb(235, 243, 252));
                tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.0f);
                tv.setTypeface(Typeface.MONOSPACE);
                tv.setPadding(dp(12), dp(8), dp(12), dp(8));
                return tv;
            }
        };
        spinnerNasCategory.setAdapter(catAdapter);
        catRow.addView(spinnerNasCategory, weight1());
        box.addView(catRow);

        LinearLayout dlRow = new LinearLayout(this);
        dlRow.setGravity(Gravity.CENTER_VERTICAL);
        dlRow.addView(makeText("NVMe Queue: ", 10.6f, Color.rgb(220, 232, 247), true));
        entryNasDownloadUrl = makeEdit("", "https://example.org/file.iso or magnet:?xt=...");
        dlRow.addView(entryNasDownloadUrl, weight1());
        Button bQueueDl = makeButton("⬇ NVMe Buffer", true);
        bQueueDl.setOnClickListener(v -> queueDevNasDownload());
        dlRow.addView(bQueueDl);
        box.addView(dlRow);

        LinearLayout launchRow1 = new LinearLayout(this);
        Button bJellyfin = makeButton("🎬 Open Jellyfin", true);
        bJellyfin.setOnClickListener(v -> openExternalNasUrl(EndpointSettings.serviceUrl(effectiveNasBaseUrl(), 8096, ""), "Jellyfin Media Server"));
        launchRow1.addView(bJellyfin, weight1());

        Button bNextcloud = makeButton("☁️ Open Nextcloud", true);
        bNextcloud.setOnClickListener(v -> {
            String target = (resolvedNasNextcloudUrl != null && !resolvedNasNextcloudUrl.isEmpty())
                    ? resolvedNasNextcloudUrl
                    : EndpointSettings.serviceUrl(effectiveNasBaseUrl(), 8444, "");
            openExternalNasUrl(target, "DEV-NAS Nextcloud");
        });
        launchRow1.addView(bNextcloud, weight1());
        box.addView(launchRow1);

        LinearLayout launchRow2 = new LinearLayout(this);
        Button bAriaNg = makeButton("⬇ AriaNg (:6880)", false);
        bAriaNg.setOnClickListener(v -> openExternalNasUrl(EndpointSettings.serviceUrl(effectiveNasBaseUrl(), 6880, ""), "DEV-NAS AriaNg"));
        launchRow2.addView(bAriaNg, weight1());

        Button bFileBrowser = makeButton("📁 FileBrowser (:8088)", false);
        bFileBrowser.setOnClickListener(v -> openExternalNasUrl(EndpointSettings.serviceUrl(effectiveNasBaseUrl(), 8088, ""), "DEV-NAS FileBrowser"));
        launchRow2.addView(bFileBrowser, weight1());
        box.addView(launchRow2);

        return box;
    }

    // ------------------------------------------------------------------
    // Tab 7 (UI Tab 8): DEV-CAST & DEV-ROUTER Self-Update Hub
    // ------------------------------------------------------------------

    private View buildTab7AurgaAndUpdates() {
        LinearLayout outer = new LinearLayout(this);
        outer.setOrientation(LinearLayout.VERTICAL);

        // Physical target, stock client and separate local playback.
        LinearLayout kvmCard = makePanel();
        kvmCard.addView(makeText("DEV-CAST physical HDMI target", 13f, Color.rgb(125, 243, 218), true));
        lblAurgaTransport = makeText("Checking device and relay readings…", 10.5f, Color.rgb(175, 198, 224), true);
        kvmCard.addView(lblAurgaTransport);

        LinearLayout badgeRow = new LinearLayout(this);
        badgeRow.setOrientation(LinearLayout.HORIZONTAL);

        badgeAurgaLanBox = makeBadgePill("LAN / Wi-Fi Cloud", "CHECKING...");
        lblAurgaLanState = (TextView) badgeAurgaLanBox.getChildAt(1);
        badgeRow.addView(badgeAurgaLanBox, weight1());

        badgeAurgaLteBox = makeBadgePill("VPN cloud", "CHECKING...");
        lblAurgaLteState = (TextView) badgeAurgaLteBox.getChildAt(1);
        badgeRow.addView(badgeAurgaLteBox, weight1());

        badgeAurgaStreamBox = makeBadgePill("Relay TCP", "CHECKING...");
        lblAurgaStreamState = (TextView) badgeAurgaStreamBox.getChildAt(1);
        badgeRow.addView(badgeAurgaStreamBox, weight1());
        kvmCard.addView(badgeRow);

        LinearLayout aurgaLanRow = new LinearLayout(this);
        aurgaLanRow.setGravity(Gravity.CENTER_VERTICAL);
        aurgaLanRow.addView(makeText("LAN Cloud: ", 10.5f, Color.rgb(125, 243, 218), true));
        entryAurgaLanUrl = makeEdit(
                savedEndpointWithJsonDefault(EndpointSettings.KEY_AURGA_LAN_URL, "aurga_cloud_lan_url", EndpointSettings.DEFAULT_AURGA_LAN_URL),
                "http://dev-router.lan:18480");
        watchEndpointField(entryAurgaLanUrl);
        aurgaLanRow.addView(entryAurgaLanUrl, weight1());
        kvmCard.addView(aurgaLanRow);

        LinearLayout aurgaLteRow = new LinearLayout(this);
        aurgaLteRow.setGravity(Gravity.CENTER_VERTICAL);
        aurgaLteRow.addView(makeText("5G/LTE Cloud: ", 10.5f, Color.rgb(176, 198, 255), true));
        entryAurgaLteUrl = makeEdit(
                savedEndpointWithJsonDefault(EndpointSettings.KEY_AURGA_LTE_URL, "aurga_cloud_lte_url", EndpointSettings.DEFAULT_AURGA_LTE_URL),
                "https://dev-node.example.invalid:8448");
        watchEndpointField(entryAurgaLteUrl);
        aurgaLteRow.addView(entryAurgaLteUrl, weight1());
        kvmCard.addView(aurgaLteRow);

        Button btnOpenAurga = makeButton("Open stock AURGA Viewer for HDMI and control", true);
        btnOpenAurga.setOnClickListener(v -> openStockViewer());
        LinearLayout.LayoutParams fullBtnLp1 = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        fullBtnLp1.setMargins(dp(3), dp(4), dp(3), dp(2));
        kvmCard.addView(btnOpenAurga, fullBtnLp1);

        LinearLayout kvmActRow = new LinearLayout(this);
        btnBrowserKvm = makeButton("DEV-NODE Local Desktop", false);
        btnBrowserKvm.setEnabled(false);
        btnBrowserKvm.setOnClickListener(v -> openBrowserRemoteKvm());
        kvmActRow.addView(btnBrowserKvm, weight1());

        Button btnProbeKvm = makeButton("🔄 Probe KVM & Hub", false);
        btnProbeKvm.setOnClickListener(v -> refreshAurgaAndUpdaterStatus(true));
        kvmActRow.addView(btnProbeKvm, weight1());
        kvmCard.addView(kvmActRow);
        LinearLayout wifiRow = new LinearLayout(this);
        Button wifi = makeButton("Phone Wi-Fi settings", false);
        wifi.setOnClickListener(v -> {
            try {
                startActivity(new Intent(Settings.ACTION_WIFI_SETTINGS));
            } catch (RuntimeException unavailable) {
                setActivity("Wi-Fi settings unavailable on this device.");
            }
        });
        Button copy = makeButton("Copy Viewer URL", false);
        copy.setOnClickListener(v -> copyViewerServerUrl());
        wifiRow.addView(wifi, weight1());
        wifiRow.addView(copy, weight1());
        kvmCard.addView(wifiRow);
        kvmCard.addView(makeText("Change the phone network in Settings. Configure the stick in Viewer. "
                + "DEV-NODE Local Desktop shows a different source.", 11f, Color.rgb(175, 198, 224), false));
        outer.addView(kvmCard);
        outer.addView(buildCastPreview());

        // Card 2: Self-Hosted DEV-ROUTER Update Engine
        LinearLayout updCard = makePanel();
        LinearLayout.LayoutParams cardGap = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        cardGap.setMargins(0, dp(7), 0, 0);
        updCard.addView(makeText("DEV-ROUTER updates", 12.8f, Color.rgb(125, 243, 218), true));

        LinearLayout hubLanRow = new LinearLayout(this);
        hubLanRow.setGravity(Gravity.CENTER_VERTICAL);
        hubLanRow.addView(makeText("LAN Hub: ", 10.5f, Color.rgb(125, 243, 218), true));
        entryUpdateLanUrl = makeEdit(
                savedEndpointWithJsonDefault(EndpointSettings.KEY_UPDATE_LAN_URL, "update_hub_lan_url", EndpointSettings.DEFAULT_UPDATE_LAN_URL),
                "http://updates.dev-router.lan:18488");
        watchEndpointField(entryUpdateLanUrl);
        hubLanRow.addView(entryUpdateLanUrl, weight1());
        updCard.addView(hubLanRow);

        LinearLayout hubLteRow = new LinearLayout(this);
        hubLteRow.setGravity(Gravity.CENTER_VERTICAL);
        hubLteRow.addView(makeText("5G/LTE Hub: ", 10.5f, Color.rgb(176, 198, 255), true));
        entryUpdateLteUrl = makeEdit(
                savedEndpointWithJsonDefault(EndpointSettings.KEY_UPDATE_LTE_URL, "update_hub_lte_url", EndpointSettings.DEFAULT_UPDATE_LTE_URL),
                "https://dev-node.example.invalid:8488");
        watchEndpointField(entryUpdateLteUrl);
        hubLteRow.addView(entryUpdateLteUrl, weight1());
        updCard.addView(hubLteRow);

        lblDevRouterUpdateStatus = makeText(
                "Installed: DEV-APP v" + installedVersionName() + " (code " + installedVersionCode() + ")\n"
                + "Tap 'Check & Pull Update from DEV-ROUTER' to verify LAN / 5G-LTE release manifest & SHA-256.",
                10.5f, Color.rgb(218, 234, 250), false);
        lblDevRouterUpdateStatus.setTypeface(Typeface.MONOSPACE);
        lblDevRouterUpdateStatus.setPadding(dp(8), dp(6), dp(8), dp(6));
        lblDevRouterUpdateStatus.setBackground(roundedBox(Color.rgb(11, 16, 24), Color.rgb(38, 55, 75), 6));
        LinearLayout.LayoutParams ulp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        ulp.setMargins(0, dp(4), 0, dp(5));
        updCard.addView(lblDevRouterUpdateStatus, ulp);

        Button btnPullUpdate = makeButton("Download and verify update", true);
        btnPullUpdate.setOnClickListener(v -> checkAndPullDevRouterUpdate(true));
        LinearLayout.LayoutParams fullBtnLp2 = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        fullBtnLp2.setMargins(dp(3), dp(2), dp(3), dp(2));
        updCard.addView(btnPullUpdate, fullBtnLp2);

        LinearLayout bridgeAppsRow = new LinearLayout(this);
        Button btnOpenDevNet = makeButton("📲 Open DEV-NET Mobile", false);
        btnOpenDevNet.setOnClickListener(v -> openDevNetMobileCompanion());
        bridgeAppsRow.addView(btnOpenDevNet, weight1());

        Button btnOpenHubPortal = makeButton("🗂 Open Release Portal", false);
        btnOpenHubPortal.setOnClickListener(v -> {
            String url = isOnWifiLanTransport() ? getUpdateLanUrl() : getUpdateLteUrl();
            openExternalNasUrl(url, "DEV-ROUTER Release Hub");
        });
        bridgeAppsRow.addView(btnOpenHubPortal, weight1());
        updCard.addView(bridgeAppsRow);

        outer.addView(updCard, cardGap);
        return outer;
    }

    private LinearLayout makeBadgePill(String heading, String initialState) {
        LinearLayout pill = new LinearLayout(this);
        pill.setOrientation(LinearLayout.VERTICAL);
        pill.setPadding(dp(6), dp(5), dp(6), dp(5));
        pill.setBackground(roundedBox(Color.rgb(24, 29, 38), Color.rgb(52, 62, 76), 8));
        TextView h = makeText(heading, 9.0f, Color.rgb(155, 176, 202), true);
        h.setSingleLine(true);
        h.setEllipsize(android.text.TextUtils.TruncateAt.END);
        TextView s = makeText(initialState, 9.8f, Color.rgb(170, 186, 206), true);
        s.setSingleLine(true);
        s.setEllipsize(android.text.TextUtils.TruncateAt.END);
        pill.addView(h);
        pill.addView(s);
        return pill;
    }

    private void styleBadgePill(LinearLayout box, TextView stateView, boolean online, String label) {
        if (box == null || stateView == null) return;
        box.setBackground(roundedBox(
                online ? Color.rgb(18, 52, 46) : Color.rgb(26, 32, 44),
                online ? Color.rgb(52, 168, 138) : Color.rgb(66, 80, 102),
                8));
        stateView.setText(label);
        stateView.setTextColor(online ? Color.rgb(110, 245, 208) : Color.rgb(168, 184, 205));
    }

    private boolean isOnWifiLanTransport() {
        try {
            ConnectivityManager cm = (ConnectivityManager) getSystemService(Context.CONNECTIVITY_SERVICE);
            if (cm == null) return false;
            for (Network net : cm.getAllNetworks()) {
                NetworkCapabilities nc = cm.getNetworkCapabilities(net);
                if (nc != null && nc.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)
                        && nc.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)) {
                    return true;
                }
            }
        } catch (Exception ignored) {
        }
        return false;
    }

    private String getAurgaLanUrl() {
        persistEndpointSettings();
        if (entryAurgaLanUrl != null) {
            return EndpointSettings.clean(entryAurgaLanUrl.getText().toString(),
                    bundledDefault("aurga_cloud_lan_url", EndpointSettings.DEFAULT_AURGA_LAN_URL));
        }
        return savedEndpointWithJsonDefault(EndpointSettings.KEY_AURGA_LAN_URL, "aurga_cloud_lan_url", EndpointSettings.DEFAULT_AURGA_LAN_URL);
    }

    private String getAurgaLteUrl() {
        persistEndpointSettings();
        if (entryAurgaLteUrl != null) {
            return EndpointSettings.clean(entryAurgaLteUrl.getText().toString(),
                    bundledDefault("aurga_cloud_lte_url", EndpointSettings.DEFAULT_AURGA_LTE_URL));
        }
        return savedEndpointWithJsonDefault(EndpointSettings.KEY_AURGA_LTE_URL, "aurga_cloud_lte_url", EndpointSettings.DEFAULT_AURGA_LTE_URL);
    }

    private String getUpdateLanUrl() {
        persistEndpointSettings();
        if (entryUpdateLanUrl != null) {
            return EndpointSettings.clean(entryUpdateLanUrl.getText().toString(),
                    bundledDefault("update_hub_lan_url", EndpointSettings.DEFAULT_UPDATE_LAN_URL));
        }
        return savedEndpointWithJsonDefault(EndpointSettings.KEY_UPDATE_LAN_URL, "update_hub_lan_url", EndpointSettings.DEFAULT_UPDATE_LAN_URL);
    }

    private String getUpdateLteUrl() {
        persistEndpointSettings();
        if (entryUpdateLteUrl != null) {
            return EndpointSettings.clean(entryUpdateLteUrl.getText().toString(),
                    bundledDefault("update_hub_lte_url", EndpointSettings.DEFAULT_UPDATE_LTE_URL));
        }
        return savedEndpointWithJsonDefault(EndpointSettings.KEY_UPDATE_LTE_URL, "update_hub_lte_url", EndpointSettings.DEFAULT_UPDATE_LTE_URL);
    }

    private int installedVersionCode() {
        try {
            PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
            if (Build.VERSION.SDK_INT >= 28) {
                return (int) pi.getLongVersionCode();
            }
            return pi.versionCode;
        } catch (Exception e) {
            return 253;
        }
    }

    private String installedVersionName() {
        try {
            PackageInfo pi = getPackageManager().getPackageInfo(getPackageName(), 0);
            return pi.versionName != null ? pi.versionName : "2.5.3";
        } catch (Exception e) {
            return "2.5.3";
        }
    }

    private void refreshAurgaAndUpdaterStatus(final boolean manualLog) {
        final boolean onWifi = isOnWifiLanTransport();
        final String aurgaLan = getAurgaLanUrl();
        final String aurgaLte = getAurgaLteUrl();
        final String streamLte = bundledDefault("aurga_stream_lte_endpoint", EndpointSettings.DEFAULT_AURGA_STREAM_LTE);
        final String hubLan = getUpdateLanUrl();
        final String hubLte = getUpdateLteUrl();
        final String hubTsHttp = bundledDefault("update_hub_ts_http_url", EndpointSettings.DEFAULT_UPDATE_TS_HTTP_URL);
        final int curCode = installedVersionCode();
        final String curName = installedVersionName();

        final int request = ++castRefresh;
        lastKvmReachability = null;
        if (btnBrowserKvm != null) btnBrowserKvm.setEnabled(false);
        if (lblAurgaTransport != null) {
            lblAurgaTransport.setText("Checking DEV-CAST and relay status…");
        }

        bg.execute(() -> {
            final String streamLan = bundledDefault("aurga_stream_lan_endpoint", "");
            final List<String> hubOrder = DevRouterUpdater.orderedHubBases(hubLan, hubLte, hubTsHttp, !onWifi);
            final DevRouterUpdater.KvmReachability kvm = DevRouterUpdater.probeAurgaAnywhere(
                    aurgaLan, aurgaLte, streamLan, streamLte, hubOrder);
            ui.post(() -> {
                if (request != castRefresh || isDestroyed()) return;
                lastKvmReachability = kvm;
                showAurgaTarget(kvm);
                styleBadgePill(badgeAurgaLanBox, lblAurgaLanState, kvm.lanCloudOnline, kvm.lanCloudOnline ? "REACHABLE" : "UNCONFIRMED");
                styleBadgePill(badgeAurgaLteBox, lblAurgaLteState, kvm.lteCloudOnline, kvm.lteCloudOnline ? "REACHABLE" : "UNCONFIRMED");
                styleBadgePill(badgeAurgaStreamBox, lblAurgaStreamState, kvm.directStreamOnline, kvm.directStreamOnline ? "REACHABLE" : "UNCONFIRMED");

            });
            final DevRouterUpdater.ManifestProbeResult probe = DevRouterUpdater.probeManifestMultiPath(hubOrder, getPackageName());
            ui.post(() -> {
                if (request != castRefresh || isDestroyed()) return;
                if (lblDevRouterUpdateStatus != null) {
                    if (probe.ok && probe.release != null) {
                        DevRouterUpdater.ReleaseInfo r = probe.release;
                        String state = r.versionCode > curCode
                                ? ("UPDATE AVAILABLE (" + curName + " -> " + r.versionName + ")")
                                : "No newer version listed";
                        String txt = "Status       : " + state + "\n"
                                + "Installed    : DEV-APP v" + curName + " (code " + curCode + ")\n"
                                + "DEV-ROUTER   : v" + r.versionName + " (code " + r.versionCode + ") · " + (r.sizeBytes / 1024) + " KiB\n"
                                + "Active Path  : " + probe.activePathLabel + " (" + probe.activeHubBaseUrl + ")\n"
                                + "SHA-256      : " + r.sha256;
                        lblDevRouterUpdateStatus.setText(txt);
                        if (manualLog) {
                            setConsole("# DEV-CAST and DEV-ROUTER Update Hub\n"
                                    + "• LAN Cloud (" + aurgaLan + "): " + (kvm.lanCloudOnline ? "ONLINE" : "OFFLINE") + "\n"
                                    + "• 5G/LTE Cloud (" + aurgaLte + "): " + (kvm.lteCloudOnline ? "ONLINE" : "STANDBY") + "\n"
                                    + "• Relay TCP (:36459): " + (kvm.directStreamOnline ? "REACHABLE" : "UNCONFIRMED") + "\n\n"
                                    + txt);
                            setActivity("DEV-ROUTER Hub verified over " + probe.activePathLabel + ".");
                        }
                    } else {
                        String errTxt = "Installed    : DEV-APP v" + curName + " (code " + curCode + ")\n"
                                + "DEV-ROUTER   : Unreachable (" + probe.error + ")\n"
                                + "Tip          : Connect to DEV-ROUTER Wi-Fi or enable Tailscale VPN for 5G/LTE.";
                        lblDevRouterUpdateStatus.setText(errTxt);
                        if (manualLog) setActivity("DEV-ROUTER Hub check: " + probe.error);
                    }
                }
            });
        });
    }

    private void showAurgaTarget(DevRouterUpdater.KvmReachability kvm) {
        if (kvm != lastKvmReachability || lblAurgaTransport == null) return;
        long now = System.currentTimeMillis();
        boolean fresh = kvm.current(now);
        if (btnBrowserKvm != null) btnBrowserKvm.setEnabled(fresh && kvm.browserDesktopSupported);
        lblAurgaTransport.setText(kvm.targetSummary(now));
        if (fresh) ui.postDelayed(() -> showAurgaTarget(kvm), kvm.nextExpiry(now) - now);
    }

    private View buildCastPreview() {
        LinearLayout panel = makePanel();
        panel.addView(makeText("Local video preview", 13f, Color.rgb(125, 243, 218), true));
        panel.addView(makeText("View only · Test chart or selected V4L2 camera. Requires the owner’s "
                + "broadcaster and an ADB reverse connection. The source is independent of the stock relay.",
                11f, Color.rgb(175, 198, 224), false));
        previewFrame = new FrameLayout(this);
        previewFrame.setBackgroundColor(Color.BLACK);
        previewFrame.setVisibility(View.GONE);
        panel.addView(previewFrame, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(200)));
        previewStatus = makeText("Preview stopped.", 11.5f, Color.rgb(175, 198, 224), true);
        panel.addView(previewStatus);
        LinearLayout actions = new LinearLayout(this);
        previewStart = makeButton("Start preview", true);
        previewStop = makeButton("Stop", false);
        previewStop.setEnabled(false);
        previewStart.setOnClickListener(v -> startPreview());
        previewStop.setOnClickListener(v -> stopPreview("Preview stopped."));
        actions.addView(previewStart, weight1());
        actions.addView(previewStop, weight1());
        panel.addView(actions);
        return panel;
    }

    private void startPreview() {
        if (castPreview != null || isDestroyed() || isFinishing()) return;
        final VideoView view = new VideoView(this);
        castPreview = view;
        previewStart.setEnabled(false);
        previewStop.setEnabled(true);
        previewFrame.setVisibility(View.VISIBLE);
        previewFrame.addView(view, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT, Gravity.CENTER));
        previewStatus.setText("Waiting for video…");
        view.setOnErrorListener((player, what, extra) -> {
            if (castPreview == view) stopPreview("Cannot play. Check the USB connection and MPEG-TS support.");
            return true;
        });
        view.setOnCompletionListener(player -> {
            if (castPreview == view) stopPreview("Preview ended.");
        });
        view.setOnInfoListener((player, what, extra) -> {
            if (castPreview != view) return false;
            if (what == MediaPlayer.MEDIA_INFO_VIDEO_RENDERING_START) {
                ui.removeCallbacks(noPreviewFrame);
                previewStatus.setText("Playing local preview");
            } else if (what == MediaPlayer.MEDIA_INFO_BUFFERING_START) {
                previewStatus.setText("Buffering…");
            } else if (what == MediaPlayer.MEDIA_INFO_BUFFERING_END) {
                previewStatus.setText("Local preview connected");
            }
            return false;
        });
        try {
            // The preview URL is immutable. Neither intents nor hub data can replace it.
            Map<String, String> headers = new HashMap<>();
            headers.put("android-allow-cross-domain-redirect", "0");
            ui.postDelayed(noPreviewFrame, 20000);
            view.setVideoURI(Uri.parse("http://127.0.0.1:18746/stream/video"), headers);
            view.start();
        } catch (RuntimeException unavailable) {
            stopPreview("Playback unavailable on this phone.");
        }
    }

    private void stopPreview(String message) {
        VideoView view = castPreview;
        if (view == null) return;
        castPreview = null;
        ui.removeCallbacks(noPreviewFrame);
        try {
            view.stopPlayback();
        } catch (IllegalStateException ignored) {
            // A decoder can stop on its own while being detached.
        }
        previewFrame.removeView(view);
        previewFrame.setVisibility(View.GONE);
        previewStatus.setText(message);
        previewStart.setEnabled(true);
        previewStop.setEnabled(false);
    }

    private void copyViewerServerUrl() {
        boolean onWifi = isOnWifiLanTransport();
        String chosenUrl = lastKvmReachability == null
                ? (onWifi ? getAurgaLanUrl() : getAurgaLteUrl())
                : lastKvmReachability.recommendedServerUrl(onWifi);
        String result = "Could not copy the Viewer URL.";
        try {
            ClipboardManager cb = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cb != null) {
                cb.setPrimaryClip(ClipData.newPlainText("DEV-CAST Viewer server", chosenUrl));
                result = "Private server URL copied for Viewer sign-in.";
            }
        } catch (Exception ignored) {
        }
        Toast.makeText(this, result, Toast.LENGTH_LONG).show();
    }

    private void openStockViewer() {
        Intent launch = getPackageManager().getLaunchIntentForPackage("com.qstec.aurgaviewer");
        if (launch == null) {
            Toast.makeText(this, "Viewer is missing. Use the DEV-ROUTER release portal.", Toast.LENGTH_LONG).show();
            return;
        }
        try {
            startActivity(launch);
        } catch (RuntimeException unavailable) {
            setActivity("Could not open the stock Viewer.");
        }
    }

    private void openBrowserRemoteKvm() {
        boolean onWifi = isOnWifiLanTransport();
        boolean useLan = onWifi && (lastKvmReachability == null || lastKvmReachability.lanCloudOnline);
        String url = useLan
                ? bundledDefault("browser_kvm_lan_url", getUpdateLanUrl() + "/kvm?touch=1")
                : bundledDefault("browser_kvm_lte_url", getUpdateLteUrl() + "/kvm?touch=1");
        if (!url.contains("?")) {
            url = url + "?touch=1";
        }
        openExternalNasUrl(url, "DEV-NODE Local Desktop");
    }

    private void openDevNetMobileCompanion() {
        for (String pkg : new String[]{"org.devnet.mobile", "com.wilko.devnet.mobile"}) {
            Intent launch = getPackageManager().getLaunchIntentForPackage(pkg);
            if (launch != null) {
                launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(launch);
                setActivity("Opened DEV-NET Mobile (" + pkg + ").");
                return;
            }
        }
        openCompanionPackage("org.devnet.mobile", "DEV-NET Mobile");
    }

    private void openCompanionPackage(String pkgName, String title) {
        Intent launch = getPackageManager().getLaunchIntentForPackage(pkgName);
        if (launch != null) {
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(launch);
            setActivity("Opened " + title + ".");
        } else {
            setActivity(title + " is not installed yet — opening DEV-ROUTER Update Hub.");
            openExternalNasUrl(isOnWifiLanTransport() ? getUpdateLanUrl() : getUpdateLteUrl(), "DEV-ROUTER Release Hub");
        }
    }

    private void checkAndPullDevRouterUpdate(final boolean verifyDownloadEvenIfCurrent) {
        final boolean onWifi = isOnWifiLanTransport();
        final String hubLan = getUpdateLanUrl();
        final String hubLte = getUpdateLteUrl();
        final String hubTsHttp = bundledDefault("update_hub_ts_http_url", EndpointSettings.DEFAULT_UPDATE_TS_HTTP_URL);
        final int curCode = installedVersionCode();
        final String curName = installedVersionName();

        setActivity("Checking DEV-ROUTER Update Hub (" + (onWifi ? "LAN -> 5G/LTE" : "5G/LTE -> LAN") + ")...");
        if (lblDevRouterUpdateStatus != null) {
            lblDevRouterUpdateStatus.setText("Checking DEV-ROUTER manifest & verifying cryptographic SHA-256...");
        }

        bg.execute(() -> {
            List<String> hubOrder = DevRouterUpdater.orderedHubBases(hubLan, hubLte, hubTsHttp, !onWifi);
            DevRouterUpdater.ManifestProbeResult probe = DevRouterUpdater.probeManifestMultiPath(hubOrder, getPackageName());
            if (!probe.ok || probe.release == null) {
                final String err = "DEV-ROUTER Update Hub unreachable: " + probe.error;
                ui.post(() -> {
                    if (lblDevRouterUpdateStatus != null) lblDevRouterUpdateStatus.setText(err);
                    setActivity(err);
                });
                return;
            }
            final DevRouterUpdater.ReleaseInfo rel = probe.release;
            try {
                File verifiedFile = null;
                if (rel.versionCode > curCode || verifyDownloadEvenIfCurrent) {
                    verifiedFile = DevRouterUpdater.downloadAndVerifyApk(
                            rel,
                            probe.activeHubBaseUrl,
                            !onWifi,
                            DevRouterFileProvider.updatesDir(MainActivity.this));
                }
                final File fVerified = verifiedFile;
                ui.post(() -> {
                    boolean newer = rel.versionCode > curCode;
                    String msg = "Status       : " + (newer
                            ? "100% SHA-256 VERIFIED — Launching Upgrade"
                            : "UP TO DATE · 100% SHA-256 VERIFIED (" + (fVerified != null ? (fVerified.length() / 1024) + " KiB verified" : "current") + ")") + "\n"
                            + "Installed    : DEV-APP v" + curName + " (code " + curCode + ")\n"
                            + "DEV-ROUTER   : v" + rel.versionName + " (code " + rel.versionCode + ")\n"
                            + "Active Path  : " + probe.activePathLabel + " (" + probe.activeHubBaseUrl + ")\n"
                            + "SHA-256      : " + rel.sha256;
                    if (lblDevRouterUpdateStatus != null) lblDevRouterUpdateStatus.setText(msg);
                    setConsole("# DEV-ROUTER Self-Update Verification\n" + msg);
                    setActivity(newer
                            ? ("Verified DEV-APP v" + rel.versionName + " over " + probe.activePathLabel + " — starting installer.")
                            : ("DEV-APP v" + curName + " verified 100% against DEV-ROUTER over " + probe.activePathLabel + "!"));
                    if (newer && fVerified != null) {
                        launchVerifiedApkInstallIntent(fVerified, rel.sha256);
                    }
                });
            } catch (Exception e) {
                final String fail = "DEV-ROUTER Update verification failed: " + e.getMessage();
                ui.post(() -> {
                    if (lblDevRouterUpdateStatus != null) lblDevRouterUpdateStatus.setText(fail);
                    setConsole("# DEV-ROUTER Update Error\n" + fail);
                    setActivity(fail);
                });
            }
        });
    }

    private void launchVerifiedApkInstallIntent(File verifiedApk, String sha256Hex) {
        pendingVerifiedUpdateApk = verifiedApk;
        pendingVerifiedUpdateSha = sha256Hex;
        if (!getPackageManager().canRequestPackageInstalls()) {
            Toast.makeText(this, "Allow DEV-APP to install verified updates from DEV-ROUTER.", Toast.LENGTH_LONG).show();
            startActivityForResult(
                    new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:" + getPackageName())),
                    REQ_ALLOW_INSTALL_PACKAGES);
            return;
        }
        Uri contentUri = DevRouterFileProvider.uriForDigest(sha256Hex);
        Intent install = new Intent(Intent.ACTION_VIEW);
        install.setDataAndType(contentUri, DevRouterFileProvider.APK_MIME);
        install.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
        startActivity(install);
    }

    private String getNasBaseUrl() {
        persistEndpointSettings();
        if (entryNasUrl != null) {
            return EndpointSettings.clean(entryNasUrl.getText().toString(), EndpointSettings.DEFAULT_NAS_URL);
        }
        return savedEndpoint(EndpointSettings.KEY_NAS_URL, EndpointSettings.DEFAULT_NAS_URL);
    }

    private String effectiveNasBaseUrl() {
        if (activeNasResolvedBase != null && !activeNasResolvedBase.isEmpty()) {
            return activeNasResolvedBase;
        }
        return getNasBaseUrl();
    }

    private List<String> candidateNasBases(String preferredFirst) {
        boolean preferCellular = !isOnWifiLanTransport();
        String lan = bundledDefault("dev_nas_lan_url", "");
        String lte = bundledDefault("dev_nas_lte_url", "");
        String tsHttp = bundledDefault("dev_nas_ts_http_url", "");
        return EndpointSettings.orderedNasBases(preferredFirst, lan, lte, tsHttp, preferCellular);
    }

    private void styleAlertPill(LinearLayout box, TextView stateView, boolean alert, boolean online, String label) {
        if (box == null || stateView == null) return;
        if (alert) {
            box.setBackground(roundedBox(Color.rgb(66, 44, 14), Color.rgb(232, 168, 56), 8));
            stateView.setText(label);
            stateView.setTextColor(Color.rgb(255, 216, 118));
        } else {
            styleBadgePill(box, stateView, online, label);
        }
    }

    private void openExternalNasUrl(String url, String label) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            setActivity("Opened " + label + " (" + url + ")");
        } catch (Exception e) {
            setActivity("Could not open " + label + ": " + e.getMessage());
        }
    }

    private String probeDevNasQuick(String baseUrl) {
        for (String cand : candidateNasBases(baseUrl)) {
            try {
                HttpURLConnection conn = (HttpURLConnection) new URL(cand + "/health").openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(2200);
                conn.setReadTimeout(3500);
                StringBuilder sb = new StringBuilder();
                try (BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                    String ln;
                    while ((ln = br.readLine()) != null) sb.append(ln);
                } finally {
                    conn.disconnect();
                }
                JSONObject h = new JSONObject(sb.toString());
                if (!h.optBoolean("ok", false)) continue;
                activeNasResolvedBase = cand;
                String tsDns = h.optString("tailscale_dns", "");
                if (!tsDns.isEmpty()) {
                    resolvedNasNextcloudUrl = "https://" + tsDns;
                }
                JSONObject st = h.optJSONObject("system_tuning");
                JSONObject up = st != null ? st.optJSONObject("auto_upgrade") : null;
                JSONObject nb = h.optJSONObject("nvme_turbo_buffer");
                final boolean rebootReq = up != null && up.optBoolean("reboot_required", false);
                final int svcOn = h.optInt("services_online", 0);
                final int svcTot = h.optInt("services_total", 12);
                final String gov = st != null ? st.optString("governor", "performance").toUpperCase(Locale.US) : "PERFORMANCE";
                ui.post(() -> {
                    styleBadgePill(badgeNasServicesBox, lblNasServicesState, svcOn > 0, svcOn + "/" + svcTot + " ONLINE");
                    styleBadgePill(badgeNasPerfBox, lblNasPerfState, true, gov + " · 2.5G BBR");
                    styleAlertPill(badgeNasRebootBox, lblNasRebootState, rebootReq, true, rebootReq ? "REBOOT NEEDED" : "UP TO DATE");
                });
                return String.format(Locale.US,
                        "ONLINE (%s) · %d/%d DONE · %s · %s\nNVMe Buffer %.1f GiB free · 1 TB Vault %.1f/%.1f GiB free",
                        cand,
                        svcOn,
                        svcTot,
                        gov,
                        rebootReq ? "REBOOT NEEDED" : "UP TO DATE",
                        nb != null ? nb.optDouble("buffer_free_gb", 0.0) : 0.0,
                        h.optDouble("vault_free_gb", 0.0),
                        h.optDouble("vault_total_gb", 0.0));
            } catch (Exception ignored) {
            }
        }
        return "";
    }

    private void refreshDevNasFull() {
        final String configured = getNasBaseUrl();
        final List<String> candidates = candidateNasBases(configured);
        setActivity("Querying DEV-NAS bridge (" + candidates.get(0) + "/all)...");
        bg.execute(() -> {
            Exception lastErr = null;
            for (String base : candidates) {
                try {
                    HttpURLConnection conn = (HttpURLConnection) new URL(base + "/all").openConnection();
                    conn.setRequestMethod("GET");
                    conn.setConnectTimeout(3500);
                    conn.setReadTimeout(7000);
                    StringBuilder sb = new StringBuilder();
                    try (BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                        String ln;
                        while ((ln = br.readLine()) != null) sb.append(ln);
                    } finally {
                        conn.disconnect();
                    }
                    JSONObject all = new JSONObject(sb.toString());
                    activeNasResolvedBase = base;
                    JSONObject st = all.optJSONObject("storage");
                    JSONObject vault = st != null ? st.optJSONObject("vault") : null;
                    JSONObject nvme = st != null ? st.optJSONObject("internal") : null;
                    JSONObject sv = all.optJSONObject("services");
                    JSONObject dl = all.optJSONObject("downloads");
                    JSONObject dc = all.optJSONObject("download_center");
                    JSONObject sys = all.optJSONObject("system_tuning");
                    JSONObject ram = sys != null ? sys.optJSONObject("ram_accel") : null;
                    JSONObject up = sys != null ? sys.optJSONObject("auto_upgrade") : null;
                    JSONObject nb = all.optJSONObject("nvme_turbo_buffer");
                    JSONObject vf = all.optJSONObject("vault_folders");
                    JSONObject rt = all.optJSONObject("router");
                    JSONObject sh = all.optJSONObject("shares");
                    if (sh != null && sh.optJSONObject("links") != null) {
                        String nc = sh.optJSONObject("links").optString("nextcloud", "");
                        if (!nc.isEmpty()) resolvedNasNextcloudUrl = nc;
                    }

                    final int svcOn = sv != null ? sv.optInt("online_count", 0) : 12;
                    final int svcTot = sv != null ? sv.optInt("total_count", 12) : 12;
                    final String gov = sys != null ? sys.optString("governor", "performance").toUpperCase(Locale.US) : "PERFORMANCE";
                    final boolean rebootReq = up != null && up.optBoolean("reboot_required", false);

                    String transportLabel = isOnWifiLanTransport() ? "Wi-Fi / LAN" : "5G / LTE Tailscale";
                    StringBuilder card = new StringBuilder();
                    card.append("ONLINE · ").append(base).append(" [").append(transportLabel).append("]\n");
                    card.append("Services: ").append(svcOn).append("/").append(svcTot)
                        .append(" DONE · Iris Xe VA-API: ")
                        .append(sv != null && sv.optBoolean("vaapi_render_node", false) ? "YES" : "NO").append("\n");

                    if (sys != null) {
                        card.append("Perf Mode: CPU ").append(gov)
                            .append(" · SATA ").append(sys.optString("sata_lpm", "max_performance"))
                            .append(" · ").append(sys.optString("nic_speed", "2500Mb/s"))
                            .append(" EEE=").append(sys.optString("nic_eee", "off"))
                            .append(" ").append(sys.optString("tcp_congestion", "bbr").toUpperCase(Locale.US)).append("\n");
                    }
                    if (ram != null) {
                        card.append(String.format(Locale.US,
                                "16GB RAM Accel: Cache %.1f GiB · zram %s (%.1f GiB) · Transcode %.1f GiB free\n",
                                ram.optDouble("cached_gb", 0),
                                ram.optString("zram_algo", "lz4"),
                                ram.optDouble("zram_size_gb", 0),
                                ram.optDouble("ram_transcode_free_gb", 4.0)));
                    }
                    if (up != null) {
                        card.append("Auto-Upgrade: ")
                            .append(rebootReq ? "⚠ REBOOT NEEDED" : "UP TO DATE")
                            .append(" (Daily=").append(up.optBoolean("daily_timer_active", true) ? "ON" : "OFF")
                            .append(", PreReboot=").append(up.optBoolean("pre_reboot_hook_active", true) ? "ON" : "OFF")
                            .append(", Kernel ").append(up.optString("running_kernel", "7.0")).append(")\n");
                    }
                    if (nb != null) {
                        double lastMbps = nb.optDouble("last_offload_mbps", 0.0);
                        card.append(String.format(Locale.US,
                                "NVMe Turbo Buffer: %.1f GiB free [%s] · Offload %s\n",
                                nb.optDouble("buffer_free_gb", 0),
                                nb.optString("safety_valve_state", "NVME_TURBO_ACTIVE"),
                                lastMbps > 0 ? String.format(Locale.US, "%.1f MB/s", lastMbps) : "Armed"));
                    } else if (nvme != null) {
                        card.append(String.format(Locale.US, "Internal NVMe (/): %.1f GiB free / %.1f GiB\n",
                                nvme.optDouble("free_gb", 0), nvme.optDouble("total_gb", 0)));
                    }
                    if (vault != null) {
                        card.append(String.format(Locale.US, "1 TB SSD Vault:    %.1f GiB free / %.1f GiB (%.1f%%)\n",
                                vault.optDouble("free_gb", 0), vault.optDouble("total_gb", 0), vault.optDouble("percent", 0)));
                    }
                    if (vf != null && vf.optJSONObject("folders") != null) {
                        JSONObject folders = vf.optJSONObject("folders");
                        String[] names = new String[]{"Photos", "Videos (Recorded)", "Movies", "Shows", "Downloads"};
                        StringBuilder fLine = new StringBuilder("5 Vault Folders: ");
                        for (int i = 0; i < names.length; i++) {
                            JSONObject fe = folders.optJSONObject(names[i]);
                            if (i > 0) fLine.append(" · ");
                            fLine.append(names[i]).append("=").append(fe != null ? fe.optInt("files_count", 0) : 0);
                        }
                        card.append(fLine).append("\n");
                    }
                    if (dl != null) {
                        String spd = dc != null ? dc.optString("download_speed_human", "0 B/s") : "0 B/s";
                        card.append("Download Speed: ").append(spd)
                            .append(" · Active ").append(dl.optInt("num_active", 0))
                            .append(" · Waiting ").append(dl.optInt("num_waiting", 0))
                            .append(" · Recent ").append(dl.optInt("num_stopped", 0)).append("\n");
                    }
                    if (rt != null && rt.optBoolean("reachable", false)) {
                        JSONObject wan = rt.optJSONObject("wan");
                        String wanLbl = wan != null ? wan.optString("status_label", "Ready") : "Ready";
                        card.append("DEV-ROUTER (").append(rt.optString("model", "GL-AXT1800")).append("): ").append(wanLbl);
                    }

                    final String summaryText = card.toString().trim();
                    final String fBase = base;
                    ui.post(() -> {
                        activeNasSummary = summaryText;
                        styleBadgePill(badgeNasServicesBox, lblNasServicesState, svcOn > 0, svcOn + "/" + svcTot + " ONLINE");
                        styleBadgePill(badgeNasPerfBox, lblNasPerfState, true, gov + " · 2.5G BBR");
                        styleAlertPill(badgeNasRebootBox, lblNasRebootState, rebootReq, true, rebootReq ? "REBOOT NEEDED" : "UP TO DATE");
                        if (lblNasSummary != null) lblNasSummary.setText(summaryText);
                        setConsole("# DEV-NAS 24/7 NVMe-Buffered Media & Download Center\n" + summaryText);
                        setActivity("DEV-NAS v2.0 telemetry updated (" + fBase + ").");
                    });
                    return;
                } catch (Exception e) {
                    lastErr = e;
                }
            }
            final String err = "DEV-NAS unreachable (" + candidates.get(0) + "): "
                    + (lastErr != null ? lastErr.getMessage() : "timeout");
            ui.post(() -> {
                styleBadgePill(badgeNasServicesBox, lblNasServicesState, false, "OFFLINE");
                if (lblNasSummary != null) lblNasSummary.setText(err);
                setActivity(err);
            });
        });
    }

    private void queueDevNasDownload() {
        final String dlUrl = entryNasDownloadUrl != null ? entryNasDownloadUrl.getText().toString().trim() : "";
        if (dlUrl.isEmpty()) {
            setActivity("Paste an HTTP, HTTPS, FTP, or magnet URL first.");
            return;
        }
        final String selectedCat = (spinnerNasCategory != null && spinnerNasCategory.getSelectedItem() != null)
                ? EndpointSettings.normalizeNasCategory(spinnerNasCategory.getSelectedItem().toString())
                : EndpointSettings.NAS_DOWNLOAD_CATEGORIES[0];
        final List<String> candidates = candidateNasBases(effectiveNasBaseUrl());
        setActivity("Queuing download into DEV-NAS NVMe Turbo Buffer (" + selectedCat + ")...");
        bg.execute(() -> {
            Exception lastErr = null;
            for (String base : candidates) {
                try {
                    JSONObject reqBody = new JSONObject();
                    reqBody.put("url", dlUrl);
                    reqBody.put("category", selectedCat);
                    HttpURLConnection conn = (HttpURLConnection) new URL(base + "/api/downloads/enqueue").openConnection();
                    conn.setRequestMethod("POST");
                    conn.setConnectTimeout(4500);
                    conn.setReadTimeout(8000);
                    conn.setDoOutput(true);
                    conn.setRequestProperty("Content-Type", "application/json");
                    try (OutputStream os = conn.getOutputStream()) {
                        os.write(reqBody.toString().getBytes(StandardCharsets.UTF_8));
                    }
                    int code = conn.getResponseCode();
                    BufferedReader br = new BufferedReader(new InputStreamReader(
                            code >= 400 ? conn.getErrorStream() : conn.getInputStream(), StandardCharsets.UTF_8));
                    StringBuilder sb = new StringBuilder();
                    String ln;
                    while ((ln = br.readLine()) != null) sb.append(ln);
                    br.close();
                    conn.disconnect();
                    JSONObject res = new JSONObject(sb.toString());
                    activeNasResolvedBase = base;
                    final boolean ok = res.optBoolean("ok", false);
                    final String msg = ok
                            ? res.optString("message", "Queued into DEV-NAS NVMe Turbo Buffer -> " + selectedCat)
                            : ("DEV-NAS error: " + res.optString("error", "Rejected"));
                    ui.post(() -> {
                        if (ok && entryNasDownloadUrl != null) entryNasDownloadUrl.setText("");
                        setConsole("# DEV-NAS NVMe Turbo Buffer Downloader\n" + msg + "\nFolder: " + selectedCat + "\nURL: " + dlUrl);
                        setActivity(msg);
                        if (ok) refreshDevNasFull();
                    });
                    return;
                } catch (Exception e) {
                    lastErr = e;
                }
            }
            final String fail = "Failed sending URL to DEV-NAS: " + (lastErr != null ? lastErr.getMessage() : "unreachable");
            ui.post(() -> setActivity(fail));
        });
    }

    // ------------------------------------------------------------------
    // Bottom Console & DEV-BRAIN RTX 5080 AI Briefing / Tutor Bar
    // ------------------------------------------------------------------

    private View buildConsoleAndAiPane() {
        LinearLayout pane = makePanel();
        pane.addView(makeText("BRAIN + HEART Dual-GPU AI Coach & Live Fleet Console", 12.8f, Color.rgb(125, 243, 218), true));

        LinearLayout bridgeRow = new LinearLayout(this);
        bridgeRow.setGravity(Gravity.CENTER_VERTICAL);
        bridgeRow.addView(makeText("DEV-NODE: ", 10.5f, Color.rgb(125, 243, 218), true));
        entryBridgeUrl = makeEdit(savedEndpointWithJsonDefault(EndpointSettings.KEY_BRIDGE_URL, "rf_lab_lan_url", EndpointSettings.DEFAULT_BRIDGE_URL), "DEV-NODE :18443 URL");
        watchEndpointField(entryBridgeUrl);
        entryBridgeUrl.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.0f);
        bridgeRow.addView(entryBridgeUrl, weight1());
        Button bBridgeOpen = makeButton("Live :18443/ui", true);
        bBridgeOpen.setOnClickListener(v -> openLiveWebCommandUi());
        bridgeRow.addView(bBridgeOpen);
        pane.addView(bridgeRow);

        LinearLayout urlRow = new LinearLayout(this);
        urlRow.setGravity(Gravity.CENTER_VERTICAL);
        urlRow.addView(makeText("DEV-BRAIN: ", 10.5f, Color.rgb(162, 188, 220), true));
        entryOllamaUrl = makeEdit(savedEndpointWithJsonDefault(EndpointSettings.KEY_OLLAMA_URL, "dad_ollama_lan_url", EndpointSettings.DEFAULT_OLLAMA_URL), "DEV-BRAIN RTX 5080 :11434 / DEV-HEART :11436 URL");
        watchEndpointField(entryOllamaUrl);
        entryOllamaUrl.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.0f);
        urlRow.addView(entryOllamaUrl, weight1());
        pane.addView(urlRow);

        LinearLayout modelRow = new LinearLayout(this);
        modelRow.setGravity(Gravity.CENTER_VERTICAL);
        modelRow.addView(makeText("AI Model:   ", 10.5f, Color.rgb(162, 188, 220), true));
        final String[] aiModels = new String[]{
                "qwen3.5:9b", "devman-tandem", "devman-parallel", "devman-smart",
                "qwen2.5-coder:7b", "gpt-oss:20b", "gemma4:12b"
        };
        spinnerAiModel = new Spinner(this);
        spinnerAiModel.setBackground(roundedBox(Color.rgb(14, 22, 33), Color.rgb(45, 64, 87), 7));
        spinnerAiModel.setPadding(dp(8), dp(2), dp(8), dp(2));
        ArrayAdapter<String> ad = new ArrayAdapter<String>(this, android.R.layout.simple_spinner_item, aiModels) {
            @Override
            public View getView(int position, View convertView, ViewGroup parent) {
                TextView tv = (TextView) super.getView(position, convertView, parent);
                tv.setTextColor(Color.rgb(235, 243, 252));
                tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.0f);
                tv.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
                tv.setSingleLine(true);
                tv.setPadding(dp(4), dp(4), dp(4), dp(4));
                return tv;
            }

            @Override
            public View getDropDownView(int position, View convertView, ViewGroup parent) {
                TextView tv = (TextView) super.getDropDownView(position, convertView, parent);
                tv.setBackgroundColor(Color.rgb(14, 22, 33));
                tv.setTextColor(Color.rgb(235, 243, 252));
                tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12.5f);
                tv.setTypeface(Typeface.MONOSPACE);
                tv.setPadding(dp(12), dp(9), dp(12), dp(9));
                return tv;
            }
        };
        spinnerAiModel.setAdapter(ad);
        modelRow.addView(spinnerAiModel, weight1());
        pane.addView(modelRow);

        consoleView = makeText(
                "DEV-APP v" + installedVersionName() + " ready.\n"
                + "RF Lab (:18443), DEV-NAS Vault (:18445), Dual-GPU BRAIN+HEART (:11434 / :11436), "
                + "Open tab 8 for DEV-CAST and DEV-ROUTER updates.",
                10.6f, Color.rgb(225, 236, 248), false);
        consoleView.setTypeface(Typeface.MONOSPACE);
        consoleView.setPadding(dp(8), dp(7), dp(8), dp(7));
        consoleView.setMinLines(5);
        consoleView.setBackground(roundedBox(Color.rgb(10, 15, 22), Color.rgb(37, 53, 73), 7));
        LinearLayout.LayoutParams clp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        clp.setMargins(dp(2), dp(4), dp(2), dp(4));
        pane.addView(consoleView, clp);

        LinearLayout askRow = new LinearLayout(this);
        askRow.setGravity(Gravity.CENTER_VERTICAL);
        entryAiPrompt = makeEdit("", "Ask DEV-BRAIN RTX 5080 about captures, SDR, LoRa or fixes...");
        askRow.addView(entryAiPrompt, weight1());
        Button bAsk = makeButton("Ask RTX 5080", true);
        bAsk.setOnClickListener(v -> askDevDadRtx5080());
        askRow.addView(bAsk);
        pane.addView(askRow);

        return pane;
    }

    // ------------------------------------------------------------------
    // Live Action Implementations
    // ------------------------------------------------------------------

    @SuppressWarnings("MissingPermission")
    private void runFullSpectrumSweep() {
        setActivity("Running Full-Spectrum OnePlus Wi-Fi 2.4/5/6G + BLE 5.3 + GPS + OTG Hardware Sweep...");
        bg.execute(() -> {
            StringBuilder report = new StringBuilder();
            String ts = isoNow();
            report.append("# DEV-NODE Mobile Full-Spectrum Digest (").append(ts).append(")\n\n");

            // 1. GPS
            double lat = 0.0, lon = 0.0;
            boolean hasGps = false;
            try {
                LocationManager lm = (LocationManager) getSystemService(Context.LOCATION_SERVICE);
                if (lm != null && checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED) {
                    Location loc = lm.getLastKnownLocation(LocationManager.GPS_PROVIDER);
                    if (loc == null) loc = lm.getLastKnownLocation(LocationManager.NETWORK_PROVIDER);
                    if (loc != null) {
                        hasGps = true;
                        lat = loc.getLatitude();
                        lon = loc.getLongitude();
                    }
                }
            } catch (Exception ignored) {
            }
            report.append("- GPS: ").append(hasGps ? String.format(Locale.US, "Fix %.5f, %.5f", lat, lon) : "No active fix").append("\n");

            // 2. OnePlus Internal Dual/Tri-Band Wi-Fi Scan
            int ap24 = 0, ap5 = 0, openCnt = 0, wpa3Cnt = 0, wepCnt = 0;
            List<android.net.wifi.ScanResult> wifiResults = new ArrayList<>();
            try {
                WifiManager wm = (WifiManager) getApplicationContext().getSystemService(Context.WIFI_SERVICE);
                if (wm != null) {
                    wm.startScan();
                    wifiResults = wm.getScanResults();
                    for (android.net.wifi.ScanResult sr : wifiResults) {
                        if (sr.frequency < 3000) ap24++;
                        else ap5++;
                        String cap = sr.capabilities != null ? sr.capabilities.toUpperCase(Locale.US) : "";
                        if (cap.contains("SAE") || cap.contains("WPA3")) wpa3Cnt++;
                        else if (cap.contains("WEP")) wepCnt++;
                        else if (!cap.contains("WPA") && !cap.contains("EAP") && !cap.contains("OWE")) openCnt++;
                    }
                }
            } catch (Exception ignored) {
            }
            report.append(String.format(Locale.US, "- Phone Wi-Fi Passive BSS: %d APs (2.4G=%d, 5/6G=%d, WPA3=%d, Open=%d, WEP=%d)\n",
                    wifiResults.size(), ap24, ap5, wpa3Cnt, openCnt, wepCnt));

            // 3. Plugged-in OTG T-Dongle-S3 & ESP32-C5 Scouts
            UsbDevice tdDev = getUsbFor(HardwareRegistry.DEV_TDONGLE_S3);
            if (tdDev != null) {
                try {
                    String tdJson = OtgSerialEngine.queryLineOrJson(this, tdDev, "STATUS", "\"resp\":\"status\"", 3500);
                    report.append("- OTG LILYGO T-Dongle-S3: ").append(tdJson).append("\n");
                } catch (Exception e) {
                    report.append("- OTG LILYGO T-Dongle-S3: ").append(e.getMessage()).append("\n");
                }
            }
            UsbDevice c5Kit = getUsbFor(HardwareRegistry.DEV_C5_WIFI6_KIT);
            if (c5Kit != null) {
                try {
                    String c5Json = OtgSerialEngine.queryLineOrJson(this, c5Kit, null, "\"esp32c5-multiprotocol-scout\"", 9200);
                    report.append("- OTG ESP32-C5-WIFI6-KIT (Dedicated 2.4/5G Wi-Fi 6 + BLE 5): ").append(c5Json).append("\n");
                } catch (Exception e) {
                    report.append("- OTG ESP32-C5-WIFI6-KIT: ").append(e.getMessage()).append("\n");
                }
            }
            UsbDevice c5Zero = getUsbFor(HardwareRegistry.DEV_C5_ZERO);
            if (c5Zero != null) {
                try {
                    String c5zJson = OtgSerialEngine.queryLineOrJson(this, c5Zero, null, "\"esp32c5-multiprotocol-scout\"", 4500);
                    report.append("- OTG ESP32-C5-Zero (Dedicated 802.15.4 Zigbee/Thread): ").append(c5zJson).append("\n");
                } catch (Exception e) {
                    report.append("- OTG ESP32-C5-Zero: ").append(e.getMessage()).append("\n");
                }
            }

            // 4. Top AP Security Posture Table
            report.append("\n## Top Observed Networks & Defensive Audit\n");
            int shown = 0;
            for (android.net.wifi.ScanResult sr : wifiResults) {
                if (shown++ >= 18) break;
                String ssid = (sr.SSID == null || sr.SSID.isEmpty()) ? "<hidden>" : sr.SSID;
                String cap = sr.capabilities != null ? sr.capabilities : "OPEN";
                String note = cap.contains("SAE") ? "[Strong WPA3]" : (cap.contains("WEP") ? "[HIGH: Legacy WEP]" : (!cap.contains("WPA") ? "[WARN: Open AP]" : "[Check 802.11w PMF]"));
                report.append(String.format(Locale.US, " • %-18s %s (%d MHz, %d dBm) %s\n", ssid, sr.BSSID, sr.frequency, sr.level, note));
            }

            // 5. Save GeoJSON & Markdown Digest
            String savedPath = saveGeoJsonAndMarkdown(ts, hasGps, lat, lon, wifiResults, report.toString());
            report.append("\nSaved GeoJSON & Digest -> ").append(savedPath);
            latestDigestSummary = report.toString();

            final int f24 = ap24;
            final int f5 = ap5;
            final int totalWifi = wifiResults.size();
            ui.post(() -> {
                radarView.updateBand(5, Math.min(100, 18 + f24 * 3), f24 + " APs");
                radarView.updateBand(7, Math.min(100, 18 + f5 * 3), f5 + " 5/6G");
                setConsole(latestDigestSummary);
                setActivity("Full-spectrum sweep saved (" + totalWifi + " APs). Tap 'Ask RTX 5080' for AI briefing!");
            });
        });
    }

    @SuppressWarnings("MissingPermission")
    private void runBluetooth53Scan() {
        setActivity("Scanning Bluetooth 5.3 BLE airwaves (OnePlus BLE + NetHunter hci1 Long-Range, 5s)...");
        bg.execute(() -> {
            Map<String, String> seen = new LinkedHashMap<>();
            BluetoothLeScanner scanner = null;
            ScanCallback cb = null;
            try {
                BluetoothManager bm = (BluetoothManager) getSystemService(Context.BLUETOOTH_SERVICE);
                BluetoothAdapter adapter = bm != null ? bm.getAdapter() : null;
                if (adapter != null && adapter.isEnabled()) {
                    scanner = adapter.getBluetoothLeScanner();
                    if (scanner != null) {
                        cb = new ScanCallback() {
                            @Override
                            public void onScanResult(int callbackType, android.bluetooth.le.ScanResult r) {
                                if (r == null || r.getDevice() == null) return;
                                String mac = r.getDevice().getAddress();
                                String nm = r.getDevice().getName();
                                if (nm == null || nm.isEmpty()) nm = mac;
                                int rssi = r.getRssi();
                                String band = rssi >= -55 ? "Immediate (<2m)" : (rssi >= -75 ? "Near (2-10m)" : (rssi >= -88 ? "Mid (10-25m)" : "Long-Range (25m+ BT5.3)"));
                                synchronized (seen) {
                                    seen.put(mac, String.format(Locale.US, "%-20s %s | %4d dBm | %s", nm, mac, rssi, band));
                                }
                            }
                        };
                        scanner.startScan(cb);
                        Thread.sleep(4500);
                        scanner.stopScan(cb);
                    }
                }
            } catch (Exception ignored) {
            }

            String hci1Extra = "";
            if (isPresent(currentHw, HardwareRegistry.DEV_TPLINK_BT53) && NetHunterRootBridge.isRootAvailableQuick()) {
                hci1Extra = "\n=== TP-Link USB Bluetooth 5.3 (NetHunter hci1) ===\n" + NetHunterRootBridge.scanExternalBt53Hci1();
            }

            StringBuilder sb = new StringBuilder("# Bluetooth 5.3 Long-Range BLE Discovery\n");
            synchronized (seen) {
                sb.append("Discovered ").append(seen.size()).append(" BLE devices:\n\n");
                for (String row : seen.values()) {
                    sb.append(" • ").append(row).append("\n");
                }
            }
            sb.append(hci1Extra);
            final int total = seen.size();
            final String out = sb.toString();
            ui.post(() -> {
                radarView.updateBand(6, Math.min(100, 20 + total * 3), total + " BLE");
                setConsole(out);
                setActivity("Bluetooth 5.3 scan complete: " + total + " devices classified by range.");
            });
        });
    }

    private void runTDongleCommand(String cmd, String expect, int timeoutMs) {
        UsbDevice dev = getUsbFor(HardwareRegistry.DEV_TDONGLE_S3);
        if (dev == null && isRemote(currentHw, HardwareRegistry.DEV_TDONGLE_S3)) {
            setActivity("Tailscale -> DEV-NODE T-Dongle-S3 (" + cmd + ")...");
            bg.execute(() -> {
                try {
                    JSONObject res = "HUD NEXT".equals(cmd)
                            ? callRemoteBridgeRpc("cycle_tdongle_hud", new JSONObject(), 12000)
                            : callRemoteBridgeRpc("test_device", new JSONObject().put("device_id", "lilygo_tdongle_s3"), 15000);
                    final String prettyRes = res.toString(2);
                    ui.post(() -> {
                        setConsole("# Remote DEV-NODE T-Dongle-S3 (" + cmd + ")\n" + prettyRes);
                        setActivity(res.optString("summary", "Remote T-Dongle-S3 command OK."));
                    });
                } catch (Exception e) {
                    ui.post(() -> setActivity("Remote T-Dongle-S3 error: " + e.getMessage()));
                }
            });
            return;
        }
        setActivity("OTG -> LILYGO T-Dongle-S3: " + cmd + " ...");
        bg.execute(() -> {
            try {
                String res = OtgSerialEngine.queryLineOrJson(this, dev, cmd, expect, timeoutMs);
                ui.post(() -> {
                    setConsole("# LILYGO T-Dongle-S3 OTG (" + cmd + ")\n" + prettyJson(res));
                    setActivity("T-Dongle-S3 OTG '" + cmd + "' OK.");
                });
            } catch (Exception e) {
                ui.post(() -> {
                    setConsole("OTG Notice: " + e.getMessage());
                    setActivity("T-Dongle-S3 OTG: " + e.getMessage());
                });
            }
        });
    }

    private void runTDongleSpectrum() {
        UsbDevice dev = getUsbFor(HardwareRegistry.DEV_TDONGLE_S3);
        setActivity("Requesting 2.4 GHz Ch 1-14 spectrum from LILYGO T-Dongle-S3 over OTG...");
        bg.execute(() -> {
            try {
                OtgSerialEngine.queryLineOrJson(this, dev, "HUD 1", "\"resp\":\"hud\"", 2500);
                String json = OtgSerialEngine.queryLineOrJson(this, dev, "SPECTRUM", "\"resp\":\"spectrum_24g\"", 4000);
                JSONObject obj = new JSONObject(json);
                JSONArray chs = obj.optJSONArray("channels");
                float[] vals = new float[14];
                if (chs != null) {
                    for (int i = 0; i < Math.min(14, chs.length()); i++) {
                        vals[i] = (float) chs.getJSONObject(i).optInt("peak_rssi", -105);
                    }
                }
                ui.post(() -> {
                    otgTraceView.setTrace("T-Dongle-S3 2.4 GHz Ch 1–14 Peak RSSI (dBm)", vals);
                    setConsole("# T-Dongle-S3 2.4 GHz Spectrum\n" + prettyJson(json));
                    setActivity("Plotted T-Dongle-S3 14-channel 2.4 GHz spectrum & switched Dongle LCD to Spectrum Page!");
                });
            } catch (Exception e) {
                ui.post(() -> setActivity("OTG Spectrum error: " + e.getMessage()));
            }
        });
    }

    private void pollEsp32C5Telemetry() {
        final UsbDevice kitDev = getUsbFor(HardwareRegistry.DEV_C5_WIFI6_KIT);
        final UsbDevice zeroDev = getUsbFor(HardwareRegistry.DEV_C5_ZERO);
        if (kitDev == null && zeroDev == null && (isRemote(currentHw, HardwareRegistry.DEV_C5_WIFI6_KIT) || isRemote(currentHw, HardwareRegistry.DEV_C5_ZERO))) {
            setActivity("Tailscale -> Polling DEV-NODE Dual ESP32-C5 Wi-Fi 6 & Zigbee scouts...");
            bg.execute(() -> {
                try {
                    JSONObject r1 = callRemoteBridgeRpc("test_device", new JSONObject().put("device_id", "esp32_c5_wifi6_kit"), 15000);
                    JSONObject r2 = callRemoteBridgeRpc("test_device", new JSONObject().put("device_id", "esp32_c5_zero"), 15000);
                    String txt = "# Remote DEV-NODE Dual ESP32-C5 Split-Role Scouts\n\n"
                            + "• Wi-Fi 6 Kit: " + r1.optString("summary", r1.toString()) + "\n"
                            + "• Zigbee/Thread Zero: " + r2.optString("summary", r2.toString()) + "\n";
                    ui.post(() -> {
                        setConsole(txt);
                        setActivity("Remote DEV-NODE ESP32-C5 telemetry received.");
                    });
                } catch (Exception e) {
                    ui.post(() -> setActivity("Remote ESP32-C5 error: " + e.getMessage()));
                }
            });
            return;
        }
        setActivity("Listening for dedicated ESP32-C5 Wi-Fi 6 (2.4/5G) + dedicated 802.15.4 Zigbee/Thread telemetry...");
        bg.execute(() -> {
            StringBuilder out = new StringBuilder("# Waveshare Dual ESP32-C5 Split-Role Scouts\n");
            if (kitDev != null) {
                try {
                    String j1 = OtgSerialEngine.queryLineOrJson(this, kitDev, null, "\"esp32c5-multiprotocol-scout\"", 9500);
                    out.append("\n## ESP32-C5-WIFI6-KIT (Dedicated Dual-Band Wi-Fi 6 + BLE 5)\n").append(prettyJson(j1)).append("\n");
                } catch (Exception e) {
                    out.append("\nESP32-C5-WIFI6-KIT: ").append(e.getMessage()).append("\n");
                }
            }
            if (zeroDev != null) {
                try {
                    String j2 = OtgSerialEngine.queryLineOrJson(this, zeroDev, null, "\"esp32c5-multiprotocol-scout\"", 4500);
                    out.append("\n## ESP32-C5-Zero (Dedicated IEEE 802.15.4 Zigbee/Thread Ch 11-26)\n").append(prettyJson(j2)).append("\n");
                } catch (Exception e) {
                    out.append("\nESP32-C5-Zero: ").append(e.getMessage()).append("\n");
                }
            }
            final String resTxt = out.toString();
            ui.post(() -> {
                setConsole(resTxt);
                setActivity("Dual ESP32-C5 Wi-Fi 6 & 802.15.4 telemetry received.");
            });
        });
    }

    private void runRtlTcpStartOrProbe() {
        setActivity("Starting / probing RTL-SDR Blog V4 rtl_tcp stream on 127.0.0.1:1234...");
        bg.execute(() -> {
            String nhLog = "";
            if (NetHunterRootBridge.isRootAvailableQuick()) {
                nhLog = NetHunterRootBridge.runRtlSdrCommand("rtltcp", 101.5);
            }
            String tcpProbe;
            try (java.net.Socket s = new java.net.Socket()) {
                s.connect(new java.net.InetSocketAddress("127.0.0.1", 1234), 1500);
                s.setSoTimeout(1500);
                byte[] hdr = new byte[12];
                int n = s.getInputStream().read(hdr);
                if (n >= 4 && hdr[0] == 'R' && hdr[1] == 'T' && hdr[2] == 'L' && hdr[3] == '0') {
                    int tunerType = (n >= 8) ? (((hdr[4] & 0xFF) << 24) | ((hdr[5] & 0xFF) << 16) | ((hdr[6] & 0xFF) << 8) | (hdr[7] & 0xFF)) : 0;
                    tcpProbe = "Connected to rtl_tcp 127.0.0.1:1234 — Verified 'RTL0' IQ header (Tuner ID=" + tunerType + ", R828D/R820T Ready)!";
                } else {
                    tcpProbe = "Connected to 127.0.0.1:1234 (read " + n + " bytes).";
                }
            } catch (Exception e) {
                tcpProbe = "127.0.0.1:1234 not yet open (" + e.getMessage() + "). Use NetHunter rtl_tcp or Android RTL2832U OTG driver.";
            }
            final String combined = "# RTL-SDR Blog V4 OTG / rtl_tcp Bridge\n" + tcpProbe + (nhLog.isEmpty() ? "" : ("\n\nNetHunter rtl_tcp:\n" + nhLog));
            ui.post(() -> {
                setConsole(combined);
                setActivity("RTL-SDR Blog V4 rtl_tcp check complete.");
            });
        });
    }

    private void runRtlSdrTask(String mode) {
        double freq = 101.5;
        try {
            freq = Double.parseDouble(entrySdrFreq.getText().toString().trim());
        } catch (Exception ignored) {
        }
        final double fMhz = freq;
        if (getUsbFor(HardwareRegistry.DEV_RTLSDR_V4) == null && isRemote(currentHw, HardwareRegistry.DEV_RTLSDR_V4)) {
            setActivity("Tailscale -> DEV-NODE RTL-SDR Blog V4 ('" + mode + "')...");
            bg.execute(() -> {
                try {
                    JSONObject res;
                    if ("stop".equals(mode)) {
                        res = callRemoteBridgeRpc("sdr_release", new JSONObject().put("reset", true), 12000);
                    } else if ("adsb".equals(mode)) {
                        res = callRemoteBridgeRpc("sdr_start_adsb", new JSONObject(), 15000);
                    } else if ("ism433".equals(mode)) {
                        res = callRemoteBridgeRpc("sdr_start_sensors", new JSONObject().put("band_profile", "us"), 15000);
                    } else if ("biast_on".equals(mode) || "biast_off".equals(mode)) {
                        res = callRemoteBridgeRpc("sdr_biast", new JSONObject().put("enable", "biast_on".equals(mode)), 12000);
                    } else {
                        String mMode = (fMhz >= 118.0 && fMhz <= 137.0) ? "am" : ((fMhz >= 87.5 && fMhz <= 108.5) ? "wbfm" : "nfm");
                        res = callRemoteBridgeRpc("sdr_start_audio", new JSONObject()
                                .put("freq_mhz", fMhz).put("mode", mMode).put("squelch", "am".equals(mMode) ? 15 : 0), 15000);
                    }
                    final String body = "# Remote DEV-NODE RTL-SDR Blog V4 (" + mode + ")\n" + res.toString(2)
                            + "\n\nTip: Tap '🌐 Web UI' in the top bar for live browser WebAudio listening on your phone!";
                    ui.post(() -> {
                        setConsole(body);
                        setActivity("Remote DEV-NODE SDR '" + mode + "' completed.");
                    });
                } catch (Exception e) {
                    ui.post(() -> setActivity("Remote DEV-NODE SDR error: " + e.getMessage()));
                }
            });
            return;
        }
        setActivity("Running RTL-SDR Blog V4 '" + mode + "' via Kali NetHunter...");
        bg.execute(() -> {
            String out = NetHunterRootBridge.runRtlSdrCommand(mode, fMhz);
            ui.post(() -> {
                setConsole("# RTL-SDR Blog V4 (" + mode + ")\n" + out);
                setActivity("RTL-SDR Blog V4 '" + mode + "' finished.");
            });
        });
    }

    private void runSdrSweep(double f0, double f1, String bw) {
        setActivity(String.format(Locale.US, "Sweeping %.1f-%.1f MHz on RTL-SDR Blog V4...", f0, f1));
        bg.execute(() -> {
            String csv = NetHunterRootBridge.runRtlPowerSweep(f0, f1, bw);
            List<Float> bins = new ArrayList<>();
            for (String ln : csv.split("\\r?\\n")) {
                String[] parts = ln.split(",");
                if (parts.length > 6) {
                    for (int i = 6; i < parts.length; i++) {
                        try {
                            bins.add(Float.parseFloat(parts[i].trim()));
                        } catch (NumberFormatException ignored) {
                        }
                    }
                }
            }
            float[] arr = new float[bins.size()];
            for (int i = 0; i < bins.size(); i++) arr[i] = bins.get(i);
            ui.post(() -> {
                if (arr.length > 1) {
                    sdrTraceView.setTrace(String.format(Locale.US, "RTL-SDR V4 %.1f–%.1f MHz Spectrum", f0, f1), arr);
                    setActivity("Plotted " + arr.length + " RTL-SDR Blog V4 spectrum bins.");
                } else {
                    setConsole("# rtl_power Output\n" + csv);
                    setActivity("rtl_power finished (install rtl-sdr in Tab 5 if missing).");
                }
            });
        });
    }

    private void runLoRaScan() {
        UsbDevice dev = getUsbFor(HardwareRegistry.DEV_HELTEC_LORA);
        if (dev == null && isRemote(currentHw, HardwareRegistry.DEV_HELTEC_LORA)) {
            setActivity("Tailscale -> Scanning 915 MHz LoRa mesh on DEV-NODE Heltec V4 (6s)...");
            bg.execute(() -> {
                try {
                    JSONObject r = callRemoteBridgeRpc("lora_scan", new JSONObject().put("listen_secs", 6), 20000);
                    final String txt = "# Remote DEV-NODE 915 MHz LoRa Scan\n" + r.optString("human_summary", "") + "\n\n" + r.toString(2);
                    ui.post(() -> {
                        loraChatLog.setText(r.optString("human_summary", "Scan complete."));
                        setConsole(txt);
                        setActivity("Remote DEV-NODE LoRa scan complete.");
                    });
                } catch (Exception e) {
                    ui.post(() -> setActivity("Remote LoRa scan error: " + e.getMessage()));
                }
            });
            return;
        }
        setActivity("Scanning 915 MHz US LongFast LoRa mesh on Heltec V4 (12s)...");
        bg.execute(() -> {
            MeshtasticWireCodec.MeshResult res = MeshtasticWireCodec.scanNodesAndListen(this, dev, 12);
            ui.post(() -> renderLoRaResult(res));
        });
    }

    private void runLoRaSend() {
        String txt = entryLoRaMsg.getText().toString().trim();
        if (txt.isEmpty()) {
            setActivity("Type a 915 MHz LoRa message first.");
            return;
        }
        String dest = entryLoRaDest.getText().toString().trim();
        if (dest.isEmpty()) dest = "^all";
        UsbDevice dev = getUsbFor(HardwareRegistry.DEV_HELTEC_LORA);
        final String fDest = dest;
        if (dev == null && isRemote(currentHw, HardwareRegistry.DEV_HELTEC_LORA)) {
            setActivity("Tailscale -> Transmitting 915 MHz LoRa message via DEV-NODE...");
            bg.execute(() -> {
                try {
                    JSONObject r = callRemoteBridgeRpc("lora_send", new JSONObject()
                            .put("text", txt).put("destination", fDest).put("listen_secs", 4), 22000);
                    final String prettyR = r.toString(2);
                    ui.post(() -> {
                        if (r.optBoolean("ok", false)) entryLoRaMsg.setText("");
                        loraChatLog.setText(r.optString("human_summary", "Transmitted via DEV-NODE."));
                        setConsole("# Remote DEV-NODE 915 MHz LoRa Send\n" + r.optString("human_summary", "") + "\n\n" + prettyR);
                        setActivity(r.optString("human_summary", "LoRa packet sent via DEV-NODE."));
                    });
                } catch (Exception e) {
                    ui.post(() -> setActivity("Remote LoRa send error: " + e.getMessage()));
                }
            });
            return;
        }
        setActivity("Transmitting 915 MHz LoRa packet to " + fDest + " & listening 15s for ACK/replies...");
        bg.execute(() -> {
            MeshtasticWireCodec.MeshResult res = MeshtasticWireCodec.sendTextAndListen(this, dev, txt, fDest, 15);
            ui.post(() -> {
                if (res.ok) entryLoRaMsg.setText("");
                renderLoRaResult(res);
            });
        });
    }

    private void renderLoRaResult(MeshtasticWireCodec.MeshResult res) {
        if (!res.ok) {
            loraChatLog.setText("LoRa Error: " + res.error);
            setActivity("LoRa OTG: " + res.error);
            return;
        }
        StringBuilder sb = new StringBuilder();
        sb.append("Heltec V4 915 MHz Mesh Nodes (").append(res.nodes.size()).append("):\n");
        for (MeshtasticWireCodec.LoRaNode n : res.nodes.values()) {
            sb.append(" • ").append(n.nodeId).append(" ").append(n.longName)
              .append(" (").append(n.shortName).append(") ")
              .append(n.isLocal ? "[LOCAL USB]" : ("Hops:" + n.hopsAway + (Float.isNaN(n.snr) ? "" : " SNR:" + n.snr + "dB")))
              .append("\n");
        }
        if (!res.txSummary.isEmpty()) {
            sb.append("\n").append(res.txSummary).append("\n  ↳ Status: ").append(res.ackStatus).append("\n");
        }
        if (!res.rxMessages.isEmpty()) {
            sb.append("\nIncoming 915 MHz LoRa Messages:\n");
            for (String m : res.rxMessages) {
                sb.append("  ").append(m).append("\n");
            }
        }
        loraChatLog.setText(sb.toString());
        setConsole("# 915 MHz LoRa Meshtastic Session\n" + sb);
        setActivity("LoRa 915 MHz mesh operation complete (" + res.nodes.size() + " nodes, " + res.rxMessages.size() + " replies).");
    }

    private void runAr9271Sweep(int ch) {
        setActivity("Running passive 802.11 monitor sweep on AR9271 wlan1 (Ch " + ch + ", 6s)...");
        bg.execute(() -> {
            String out = NetHunterRootBridge.enableAr9271PassiveMonitorAndSweep(ch, 6);
            ui.post(() -> {
                setConsole("# AR9271 wlan1 Passive Monitor (Ch " + ch + ")\n" + out);
                setActivity("AR9271 wlan1 passive monitor sweep complete.");
            });
        });
    }

    private void runCydOtg(String cmd) {
        UsbDevice dev = getUsbFor(HardwareRegistry.DEV_ESP32_CYD);
        setActivity("Running ESP32 CYD OTG passive '" + cmd + "' (6s)...");
        bg.execute(() -> {
            try {
                String out = OtgSerialEngine.queryLineOrJson(this, dev, cmd, null, 6000);
                OtgSerialEngine.queryLineOrJson(this, dev, "stopscan", null, 1200);
                ui.post(() -> {
                    setConsole("# ESP32 CYD 2.8\" Recon (" + cmd + ")\n" + out);
                    setActivity("ESP32 CYD '" + cmd + "' complete.");
                });
            } catch (Exception e) {
                ui.post(() -> setActivity("ESP32 CYD OTG: " + e.getMessage()));
            }
        });
    }

    private void askDevDadRtx5080() {
        String prompt = entryAiPrompt.getText().toString().trim();
        if (prompt.isEmpty()) {
            prompt = "Write a concise RF & security hardening briefing for my latest mobile field capture.";
        }
        persistEndpointSettings();
        String baseUrl = EndpointSettings.clean(entryOllamaUrl.getText().toString(), EndpointSettings.DEFAULT_OLLAMA_URL);
        String model = spinnerAiModel.getSelectedItem() != null ? spinnerAiModel.getSelectedItem().toString() : "qwen3.5:9b";

        final String fUrl = baseUrl + "/api/chat";
        final String fPrompt = prompt;
        final String fModel = model;
        setActivity("Querying DEV-BRAIN RTX 5080 (" + fModel + ")...");

        bg.execute(() -> {
            try {
                JSONObject body = new JSONObject();
                body.put("model", fModel);
                body.put("stream", false);
                body.put("think", false);
                JSONArray msgs = new JSONArray();
                msgs.put(new JSONObject()
                        .put("role", "system")
                        .put("content", "You are DEV-OPS Coach on DEV-BRAIN RTX 5080. Reply in clear everyday English using plain headings and bullet points with NO raw markdown symbols like ###, **, or backticks."));
                msgs.put(new JSONObject()
                        .put("role", "user")
                        .put("content", "Latest Mobile RF Digest:\n" + latestDigestSummary + "\n\nQuestion: " + fPrompt));
                body.put("messages", msgs);

                HttpURLConnection conn = (HttpURLConnection) new URL(fUrl).openConnection();
                conn.setRequestMethod("POST");
                conn.setConnectTimeout(6000);
                conn.setReadTimeout(90000);
                conn.setDoOutput(true);
                conn.setRequestProperty("Content-Type", "application/json");
                byte[] payload = body.toString().getBytes(StandardCharsets.UTF_8);
                try (OutputStream os = conn.getOutputStream()) {
                    os.write(payload);
                }

                StringBuilder resp = new StringBuilder();
                try (BufferedReader br = new BufferedReader(new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                    String ln;
                    while ((ln = br.readLine()) != null) resp.append(ln);
                }
                JSONObject parsed = new JSONObject(resp.toString());
                JSONObject msgObj = parsed.optJSONObject("message");
                String answer = msgObj != null ? msgObj.optString("content", resp.toString()) : resp.toString();
                final String cleanAnswer = answer.replace("**", "").replace("### ", "").replace("## ", "").replace("`", "").trim();
                ui.post(() -> {
                    setConsole("DEV-BRAIN RTX 5080 AI Coach (" + fModel + ")\n\n" + cleanAnswer);
                    setActivity("AI Coach answer ready.");
                });
            } catch (Exception e) {
                ui.post(() -> {
                    setConsole("RTX 5080 Connection Note (" + fUrl + "):\n" + e.getMessage()
                            + "\n\nTip: Ensure Tailscale is active on your OnePlus or point the URL to your LAN/SSH tunnel.");
                    setActivity("RTX 5080 unreachable on " + fUrl);
                });
            }
        });
    }

    private String saveGeoJsonAndMarkdown(String ts, boolean hasGps, double lat, double lon,
                                          List<android.net.wifi.ScanResult> aps, String md) {
        try {
            File dir = new File(getExternalFilesDir(Environment.DIRECTORY_DOCUMENTS), "FieldOps-Telemetry");
            if (!dir.exists()) dir.mkdirs();
            String slug = ts.replace(":", "").replace("-", "");

            JSONObject fc = new JSONObject();
            fc.put("type", "FeatureCollection");
            JSONArray feats = new JSONArray();
            if (hasGps) {
                for (int i = 0; i < Math.min(40, aps.size()); i++) {
                    android.net.wifi.ScanResult sr = aps.get(i);
                    JSONObject f = new JSONObject();
                    f.put("type", "Feature");
                    f.put("geometry", new JSONObject().put("type", "Point").put("coordinates", new JSONArray().put(lon).put(lat)));
                    f.put("properties", new JSONObject()
                            .put("ssid", sr.SSID)
                            .put("bssid", sr.BSSID)
                            .put("freq_mhz", sr.frequency)
                            .put("rssi_dbm", sr.level));
                    feats.put(f);
                }
            }
            fc.put("features", feats);

            File geoFile = new File(dir, slug + ".geojson");
            try (FileOutputStream fos = new FileOutputStream(geoFile)) {
                fos.write(fc.toString(2).getBytes(StandardCharsets.UTF_8));
            }
            File mdFile = new File(dir, slug + "-digest.md");
            try (FileOutputStream fos = new FileOutputStream(mdFile)) {
                fos.write(md.getBytes(StandardCharsets.UTF_8));
            }
            return dir.getAbsolutePath() + "/" + slug + ".geojson";
        } catch (Exception e) {
            return "(local cache: " + e.getMessage() + ")";
        }
    }

    // ------------------------------------------------------------------
    // Small UI Helpers
    // ------------------------------------------------------------------

    private void setActivity(String msg) {
        lblActivity.setText(msg);
    }

    private void setConsole(String txt) {
        if (consoleView != null) {
            consoleView.setText(txt);
        }
        if (consoleScroll != null) {
            consoleScroll.post(() -> consoleScroll.fullScroll(View.FOCUS_UP));
        }
    }

    private String prettyJson(String raw) {
        if (raw == null) return "";
        String s = raw.trim();
        try {
            if (s.startsWith("{")) return new JSONObject(s).toString(2);
            if (s.startsWith("[")) return new JSONArray(s).toString(2);
        } catch (Exception ignored) {
        }
        return s;
    }

    private static String isoNow() {
        SimpleDateFormat sdf = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss'Z'", Locale.US);
        sdf.setTimeZone(TimeZone.getTimeZone("UTC"));
        return sdf.format(new Date());
    }

    private LinearLayout makePanel() {
        LinearLayout l = new LinearLayout(this);
        l.setOrientation(LinearLayout.VERTICAL);
        l.setPadding(dp(9), dp(8), dp(9), dp(8));
        l.setBackground(roundedBox(Color.rgb(19, 28, 41), Color.rgb(37, 53, 73), 9));
        return l;
    }

    private TextView makeText(String txt, float sp, int color, boolean bold) {
        TextView tv = new TextView(this);
        tv.setText(txt);
        tv.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        tv.setTextColor(color);
        if (bold) tv.setTypeface(Typeface.DEFAULT_BOLD);
        return tv;
    }

    private Button makeButton(String label, boolean primary) {
        Button b = new Button(this);
        b.setAllCaps(false);
        b.setMinWidth(0);
        b.setMinimumWidth(0);
        b.setMinHeight(dp(38));
        b.setMinimumHeight(dp(38));
        b.setText(label);
        b.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.4f);
        b.setTextColor(primary ? Color.rgb(125, 243, 218) : Color.rgb(230, 238, 248));
        b.setPadding(dp(10), dp(6), dp(10), dp(6));
        b.setBackground(roundedBox(
                primary ? Color.rgb(21, 67, 64) : Color.rgb(29, 44, 63),
                primary ? Color.rgb(43, 121, 113) : Color.rgb(49, 71, 98),
                7));
        return b;
    }

    private EditText makeEdit(String initial, String hint) {
        EditText e = new EditText(this);
        boolean isUri = hint != null && (hint.contains("URL") || hint.contains("http") || hint.contains("magnet"));
        e.setInputType(android.text.InputType.TYPE_CLASS_TEXT
                | android.text.InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
                | (isUri ? android.text.InputType.TYPE_TEXT_VARIATION_URI : 0));
        e.setText(initial);
        e.setHint(hint);
        e.setHintTextColor(Color.rgb(112, 132, 156));
        e.setTextColor(Color.rgb(235, 243, 252));
        e.setTextSize(TypedValue.COMPLEX_UNIT_SP, 11.5f);
        e.setSingleLine(true);
        e.setPadding(dp(8), dp(5), dp(8), dp(5));
        e.setBackground(roundedBox(Color.rgb(14, 22, 33), Color.rgb(45, 64, 87), 7));
        e.setSelection(0);
        return e;
    }

    private LinearLayout.LayoutParams weight1() {
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        lp.setMargins(dp(3), dp(3), dp(3), dp(3));
        return lp;
    }

    private GradientDrawable roundedBox(int fill, int stroke, int radiusDp) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(fill);
        gd.setCornerRadius(dp(radiusDp));
        gd.setStroke(dp(1), stroke);
        return gd;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
