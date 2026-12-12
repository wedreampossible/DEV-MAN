/*
 * tdongle-s3-pocket-hud v2.0 — Android USB-C OTG & DEV-NODE Pocket RF Companion
 * Target: LILYGO T-Dongle-S3 (ESP32-S3, 16MB Flash, 0.96" ST7735 160x80 IPS LCD, SD_MMC, APA102, BOOT Btn GPIO0)
 *
 * Designed for BOTH:
 *   1. Rooted OnePlus / Kali NetHunter & Android USB-C OTG (CDC-ACM 115200 8N1)
 *   2. DEV-NODE Linux Full-Spectrum Workbench
 *
 * Capabilities (Strictly Passive Receive-Only):
 *   - 4-Page Color IPS HUD (tap physical BOOT button GPIO0 or send `HUD 0..3` over Android OTG):
 *       Page 0: OTG LIVE SUMMARY (Wi-Fi APs, WPA3/Open, BLE count, Peak RSSI, OTG Host & SD status)
 *       Page 1: 2.4 GHz 14-CHANNEL SPECTRUM ANALYZER (live color bar chart Ch 1..14)
 *       Page 2: TOP WI-FI APs (scrolling strongest SSIDs, channels & RSSI dBm)
 *       Page 3: BLE RADAR & SD LOGGER (closest BLE beacons + microSD packet counter)
 *   - Interactive Bidirectional Android OTG Commands (ASCII CLI or JSON `{"cmd":"..."}` at 115200):
 *       HELP / {"cmd":"help"}       -> List all OTG commands
 *       STATUS / INFO               -> Board health, uptime, heap, HUD page, SD card & RF summary JSON
 *       SCAN WIFI                   -> Full passive 2.4 GHz AP list JSON (SSID, BSSID, Ch, RSSI, Auth)
 *       SCAN BLE                    -> Full passive BLE 5 device list JSON (MAC, Name, RSSI)
 *       SPECTRUM                    -> Per-channel 2.4 GHz Ch 1..14 AP count & peak RSSI JSON
 *       HUD <0..3|NEXT>             -> Switch 0.96" color LCD page remotely from OnePlus phone
 *       STREAM <ON|OFF>             -> Enable/pause periodic rolling NDJSON wardrive stream
 *       SD STATUS / SD DUMP / SD CLEAR -> Manage standalone microSD wardrive log (/rf_hud.jsonl)
 */

#define LGFX_USE_V1
#include <Arduino.h>
#include <LovyanGFX.hpp>
#include <WiFi.h>
#include <NimBLEDevice.h>
#include <SD_MMC.h>
#include <ArduinoJson.h>

/* LILYGO T-Dongle-S3 Verified Pinout */
static const int PIN_BOOT_BTN = 0;
static const int PIN_TFT_CS   = 4;
static const int PIN_TFT_MOSI = 3;
static const int PIN_TFT_SCLK = 5;
static const int PIN_TFT_DC   = 2;
static const int PIN_TFT_RST  = 1;
static const int PIN_TFT_BL   = 38; /* Active LOW Backlight */

static const int PIN_SD_CLK   = 12;
static const int PIN_SD_CMD   = 16;
static const int PIN_SD_D0    = 14;
static const int PIN_SD_D1    = 17;
static const int PIN_SD_D2    = 21;
static const int PIN_SD_D3    = 18;

static const int PIN_LED_DI   = 40;
static const int PIN_LED_CI   = 39;

class LGFX_TDongleS3 : public lgfx::LGFX_Device {
  lgfx::Panel_ST7735S _panel;
  lgfx::Bus_SPI       _bus;
public:
  LGFX_TDongleS3(void) {
    {
      auto cfg = _bus.config();
      cfg.spi_host = SPI2_HOST;
      cfg.spi_mode = 0;
      cfg.freq_write = 27000000;
      cfg.freq_read  = 16000000;
      cfg.spi_3wire  = true;
      cfg.use_lock   = true;
      cfg.dma_channel = SPI_DMA_CH_AUTO;
      cfg.pin_sclk = PIN_TFT_SCLK;
      cfg.pin_mosi = PIN_TFT_MOSI;
      cfg.pin_miso = -1;
      cfg.pin_dc   = PIN_TFT_DC;
      _bus.config(cfg);
      _panel.setBus(&_bus);
    }
    {
      auto cfg = _panel.config();
      cfg.pin_cs           = PIN_TFT_CS;
      cfg.pin_rst          = PIN_TFT_RST;
      cfg.pin_busy         = -1;
      cfg.panel_width      = 80;
      cfg.panel_height     = 160;
      cfg.offset_x         = 26;
      cfg.offset_y         = 1;
      cfg.offset_rotation  = 0;
      cfg.invert           = true;
      cfg.rgb_order        = false;
      _panel.config(cfg);
    }
    setPanel(&_panel);
  }
};

struct TopApEntry {
  char ssid[22];
  uint8_t ch;
  int rssi;
  char sec[8];
};

struct TopBleEntry {
  char name[20];
  char mac[18];
  int rssi;
};

static LGFX_TDongleS3 lcd;
static NimBLEScan *g_bleScan = nullptr;
static bool g_sdReady = false;
static bool g_streamEnabled = true;
static uint8_t g_hudPage = 0;
static uint32_t g_seq = 0;
static uint32_t g_sdLines = 0;
static unsigned long g_lastSweepMs = 0;
static unsigned long g_lastBtnMs = 0;

/* Latest RF snapshot for instant HUD page flips & OTG STATUS queries */
static int g_lastApTotal = 0;
static int g_lastApOpen = 0;
static int g_lastApWpa3 = 0;
static int g_lastApWep = 0;
static int g_lastBleCount = 0;
static int g_lastTopRssi = -127;
static uint8_t g_chanCounts[15] = {0};
static int8_t g_chanPeakRssi[15] = {0};
static TopApEntry g_topAps[4];
static int g_topApStored = 0;
static TopBleEntry g_topBle[4];
static int g_topBleStored = 0;

static void setApa102(uint8_t r, uint8_t g, uint8_t b, uint8_t brightness = 3) {
  auto shiftByte = [](uint8_t val) {
    for (int i = 7; i >= 0; i--) {
      digitalWrite(PIN_LED_DI, (val >> i) & 1);
      digitalWrite(PIN_LED_CI, HIGH);
      digitalWrite(PIN_LED_CI, LOW);
    }
  };
  for (int i = 0; i < 4; i++) shiftByte(0x00);
  shiftByte(0xE0 | (brightness & 0x1F));
  shiftByte(b);
  shiftByte(g);
  shiftByte(r);
  for (int i = 0; i < 4; i++) shiftByte(0xFF);
}

static const char *authToShort(wifi_auth_mode_t a) {
  switch (a) {
    case WIFI_AUTH_OPEN: return "OPEN";
    case WIFI_AUTH_WEP: return "WEP";
    case WIFI_AUTH_WPA_PSK: return "WPA";
    case WIFI_AUTH_WPA2_PSK:
    case WIFI_AUTH_WPA_WPA2_PSK: return "WPA2";
    case WIFI_AUTH_WPA3_PSK:
    case WIFI_AUTH_WPA2_WPA3_PSK:
    case WIFI_AUTH_WPA3_ENT_192: return "WPA3";
    case WIFI_AUTH_ENTERPRISE: return "8021X";
    default: return "OTHER";
  }
}

static void renderHud() {
  lcd.fillScreen(TFT_BLACK);
  lcd.setTextSize(1);

  if (g_hudPage == 0) {
    lcd.setTextColor(0x57EA, TFT_BLACK);
    lcd.setCursor(3, 3);
    lcd.printf("OTG RF HUD #%lu [P1/4]", (unsigned long)g_seq);
    lcd.drawFastHLine(0, 13, 160, 0x2965);

    lcd.setTextColor(TFT_WHITE, TFT_BLACK);
    lcd.setCursor(3, 19);
    lcd.printf("WiFi:%d Open:%d WEP:%d", g_lastApTotal, g_lastApOpen, g_lastApWep);

    lcd.setCursor(3, 33);
    lcd.printf("WPA3:%d  Peak:%ddBm", g_lastApWpa3, g_lastTopRssi);

    lcd.setCursor(3, 47);
    lcd.printf("BLE 5.0: %d devices", g_lastBleCount);

    lcd.setTextColor(0x07FF, TFT_BLACK);
    lcd.setCursor(3, 64);
    lcd.printf("OTG:READY | SD:%s", g_sdReady ? "LOG" : "NONE");
  } else if (g_hudPage == 1) {
    lcd.setTextColor(0x57EA, TFT_BLACK);
    lcd.setCursor(3, 3);
    lcd.printf("2.4G CH 1-14 SPECTRUM");
    lcd.drawFastHLine(0, 13, 160, 0x2965);

    for (int ch = 1; ch <= 14; ch++) {
      int x = 4 + (ch - 1) * 11;
      int cnt = g_chanCounts[ch];
      int peak = g_chanPeakRssi[ch];
      int barH = 0;
      if (cnt > 0) {
        barH = map(constrain(peak, -98, -35), -98, -35, 6, 48);
      }
      uint16_t col = (cnt >= 5) ? TFT_ORANGE : ((ch == 1 || ch == 6 || ch == 11) ? 0x57EA : TFT_CYAN);
      if (barH > 0) {
        lcd.fillRect(x, 64 - barH, 8, barH, col);
      } else {
        lcd.drawFastHLine(x, 63, 8, 0x3186);
      }
      if (ch == 1 || ch == 6 || ch == 11 || ch == 14) {
        lcd.setTextColor(TFT_LIGHTGREY, TFT_BLACK);
        lcd.setCursor(x, 68);
        lcd.printf("%d", ch);
      }
    }
  } else if (g_hudPage == 2) {
    lcd.setTextColor(0x57EA, TFT_BLACK);
    lcd.setCursor(3, 3);
    lcd.printf("TOP WI-FI APs [P3/4]");
    lcd.drawFastHLine(0, 13, 160, 0x2965);
    for (int i = 0; i < g_topApStored && i < 4; i++) {
      uint16_t col = (strcmp(g_topAps[i].sec, "OPEN") == 0 || strcmp(g_topAps[i].sec, "WEP") == 0) ? TFT_YELLOW : TFT_WHITE;
      lcd.setTextColor(col, TFT_BLACK);
      lcd.setCursor(3, 17 + i * 15);
      lcd.printf("%-11.11s C%02u %ddB", g_topAps[i].ssid, g_topAps[i].ch, g_topAps[i].rssi);
    }
    if (g_topApStored == 0) {
      lcd.setTextColor(TFT_DARKGREY, TFT_BLACK);
      lcd.setCursor(3, 34);
      lcd.print("Scanning 2.4GHz...");
    }
  } else {
    lcd.setTextColor(0x57EA, TFT_BLACK);
    lcd.setCursor(3, 3);
    lcd.printf("BLE & OTG SD [P4/4]");
    lcd.drawFastHLine(0, 13, 160, 0x2965);
    for (int i = 0; i < g_topBleStored && i < 3; i++) {
      lcd.setTextColor(TFT_WHITE, TFT_BLACK);
      lcd.setCursor(3, 17 + i * 14);
      lcd.printf("%-13.13s %ddB", g_topBle[i].name, g_topBle[i].rssi);
    }
    lcd.setTextColor(g_sdReady ? TFT_GREEN : TFT_YELLOW, TFT_BLACK);
    lcd.setCursor(3, 64);
    lcd.printf("SD Recs:%lu Stream:%s", (unsigned long)g_sdLines, g_streamEnabled ? "ON" : "OFF");
  }
}

static void checkBootButton() {
  if (digitalRead(PIN_BOOT_BTN) == LOW) {
    unsigned long now = millis();
    if (now - g_lastBtnMs > 260) {
      g_lastBtnMs = now;
      g_hudPage = (g_hudPage + 1) % 4;
      renderHud();
    }
  }
}

static void runDetailedWifiScan(bool emitFullList) {
  setApa102(0, 38, 28, 3);
  int n = WiFi.scanNetworks(/*async=*/false, /*show_hidden=*/true, /*passive=*/true, /*max_ms_per_chan=*/115);
  memset(g_chanCounts, 0, sizeof(g_chanCounts));
  for (int i = 0; i < 15; i++) g_chanPeakRssi[i] = -127;

  int openCnt = 0, wpa3Cnt = 0, wepCnt = 0, topRssi = -127;
  g_topApStored = 0;

  JsonDocument fullDoc;
  JsonArray arr;
  if (emitFullList) {
    fullDoc["resp"] = "wifi_scan";
    fullDoc["device"] = "tdongle-s3-otg";
    fullDoc["mode"] = "passive-rx-only";
    arr = fullDoc["aps"].to<JsonArray>();
  }

  if (n > 0) {
    for (int i = 0; i < n; i++) {
      wifi_auth_mode_t auth = WiFi.encryptionType(i);
      const char *secStr = authToShort(auth);
      if (auth == WIFI_AUTH_OPEN) openCnt++;
      if (auth == WIFI_AUTH_WEP) wepCnt++;
      if (auth == WIFI_AUTH_WPA3_PSK || auth == WIFI_AUTH_WPA2_WPA3_PSK || auth == WIFI_AUTH_WPA3_ENT_192) wpa3Cnt++;

      int r = WiFi.RSSI(i);
      int ch = WiFi.channel(i);
      if (r > topRssi) topRssi = r;
      if (ch >= 1 && ch <= 14) {
        g_chanCounts[ch]++;
        if (r > g_chanPeakRssi[ch]) g_chanPeakRssi[ch] = (int8_t)r;
      }

      String ssid = WiFi.SSID(i);
      if (ssid.length() == 0) ssid = "<hidden>";

      if (g_topApStored < 4) {
        strncpy(g_topAps[g_topApStored].ssid, ssid.c_str(), sizeof(g_topAps[0].ssid) - 1);
        g_topAps[g_topApStored].ssid[sizeof(g_topAps[0].ssid) - 1] = '\0';
        g_topAps[g_topApStored].ch = (uint8_t)ch;
        g_topAps[g_topApStored].rssi = r;
        strncpy(g_topAps[g_topApStored].sec, secStr, sizeof(g_topAps[0].sec) - 1);
        g_topAps[g_topApStored].sec[sizeof(g_topAps[0].sec) - 1] = '\0';
        g_topApStored++;
      }

      if (emitFullList && i < 45) {
        JsonObject o = arr.add<JsonObject>();
        o["ssid"] = ssid;
        o["bssid"] = WiFi.BSSIDstr(i);
        o["ch"] = ch;
        o["rssi"] = r;
        o["sec"] = secStr;
      }
    }
  } else {
    n = 0;
  }

  g_lastApTotal = n;
  g_lastApOpen = openCnt;
  g_lastApWpa3 = wpa3Cnt;
  g_lastApWep = wepCnt;
  g_lastTopRssi = topRssi;
  WiFi.scanDelete();
  setApa102(0, 12, 10, 1);

  if (emitFullList) {
    fullDoc["total"] = n;
    fullDoc["open"] = openCnt;
    fullDoc["wpa3"] = wpa3Cnt;
    fullDoc["wep"] = wepCnt;
    String out;
    serializeJson(fullDoc, out);
    Serial.println(out);
  }
}

static void runDetailedBleScan(uint32_t durMs, bool emitFullList) {
  int bleCnt = 0;
  g_topBleStored = 0;
  JsonDocument fullDoc;
  JsonArray arr;
  if (emitFullList) {
    fullDoc["resp"] = "ble_scan";
    fullDoc["device"] = "tdongle-s3-otg";
    fullDoc["mode"] = "passive-rx-only";
    arr = fullDoc["devices"].to<JsonArray>();
  }

  if (g_bleScan) {
    NimBLEScanResults res = g_bleScan->getResults(durMs, false);
    bleCnt = res.getCount();
    for (int i = 0; i < bleCnt; i++) {
      const NimBLEAdvertisedDevice *dev = res.getDevice(i);
      if (!dev) continue;
      std::string nm = dev->getName();
      std::string addr = dev->getAddress().toString();
      int r = dev->getRSSI();

      if (g_topBleStored < 4) {
        const char *disp = nm.empty() ? addr.c_str() : nm.c_str();
        strncpy(g_topBle[g_topBleStored].name, disp, sizeof(g_topBle[0].name) - 1);
        g_topBle[g_topBleStored].name[sizeof(g_topBle[0].name) - 1] = '\0';
        strncpy(g_topBle[g_topBleStored].mac, addr.c_str(), sizeof(g_topBle[0].mac) - 1);
        g_topBle[g_topBleStored].mac[sizeof(g_topBle[0].mac) - 1] = '\0';
        g_topBle[g_topBleStored].rssi = r;
        g_topBleStored++;
      }

      if (emitFullList && i < 45) {
        JsonObject o = arr.add<JsonObject>();
        o["mac"] = addr.c_str();
        o["name"] = nm.empty() ? addr.c_str() : nm.c_str();
        o["rssi"] = r;
      }
    }
    g_bleScan->clearResults();
  }
  g_lastBleCount = bleCnt;

  if (emitFullList) {
    fullDoc["total"] = bleCnt;
    String out;
    serializeJson(fullDoc, out);
    Serial.println(out);
  }
}

static void emitPeriodicSummary() {
  JsonDocument doc;
  doc["device"] = "tdongle-s3-pocket-hud";
  doc["fw"] = "2.0-android-otg";
  doc["mode"] = "passive-rx-only";
  doc["seq"] = g_seq;
  doc["hud_page"] = g_hudPage;
  doc["wifi_aps"] = g_lastApTotal;
  doc["open_aps"] = g_lastApOpen;
  doc["wpa3_aps"] = g_lastApWpa3;
  doc["wep_aps"] = g_lastApWep;
  doc["peak_rssi_dbm"] = g_lastTopRssi;
  doc["ble_devices"] = g_lastBleCount;
  doc["sd_logging"] = g_sdReady;
  doc["sd_records"] = g_sdLines;

  String line;
  serializeJson(doc, line);
  Serial.println(line);

  if (g_sdReady) {
    File f = SD_MMC.open("/rf_hud.jsonl", FILE_APPEND);
    if (f) {
      f.println(line);
      f.close();
      g_sdLines++;
    }
  }
}

static void handleOtgCommand(String rawCmd) {
  rawCmd.trim();
  if (rawCmd.length() == 0) return;

  String cmdUpper = rawCmd;
  if (rawCmd.startsWith("{")) {
    JsonDocument req;
    if (deserializeJson(req, rawCmd) == DeserializationError::Ok) {
      const char *c = req["cmd"];
      if (c) cmdUpper = String(c);
      if (req["page"].is<int>()) {
        g_hudPage = ((int)req["page"]) & 3;
      }
    }
  }
  cmdUpper.trim();
  cmdUpper.toUpperCase();

  if (cmdUpper == "HELP" || cmdUpper == "?") {
    JsonDocument d;
    d["resp"] = "help";
    d["device"] = "LILYGO T-Dongle-S3 Android OTG Companion v2.1";
    JsonArray cmds = d["commands"].to<JsonArray>();
    cmds.add("STATUS");
    cmds.add("SCAN");
    cmds.add("SCAN WIFI");
    cmds.add("SCAN BLE");
    cmds.add("SPECTRUM");
    cmds.add("SD_LOG");
    cmds.add("HUD NEXT | HUD 0..3");
    cmds.add("STREAM ON | STREAM OFF");
    cmds.add("SD STATUS | SD DUMP | SD CLEAR");
    String s;
    serializeJson(d, s);
    Serial.println(s);
  } else if (cmdUpper == "SCAN") {
    runDetailedWifiScan(false);
    runDetailedBleScan(1800, false);
    renderHud();
    JsonDocument d;
    d["resp"] = "scan";
    d["device"] = "tdongle-s3-pocket-hud";
    d["fw"] = "2.1-android-otg";
    d["wifi_aps"] = g_lastApTotal;
    d["open_aps"] = g_lastApOpen;
    d["wpa3_aps"] = g_lastApWpa3;
    d["wep_aps"] = g_lastApWep;
    d["peak_rssi_dbm"] = g_lastTopRssi;
    d["ble_devices"] = g_lastBleCount;
    JsonArray topW = d["top_aps"].to<JsonArray>();
    for (int i = 0; i < g_topApStored; i++) {
      JsonObject o = topW.add<JsonObject>();
      o["ssid"] = g_topAps[i].ssid;
      o["ch"] = g_topAps[i].ch;
      o["rssi"] = g_topAps[i].rssi;
      o["sec"] = g_topAps[i].sec;
    }
    String s;
    serializeJson(d, s);
    Serial.println(s);
  } else if (cmdUpper == "SD_LOG") {
    JsonDocument d;
    d["resp"] = "sd_log";
    d["sd_ready"] = g_sdReady;
    d["records"] = g_sdLines;
    if (g_sdReady) {
      File f = SD_MMC.open("/rf_hud.jsonl", FILE_READ);
      if (f) {
        d["bytes"] = (uint32_t)f.size();
        f.close();
      }
    }
    String s;
    serializeJson(d, s);
    Serial.println(s);
  } else if (cmdUpper == "STATUS" || cmdUpper == "INFO" || cmdUpper == "PING") {
    JsonDocument d;
    d["resp"] = "status";
    d["device"] = "tdongle-s3-pocket-hud";
    d["fw"] = "2.0-android-otg";
    d["uptime_s"] = millis() / 1000UL;
    d["free_heap"] = ESP.getFreeHeap();
    d["hud_page"] = g_hudPage;
    d["stream"] = g_streamEnabled;
    d["wifi_aps"] = g_lastApTotal;
    d["open_aps"] = g_lastApOpen;
    d["wpa3_aps"] = g_lastApWpa3;
    d["wep_aps"] = g_lastApWep;
    d["ble_devices"] = g_lastBleCount;
    d["peak_rssi_dbm"] = g_lastTopRssi;
    d["sd_ready"] = g_sdReady;
    d["sd_records"] = g_sdLines;
    String s;
    serializeJson(d, s);
    Serial.println(s);
  } else if (cmdUpper == "SCAN WIFI" || cmdUpper == "WIFI") {
    runDetailedWifiScan(true);
    renderHud();
  } else if (cmdUpper == "SCAN BLE" || cmdUpper == "BLE") {
    runDetailedBleScan(2500, true);
    renderHud();
  } else if (cmdUpper == "SPECTRUM" || cmdUpper == "CHANNELS") {
    JsonDocument d;
    d["resp"] = "spectrum_24g";
    JsonArray chs = d["channels"].to<JsonArray>();
    for (int ch = 1; ch <= 14; ch++) {
      JsonObject o = chs.add<JsonObject>();
      o["ch"] = ch;
      o["aps"] = g_chanCounts[ch];
      o["peak_rssi"] = g_chanCounts[ch] > 0 ? g_chanPeakRssi[ch] : -127;
    }
    String s;
    serializeJson(d, s);
    Serial.println(s);
  } else if (cmdUpper.startsWith("HUD")) {
    if (cmdUpper.endsWith("0")) g_hudPage = 0;
    else if (cmdUpper.endsWith("1")) g_hudPage = 1;
    else if (cmdUpper.endsWith("2")) g_hudPage = 2;
    else if (cmdUpper.endsWith("3")) g_hudPage = 3;
    else g_hudPage = (g_hudPage + 1) % 4;
    renderHud();
    Serial.printf("{\"resp\":\"hud\",\"hud_page\":%u}\n", (unsigned)g_hudPage);
  } else if (cmdUpper == "STREAM ON" || cmdUpper == "CONTINUOUS ON") {
    g_streamEnabled = true;
    renderHud();
    Serial.println("{\"resp\":\"stream\",\"enabled\":true}");
  } else if (cmdUpper == "STREAM OFF" || cmdUpper == "CONTINUOUS OFF") {
    g_streamEnabled = false;
    renderHud();
    Serial.println("{\"resp\":\"stream\",\"enabled\":false}");
  } else if (cmdUpper == "SD STATUS") {
    Serial.printf("{\"resp\":\"sd_status\",\"sd_ready\":%s,\"records\":%lu}\n",
                  g_sdReady ? "true" : "false", (unsigned long)g_sdLines);
  } else if (cmdUpper == "SD DUMP") {
    if (!g_sdReady) {
      Serial.println("{\"resp\":\"sd_dump\",\"ok\":false,\"error\":\"No microSD card inserted\"}");
    } else {
      File f = SD_MMC.open("/rf_hud.jsonl", FILE_READ);
      Serial.println("{\"resp\":\"sd_dump_begin\"}");
      if (f) {
        while (f.available()) {
          Serial.write(f.read());
        }
        f.close();
      }
      Serial.println("{\"resp\":\"sd_dump_end\"}");
    }
  } else if (cmdUpper == "SD CLEAR") {
    if (g_sdReady) {
      SD_MMC.remove("/rf_hud.jsonl");
      g_sdLines = 0;
    }
    Serial.println("{\"resp\":\"sd_clear\",\"ok\":true}");
  } else {
    Serial.printf("{\"resp\":\"unknown_cmd\",\"input\":\"%s\",\"hint\":\"Send HELP\"}\n", cmdUpper.c_str());
  }
}

static void drainOtgCommands() {
  static String rxBuf;
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\n' || c == '\r') {
      if (rxBuf.length() > 0) {
        handleOtgCommand(rxBuf);
        rxBuf = "";
      }
    } else if (rxBuf.length() < 240) {
      rxBuf += c;
    }
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_BOOT_BTN, INPUT_PULLUP);

  pinMode(PIN_LED_DI, OUTPUT);
  pinMode(PIN_LED_CI, OUTPUT);
  setApa102(0, 24, 18, 2);

  pinMode(PIN_TFT_BL, OUTPUT);
  digitalWrite(PIN_TFT_BL, LOW);
  lcd.init();
  lcd.setRotation(1);
  renderHud();

  SD_MMC.setPins(PIN_SD_CLK, PIN_SD_CMD, PIN_SD_D0, PIN_SD_D1, PIN_SD_D2, PIN_SD_D3);
  if (SD_MMC.begin("/sdcard", false, false)) {
    g_sdReady = true;
  }

  WiFi.mode(WIFI_STA);
  WiFi.disconnect(true);

  NimBLEDevice::init("");
  g_bleScan = NimBLEDevice::getScan();
  g_bleScan->setActiveScan(false); /* STRICTLY PASSIVE */
  g_bleScan->setInterval(80);
  g_bleScan->setWindow(50);
}

void loop() {
  checkBootButton();
  drainOtgCommands();

  unsigned long now = millis();
  if (g_streamEnabled && (g_seq == 0 || (now - g_lastSweepMs >= 4500))) {
    g_seq++;
    runDetailedWifiScan(false);
    checkBootButton();
    drainOtgCommands();
    runDetailedBleScan(1600, false);
    g_lastSweepMs = millis();
    renderHud();
    emitPeriodicSummary();
  }
  delay(35);
}
